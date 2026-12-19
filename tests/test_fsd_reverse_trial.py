"""Lùi 50 cm trên C1. Các kiểm tra chỉ dùng bản đồ và bo giả."""
import math
from dataclasses import replace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from autopark.application.session import SessionState
from autopark.application.straight_trial import straight_trial_matches
from autopark.application.vehicle_link import VehicleLinkError
from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import Rig
from tests.test_fsd_drive import wait_plan
from tests.test_fsd_goal_sync import install_map, observer


def reverse_control():
    return LidarThrottle(segment_launch=True, launch_cap=.60, reverse_trial=True)


def command(ctl, t, sample, speed=0., remaining=.50, target=-.03):
    return ctl.update(target, speed, remaining, t, stationary=speed == 0.,
                      launch_sample_t=sample, speed_sample_t=sample)


def test_reverse_requests_manual_level_once_stops_on_time_and_never_sends_forward():
    ctl = reverse_control()
    values = [command(ctl, i/50, (i//5)/10) for i in range(50)]
    assert values == pytest.approx([-.60] * 50)
    with pytest.raises(ControlStop) as exc:
        command(ctl, 1., 1.)
    assert exc.value.code == "C1_NO_PROGRESS"
    ctl.reset()
    with pytest.raises(ControlStop) as exc:
        command(ctl, .1, .1, target=.03)
    assert exc.value.code == "C1_TRIAL_DIRECTION"


def test_reverse_zero_does_not_extend_deadline_or_revive_arrival():
    ctl = reverse_control()
    assert command(ctl, 0., 0.) == pytest.approx(-.60)
    assert command(ctl, .8, .8, target=0.) == 0.
    assert command(ctl, .9, .9) == pytest.approx(-.48)
    with pytest.raises(ControlStop) as exc:
        command(ctl, 1., 1.)
    assert exc.value.code == "C1_NO_PROGRESS"
    ctl.reset()
    assert command(ctl, 0., 0., remaining=.02, target=0.) == 0.
    assert command(ctl, .1, .1, remaining=.04) == 0.


def test_reverse_handoff_keeps_sign_and_does_not_relaunch_after_stop():
    ctl = reverse_control()
    for n in range(7):
        last = command(ctl, n/10, n/10)
    assert last == pytest.approx(-.60)
    assert command(ctl, .7, .7, remaining=.494) == pytest.approx(-.52)
    assert ctl.handoff_active and not ctl.launch_available
    assert command(ctl, .74, .7, speed=-.017, remaining=.492) == pytest.approx(-.52)
    assert command(ctl, .81, .8, speed=-.03, remaining=.491) == pytest.approx(-.45)
    assert not ctl.handoff_active and ctl.launch_extra == 0.
    assert command(ctl, .9, .9, remaining=.024) == 0.
    assert command(ctl, 1., 1., remaining=.031) == 0.
    assert command(ctl, 1.1, 1.1, remaining=.032, target=0.) == 0.
    assert command(ctl, 1.2, 1.2, remaining=.035) == 0.


@pytest.mark.parametrize("stamp", [None, math.nan, .29, .51, .62])
def test_reverse_boost_rejects_bad_samples(stamp):
    ctl = reverse_control()
    for n in range(4):
        command(ctl, n/10, n/10)
    assert command(ctl, .5, stamp) == pytest.approx(-.48)
    assert not ctl.launch_available and not ctl.handoff_active
    assert command(ctl, .61, .6) == pytest.approx(-.48)


def test_reverse_boost_cancels_at_stop_reserve_or_if_sample_too_old():
    for stamp, distance in ((.44, .50), (.60, .20)):
        ctl = reverse_control()
        for n in range(5):
            command(ctl, n/10, n/10)
        assert command(ctl, .6, stamp, remaining=distance) == pytest.approx(-.48)
        assert not ctl.launch_available and not ctl.handoff_active


@pytest.mark.parametrize("speed,code", [(.03, "C1_WRONG_DIRECTION"), (-.241, "C1_OVERSPEED")])
def test_reverse_launch_cannot_mask_motion_fault(speed, code):
    ctl = reverse_control()
    for i in range(5):
        command(ctl, i/10, i/10)
    with pytest.raises(ControlStop) as exc:
        command(ctl, .5, .5, speed=speed)
    assert exc.value.code == code


@pytest.mark.parametrize("threshold", [130, 131, 145, 150, 151, 175, 176])
def test_dedicated_reverse_trial_with_static_friction(threshold):
    rig = Rig(-.5, breakaway=threshold)
    try:
        rig.link._segment_launch = False
        rig.link.reverse_trial = True
        rig.run()
        assert not rig.link.demo_assist_active and rig.link._end_disarmed
        assert rig.peak <= 175
        packets = FrameParser().feed(b"".join(rig.port.written))
        sent = {m.sequence: m for m in packets if isinstance(m, Command) and m.enable}
        assert sent and all(-175 <= v.speed_mm_s <= 0 for v in sent.values())
        for row in rig.link.command_rows:
            if not row["sent"] or row["kind"] != "TRACK":
                continue
            msg = sent[row["seq"]]
            if "khởi hành" in row["note"]:
                assert msg.validity_ms <= 100 and row["obs_speed_mps"] == 0.
            else:
                assert abs(msg.speed_mm_s) <= 130
        if threshold <= 175:
            assert rig.session.state == SessionState.COMPLETED
            assert abs(rig.x + .50) < .05
        else:
            assert rig.x == 0 and rig.session.state == SessionState.STOPPED
            assert rig.session.world.time <= 1.05
            assert "C1_NO_PROGRESS" in {ev.code for ev in rig.session.safety_events}
    finally:
        rig.close()


@pytest.mark.parametrize("issue", ["silent", "obstacle", "stall"])
def test_reverse_never_pushes_through_a_failed_check(issue):
    rig = Rig(-.5, breakaway=176)
    try:
        rig.link._segment_launch = False
        rig.link.reverse_trial = True
        rig.run(issue)
        assert rig.x == 0. and rig.session.state in (SessionState.STOPPED, SessionState.FAULT)
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        stop = next(r for r in rig.link.command_rows if r["kind"] == "STOP" and r["sent"])
        assert stop["t_session"] <= {"silent": .78, "obstacle": .62, "stall": 1.05}[issue]
        assert not any(r["sent"] and r["kind"] == "TRACK" and r["t_session"] > stop["t_session"]
                       for r in rig.link.command_rows)
    finally:
        rig.close()


def test_reverse_delayed_motion_cancels_assist_at_next_scan():
    ctl = LidarThrottle.parking((-1,), reverse_trial=True)
    for k in range(8):
        assert command(ctl, .1*k, .1*k) == pytest.approx(-min(.70, .60+.02*k))
    assert abs(command(ctl, .8, .8, speed=-.025, remaining=.494)) <= .52
    assert not ctl.launch_available
    assert abs(command(ctl, .9, .9, remaining=.493)) <= .52


def test_reverse_rechecks_origin_length_and_phase_before_motion():
    from autopark.control.tracker import TrackerOutput

    rig = Rig(-.5)
    try:
        link = rig.link
        link.reverse_trial = True
        path = rig.session.trajectory
        shifted = replace(path, points=[replace(p, pose=replace(p.pose, y=p.pose.y+.04))
                                        for p in path.points])
        link.prepare_trajectory(shifted)
        with pytest.raises(VehicleLinkError, match="điểm xuất phát"):
            link._open_run(rig.session.scenario, rig.session.cfg, .01)
        link.prepare_trajectory(path)
        with pytest.raises(VehicleLinkError):
            link.prepare_trajectory(replace(path, points=[*path.points[:-1], replace(path.points[-1], s=.8)]))
        with pytest.raises(VehicleLinkError, match="điểm xuất phát"):
            link._open_run(rig.session.scenario, rig.session.cfg, .01)
        link.prepare_trajectory(path)
        out = TrackerOutput(-.03, 0., 0, 0, .5, 0., 0., None, False, "PRESET_STEER")
        with pytest.raises(ControlStop) as exc:
            link._send_target(0., out, Mock())
        assert exc.value.code == "C1_TRIAL_PHASE"
        assert rig.fw.state == State.DISARMED and rig.peak == 0
    finally:
        rig.close()


@pytest.mark.parametrize("speed,remaining,stamp,extra", [
    (.107, .17, .3, .05),   # Gần 33 cm đã đi ở lượt có tải, còn chỗ hãm.
    (.06, .13, .3, .05),
    (.15, .17, .3, 0.),     # Xe nhanh hơn dải bù.
    (.107, .04, .3, 0.),    # Phải giảm tốc.
    (.107, .17, .1, 0.),    # Vận tốc cũ.
    (0., .13, .3, 0.),      # Không tái khởi hành.
])
def test_reverse_rolling_bias_only_during_confirmed_motion(speed, remaining, stamp, extra):
    levels = []
    for cap in (.60, .70):
        ctl = LidarThrottle(segment_launch=True, launch_cap=cap, reverse_trial=True)
        command(ctl, 0., 0.)
        command(ctl, .1, .1, speed=-.05, remaining=.49, target=-.07)
        value = command(ctl, .3, stamp, speed=-speed, remaining=remaining, target=-.07)
        assert -.52 <= value <= 0. and not ctl.launch_available
        levels.append(-value)
        assert command(ctl, .4, .4, speed=-.04, remaining=.024, target=-.07) == 0.
    assert levels[1] == pytest.approx(min(.52, levels[0]+extra))


def test_loaded_reverse_advances_once_per_scan_and_exits_at_motion():
    ctl = LidarThrottle(segment_launch=True, launch_cap=.70, reverse_trial=True)
    ramp = [command(ctl, i/50, (i//5)/10) for i in range(35)]
    assert ramp == pytest.approx([-min(.70, .60+.02*(i//5)) for i in range(35)])
    assert -.52 <= command(ctl, .7, .7, remaining=.494) <= 0
    assert -.52 <= command(ctl, .8, .8, remaining=.493) <= 0
    assert not ctl.launch_available
    for bad_sample in [None, .08, .29, .41, math.nan]:
        ctl.reset()
        command(ctl, 0., 0.)
        command(ctl, .1, .1)
        assert -.52 <= command(ctl, .3, bad_sample) <= 0.
        assert not ctl.launch_available
    with pytest.raises(ValueError):
        LidarThrottle(segment_launch=True, launch_cap=.70)
    with pytest.raises(ValueError):
        LidarThrottle(segment_launch=True, launch_cap=.71, reverse_trial=True)


@pytest.mark.parametrize("threshold,issue", [
    (160, None), (175, None), (176, None), (176, "obstacle"), (176, "silent")])
def test_default_reverse_obeys_stop_and_new_run_needs_a_fresh_launch(threshold, issue):
    rig = Rig(-.5, breakaway=threshold)
    try:
        rig.link._segment_launch = False
        # STOP làm mất hiệu lực đường cũ. Dùng bản sao hợp lệ để kiểm lượt sau.
        new_path = replace(rig.session.trajectory)
        rig.link.reverse_trial = True
        rig.run(issue)
        assert rig.link.throttle.adaptive_parking
        assert rig.peak <= 175 and all(-175 <= v <= 0 for v in rig.efforts)
        assert rig.link._end_disarmed
        if threshold <= 175:
            assert rig.session.state == SessionState.COMPLETED
            assert abs(rig.x + .50) < .05
        else:
            assert rig.x == 0 and rig.session.state in (SessionState.STOPPED, SessionState.FAULT)
            # Khi mất C1, phiên còn đợi xác nhận đứng yên sau STOP.
            # Kiểm thời điểm cắt ga trên dây thay vì thời điểm kết thúc chờ.
            stop = next(r for r in rig.link.command_rows if r["kind"] == "STOP" and r["sent"])
            assert stop["t_session"] <= {"silent": .78, "obstacle": .62, None: 1.05}[issue]
            assert not any(r["sent"] and r["kind"] == "TRACK" and r["t_session"] > stop["t_session"]
                           for r in rig.link.command_rows)
            if issue == "silent":
                assert rig.session.state == SessionState.FAULT
        rig.link.prepare_trajectory(new_path)
        assert rig.link.throttle.launch_cap == .70 and rig.link.throttle.launch_extra == 0
    finally:
        rig.close()


def test_reverse_curve_trim_is_only_for_fresh_slow_rolling_with_reserve():
    ctl = LidarThrottle.parking((-1,))
    command(ctl, 0., 0.)
    command(ctl, .1, .1, speed=-.04, remaining=.49, target=-.1)
    command(ctl, .25, .25, speed=-.05, remaining=.48, target=-.1)
    args = dict(tracking=-.52, target=-.1, speed=-.05, steer=.38, remaining=.48, now=.25, sample_t=.25)
    assert ctl.reverse_curve_fraction(**args) == pytest.approx(-.66)
    for speed in (-.07, -.08, -.09):
        assert -.66 < ctl.reverse_curve_fraction(**{**args, "speed":speed}) < -.52
    assert ctl.reverse_curve_fraction(**{**args, "speed":-.08}) == pytest.approx(-.59)
    assert -.66 < ctl.reverse_curve_fraction(**{**args, "remaining":.23}) < -.52
    for issue in (dict(speed=0.), dict(speed=-.10), dict(speed=.04), dict(sample_t=.1),
                  dict(steer=0.), dict(remaining=.2), dict(target=0.), dict(sample_t=None)):
        assert ctl.reverse_curve_fraction(**{**args, **issue}) == -.52
    assert ctl.reverse_curve_fraction(**{**args, "tracking":0.}) == 0.
    assert command(ctl, .30, .30, remaining=.02, target=0.) == 0.
    assert ctl.reverse_curve_fraction(**args) == -.52


def test_reverse_assist_refuses_wrong_path_or_parking():
    rig = Rig(-.5)
    try:
        link = rig.link
        path = rig.session.trajectory
        link.reverse_trial = True
        last = path.points[-1]
        short = replace(last, pose=replace(last.pose, x=last.pose.x+.02))
        for endpoint in (short, replace(last, direction=1), replace(last, steer=.15)):
            with pytest.raises(VehicleLinkError):
                link.prepare_trajectory(replace(path, points=[*path.points[:-1], endpoint]))
        link.parking_demo = True
        with pytest.raises(VehicleLinkError):
            link.prepare_trajectory(path)
        assert rig.fw.state == State.DISARMED and rig.peak == 0
    finally:
        rig.close()


@pytest.mark.parametrize("tab", ["fsd_2d", "fsd_beta"])
@pytest.mark.parametrize("method", ["menu", "shortcut", "legacy"])
def test_reverse_shortcuts_only_plan_on_visible_panel(observer, monkeypatch, tab, method):
    app, parent = observer
    panel, bar, _ = install_map(observer)
    parent.tabs.setCurrentWidget(getattr(parent, tab))
    parent.show()
    parent.activateWindow()
    parent.tabs.tabBar().setFocus()
    app.processEvents()
    confirm = Mock()
    monkeypatch.setattr(QMessageBox, "question", confirm)
    plan = Mock(wraps=panel.plan_straight)
    monkeypatch.setattr(panel, "plan_straight", plan)
    status = panel.fsd_status if tab == "fsd_2d" else bar.status
    assert status.isVisible()
    assert not any("có tải" in a.text() for a in status.actions())
    if method == "menu":
        next(a for a in status.actions() if a.text() == "Lùi thẳng 50 cm").trigger()
    else:
        modifiers = Qt.KeyboardModifier.ControlModifier
        if method == "legacy":
            modifiers |= Qt.KeyboardModifier.ShiftModifier
        key = Qt.Key.Key_F5 if method == "legacy" else Qt.Key.Key_F6
        QTest.keyClick(parent.tabs.tabBar(), key, modifiers)
    plan.assert_called_once_with(reverse=True)
    wait_plan(panel, app)
    panel._refresh_status()
    bar.refresh(force=True)
    assert panel.session.state == SessionState.READY
    assert panel._active_trial() and panel._straight_trial[1]
    assert straight_trial_matches(panel.session.scenario.start, panel.session.trajectory, True)
    assert "Lùi thẳng 50 cm" in status.text()
    assert panel.session.run_link is None
    confirm.assert_not_called()
