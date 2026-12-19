"""Phát lại mốc khởi hành khó trên sàn và kiểm tra riêng đoạn chuyển sang ga bám."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import Rig


def step(ctl, t, stamp, remaining=.493, speed=0., target=.03):
    return ctl.update(target, speed, remaining, t, stationary=speed == 0.,
                      launch_sample_t=stamp, speed_sample_t=stamp)


def started():
    ctl = LidarThrottle(launch_cap=.60, forward_handoff=True)
    for n in range(4):
        step(ctl, .1*n, .1*n, .50)
    assert step(ctl, .4, .4) == pytest.approx(.52)
    assert ctl.handoff_active and not ctl.launch_available and ctl.launch_extra == 0.
    return ctl


def test_first_weak_motion_keeps_tracking_level_until_target_catches_up():
    # Mốc I/O và tư thế đã công bố lúc 03:04:24. Bỏ nhịp đọc lặp không đổi ga.
    samples = [
        (0., -.10743, .498954), (.0453, -.00954, .498808), (.1971, .09088, .499269),
        (.2589, .19143, .498045), (.3580, .28919, .495961),
        (.4945, .38966, .493900), (.5135, .38966, .493900),
        (.5443, .49017, .491821, .019169), (.6467, .49017, .489841, .019169, .15),
    ]
    for enabled in (False, True):
        ctl = LidarThrottle(launch_cap=.60, forward_handoff=enabled)
        values = [step(ctl, *args) for args in samples]
        assert values[:5] == pytest.approx([.48, .48, .50, .52, .54])
        expected = [.52, .52, .52, .52] if enabled else [.48, .48, .460831, .52]
        assert values[5:] == pytest.approx(expected)
        assert not ctl.handoff_active and not ctl.launch_available
        # Dữ liệu cũ vẫn đứng yên sau đó, phải báo kẹt dù giữ nguyên mức bám.
        step(ctl, .72, .59, .489, .0165, .15)
        with pytest.raises(ControlStop) as stop:
            step(ctl, 1.74, 1.69, .488, 0., .15)
        assert stop.value.code == "C1_NO_PROGRESS"


def test_fade_uses_absolute_time_and_never_restarts():
    a, b = started(), started()
    for t in (.41, .42, .455, .47):
        step(a, t, .4)
    late = step(a, .48, .4)
    assert .48 < late < .52
    assert late == pytest.approx(step(b, .48, .4))
    assert step(a, .501, .50) == pytest.approx(.48)
    assert step(a, .61, .60) == pytest.approx(.48)
    assert not a.handoff_active and not a.launch_available
    a.reset()
    assert step(a, 1., 1., .5) == pytest.approx(.48)
    assert step(a, 1.11, 1.1, .5) == pytest.approx(.50)


@pytest.mark.parametrize("stamp", [None, float("nan"), .39, .47])
def test_invalid_sample_cuts_handoff_without_rearming(stamp):
    ctl = started()
    assert step(ctl, .45, stamp) == pytest.approx(.48)
    assert not ctl.handoff_active
    assert step(ctl, .48, .47) == pytest.approx(.48)


@pytest.mark.parametrize("stamp", [.08, .30])
def test_bad_scan_during_straight_launch_cannot_start_handoff(stamp):
    ctl = LidarThrottle(launch_cap=.60, forward_handoff=True)
    step(ctl, 0., 0., .50)
    step(ctl, .1, .1, .50)
    assert step(ctl, .31, stamp, .50) == pytest.approx(.48)
    assert step(ctl, .41, .4) == pytest.approx(.48)
    assert not ctl.handoff_active and not ctl.launch_available


@pytest.mark.parametrize("speed,target,remaining", [
    (0., .03, .501), (.03, .03, .493), (.05, .03, .493), (0., .01, .493),
    (0., 0., .493), (0., -.03, .493), (0., .03, .20), (0., .03, .01),
])
def test_handoff_never_overrides_tracking_or_stopping(speed, target, remaining):
    ctl = started()
    value = step(ctl, .44, .43, remaining, speed, target)
    assert not ctl.handoff_active
    assert value == pytest.approx(0. if target <= 0. or remaining == .01 else .45 + target - speed)


@pytest.mark.parametrize("speed,code", [(-.02, "C1_WRONG_DIRECTION"), (.241, "C1_OVERSPEED")])
def test_handoff_cannot_override_motion_faults(speed, code):
    ctl = started()
    with pytest.raises(ControlStop) as stop:
        step(ctl, .44, .43, speed=speed)
    assert stop.value.code == code


def test_handoff_enablement_is_specific_to_forward_straight_trial():
    rig = Rig()
    try:
        link = rig.link
        path = rig.session.trajectory
        link.prepare_trajectory(path)
        assert link.throttle.forward_handoff
        link.parking_demo = True
        link.prepare_trajectory(path)
        assert link.throttle.adaptive_parking and link.throttle.forward_handoff
        link.parking_demo = False
        last = path.points[-1]
        short = replace(last, pose=replace(last.pose, x=last.pose.x-.04))
        link.prepare_trajectory(replace(path, points=[*path.points[:-1], short]))
        assert not link.throttle.forward_handoff
    finally:
        rig.close()


def test_forward_curve_holds_only_tracking_effort_while_creeping():
    rig = Rig()
    try:
        link = rig.link
        link.parking_demo = True
        path = rig.session.trajectory
        curve = replace(path, points=[replace(point, steer=-.13) for point in path.points])
        link.prepare_trajectory(curve)
        ctl = link.throttle
        assert ctl.forward_handoff and ctl.segment_launch
        assert ctl.launch_cap == .60 and ctl.throttle_cap == .52
        for k in range(3):
            step(ctl, .1*k, .1*k, 1.130)
        assert step(ctl, .3, .3, 1.124, .029) == pytest.approx(.52)
        assert ctl.handoff_active and not ctl.launch_available
        assert step(ctl, .42, .4, 1.120, .032, .1) <= .52
        assert not ctl.handoff_active
        ctl.reset()
        for k in range(3):
            step(ctl, .1*k, .1*k, 1.130)
        assert step(ctl, .3, None, 1.124, .029) == pytest.approx(.451)
        assert not ctl.handoff_active
        link.prepare_trajectory(replace(curve, points=[replace(pt, direction=-1) for pt in curve.points]))
        assert not link.throttle.forward_handoff
    finally:
        rig.close()


def test_turning_start_is_recomputed_for_each_trajectory():
    rig = Rig()
    try:
        link = rig.link
        path = rig.session.trajectory
        curve = replace(path, points=[replace(pt, steer=.13) for pt in path.points])
        link.parking_demo = True
        link.prepare_trajectory(curve)
        ctl = link.throttle
        assert ctl.adaptive_parking
        assert [step(ctl, k*.1, k*.1, .5) for k in range(6)] == pytest.approx([.52,.54,.56,.58,.60,.60])
        assert step(ctl, .6, .6, .494, .0295) == pytest.approx(.52)
        assert step(ctl, .71, .7, .49, .025, .10) <= .52
        assert step(ctl, .8, .8, .49) <= .52
        with pytest.raises(ControlStop) as stop:
            step(ctl, 1.85, 1.85, .49)
        assert stop.value.code == "C1_NO_PROGRESS"
        link.prepare_trajectory(curve)
        assert link.throttle.launch_cap == .60 and link.throttle.launch_extra == 0
        link.prepare_trajectory(replace(curve, points=[replace(pt, direction=-1) for pt in curve.points]))
        assert link.throttle.launch_cap == .70
        assert not link.throttle.forward_handoff
    finally:
        rig.close()


def test_handoff_packet_has_short_expiry_and_no_rearming_after_command_gap():
    rig = Rig()
    try:
        rig.link._segment_launch = False
        rig.session.start_run()
        link = rig.link
        assert link.throttle.forward_handoff
        out = SimpleNamespace(phase="TRACK", lateral_error=0., heading_error=0., target_speed=.03,
                              target_steer=0., distance_to_end=.5, done=False, segment=0, index=0)
        state = SimpleNamespace(steer=0., speed=0.)
        start = rig.clock()
        # Bo giả nhận ga theo nhịp 50 Hz, C1 chỉ cấp mốc mới ở 10 Hz.
        for n in range(21):
            if n:
                rig.port.advance(20)
                rig.io.poll(block=False)
            link._speed_sample_t = start + (n // 5)*.1
            if n == 20:
                out.distance_to_end = .493
            seq, note = link._send_target(n*.02, out, state)
        assert link.throttle.handoff_active and "chuyển sang ga bám" in note
        packets = FrameParser().feed(b"".join(rig.port.written))
        msg = next(v for v in packets if isinstance(v, Command) and v.sequence == seq)
        assert msg.speed_mm_s == 130 and msg.validity_ms <= 100
        assert link._boost_guard_until > rig.clock()
        rig.port.advance(110)
        with pytest.raises(ControlStop) as stop:
            link._send_target(.51, out, state)
        assert stop.value.code == "C1_COMMAND_GAP"
        rig.port.advance(550)
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
    finally:
        rig.close()
