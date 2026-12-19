"""Giả lập C1 hết hạn ngay trong lúc tính ga trên bo giả."""

from dataclasses import replace

import pytest

from autopark.application.session import SessionState
from tests.test_c1_pose_handoff import packets, rig
from tests.test_reverse_curve_control import turn


@pytest.mark.parametrize("rig", [.50, -.50], indirect=True)
@pytest.mark.parametrize("case,code", [
    ("active", None), ("published", None), ("queued", "STALE_POSE"),
    ("different", "STALE_POSE"), ("expired", "C1_COMMAND_GAP"),
    ("stop", "FSD_UI_TIMEOUT"),
])
def test_pose_expires_during_throttle_update(rig, monkeypatch, case, code):
    r, link = rig, rig.link
    link.local_pi = True
    link.start_permitted = lambda: True
    stamp = r.source.latest().t
    for tick in range(1, 12):
        r.port.advance(20)
        if tick == 5:
            angles, ranges = r.scanner.scan(r.truth)
            scan = replace(r.source.last_scan, angles_rad=tuple(angles), ranges_m=tuple(ranges),
                           stamp=replace(r.source.last_scan.stamp, t=r.clock()))
            r.source.on_scan(scan, t_perf=r.clock())
        r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING
    assert link._curve_sample == stamp
    r.port.advance(20)
    expiry = link._command_expires_at
    cut = len(packets(r))
    old_extra = link.throttle.turn_extra
    link._curve_fraction = link._control_trace[-1]["fraction"]
    if case == "different":
        link._curve_sample = stamp - .1
    previous_stamp = link._curve_sample
    update = type(link.throttle).update
    snapshot = r.source._snapshot
    calls = []

    def delayed(controller, *args, **kwargs):
        value = update(controller, *args, **kwargs)
        calls.append(value)
        controller.turn_extra = old_extra + .01
        # Tuổi mẫu tăng từ 240 lên 251 ms sau khi đã tính ga.
        r.port.advance(11)
        if case == "expired":
            link._command_expires_at = r.io.now()
        elif case == "stop":
            link.start_permitted = lambda: False
        elif case not in ("active", "queued"):
            assert r.source.pump() == 1
        return value

    def publish(step):
        r.session.advance(.02)
        snapshot(step)

    with monkeypatch.context() as patch:
        patch.setattr(type(link.throttle), "update", delayed)
        if case == "active":
            patch.setattr(r.source, "_snapshot", publish)
            assert r.source.pump() == 1
        else:
            r.session.advance(.02)

    assert len(calls) == 1 and calls[0] != 0
    sent = [p for p in packets(r)[cut:] if p.enable]
    assert not any(p.speed_mm_s for p in sent)
    if code:
        assert not sent
        assert r.session.state != SessionState.RUNNING
        assert r.session.safety_events[0].code == code
        return

    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert len(sent) == 1 and 0 < sent[0].validity_ms <= 80
    assert link._command_expires_at <= min(expiry, stamp + .33) + 1e-9
    assert link._waiting_stamp == link._curve_sample == previous_stamp
    assert link._curve_fraction is None and link._last_tracking_fraction is None
    assert not link._reverse_seqs and link.throttle.turn_extra == old_extra
    assert link.command_rows[-1]["kind"] == "C1_WAIT"
    assert r.session.targets.speed == 0 and r.session.last_output is None
    r.port.advance(20)
    r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert link._speed_sample_t == r.source.latest().t > stamp
    assert link._waiting_stamp is None
    assert link.command_rows[-1]["kind"] == "TRACK"
    assert packets(r)[-1].speed_mm_s * calls[0] > 0


@pytest.mark.parametrize("rig", [.5, -.5], indirect=True)
@pytest.mark.parametrize("fault", ["ok", "queued", "ttl", "stop", "brake", "lost"])
def test_launch_repeated_scan_in_flight(rig, monkeypatch, fault):
    """Vòng trước 152 ms, vòng kế 52 ms. Chỉ nhường khi còn đủ hạn."""
    from autopark.application.vehicle_link import WaitingForPose
    from autopark.control import ControlStop
    link = rig.link
    link.local_pi = True
    link.start_permitted = lambda: fault != "stop"
    out, observed = link._last_sweep
    now = rig.io.now()
    stamp = now - .152
    expiry = now + (.03 if fault=="ttl" else .08)
    link._command_expires_at = expiry
    link._speed_sample_t = link._curve_sample = stamp
    if fault=="brake":
        out = replace(out,distance_to_end=.01)
    observed = replace(observed,speed=0.)
    def corridor():
        if fault=="lost":
            raise ControlStop("STALE_TELEMETRY", "Mất IMU")
    monkeypatch.setattr(link, "_check_wait_corridor", corridor)
    monkeypatch.setattr(link.pose_source, "active_successor", lambda *_: None if fault=="queued" else (object(),stamp+.1))
    count = len(packets(rig))
    if fault=="ok":
        with pytest.raises(WaitingForPose):
            link._yield_to_next_scan(now, stamp, out, observed)
        assert link.command_rows[-1]["kind"]=="C1_RESAMPLE"
        # Cùng dấu thời gian không được nhường nhịp lần hai.
        link._yield_to_next_scan(now,stamp,out,observed)
    elif fault in ("stop","lost"):
        with pytest.raises(ControlStop) as err:
            link._yield_to_next_scan(now, stamp, out, observed)
        assert err.value.code == ("STALE_TELEMETRY" if fault=="lost" else "FSD_UI_TIMEOUT")
    else:
        link._yield_to_next_scan(now, stamp, out, observed)
    assert len(packets(rig)) == count and link._command_expires_at == expiry


@pytest.mark.parametrize("fault", ["active", "absent", "late", "stop", "different", "blocked", "published"])
def test_pending_tracking_requires_inflight_successor(turn, monkeypatch, fault):
    """Nhịp vượt hạn bù lúc xe đang lăn, không dùng dấu thời gian vòng kế."""
    from types import SimpleNamespace
    from autopark.application.vehicle_link import PoseSample
    from autopark.control import ControlStop
    from autopark.domain.types import Pose, VehicleState
    link = turn.link
    monkeypatch.setattr(link, "local_pi", True)
    monkeypatch.setattr(link, "_running", True)
    link.start_permitted = lambda: fault != "stop"
    t = turn.clock()
    stamp = t-.152
    link._curve_sample = link._speed_sample_t = stamp
    link._command_expires_at = t + (.01 if fault=="late" else .065)
    link._curve_fraction = -.586
    out = SimpleNamespace(target_speed=-.12, target_steer=.22, segment=0, distance_to_end=.65,
                          phase="TRACK", index=1, lateral_error=0., heading_error=0., done=False)
    point = Pose(0.,0.,0.)
    obs = VehicleState(point,-.087,.22,t)
    link._last_sweep = (out,obs)
    raw = stamp-.1 if fault=="different" else stamp
    link._raw_observation = PoseSample(point,raw,"lidar_c1_localize",False,longitudinal_mps=obs.speed)
    ctl=link.throttle
    ctl.update(-.12,-.08,.75,t-.25,stationary=False,speed_sample_t=t-.25)
    ctl.update(-.12,-.087,.65,t-.15,stationary=False,speed_sample_t=stamp)
    monkeypatch.setattr(link.pose_source,"active_successor",lambda *_: None if fault=="absent" else (object(),stamp+.1))
    def corridor():
        if fault=="blocked":
            raise ControlStop("C1_OBSTACLE","Vật cản")
    monkeypatch.setattr(link,"_check_wait_corridor",corridor)
    if fault=="published":
        from autopark.application.vehicle_link import WaitingForPose
        candidate = replace(link._raw_observation, t=stamp+.10)
        monkeypatch.setattr(link.pose_source,"active_successor",lambda *_:None)
        monkeypatch.setattr(link.pose_source,"has_successor",lambda *_:True)
        monkeypatch.setattr(link.pose_source,"latest",lambda:candidate)
        saved = ctl.checkpoint()
        limit = link._command_expires_at
        before = turn.io.stats.commands_sent
        with pytest.raises(WaitingForPose):
            link._pending_tracking(stamp, out, obs, -.52, -.586, t=t, saved=saved)
        assert link.throttle is saved and link._waiting_stamp==stamp
        assert limit==link._command_expires_at and before==turn.io.stats.commands_sent
    elif fault=="blocked":
        with pytest.raises(ControlStop):
            link._pending_tracking(stamp,out,obs,-.52,-.586)
    else:
        result=link._pending_tracking(stamp,out,obs,-.52,-.586)
        if fault=="active":
            assert -.52 <= result < 0.
        else:
            assert result is None
    assert link._speed_sample_t==stamp


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("fault", ["ok", "gap", "absent", "expired", "wrong_way", "lost"])
def test_new_pose_crosses_boost_age_without_increasing_throttle(turn, monkeypatch, sign, fault):
    """Mẫu mới qua 120 ms trong lúc tính lệnh, trước vòng đang khớp."""
    from types import SimpleNamespace
    from autopark.application.vehicle_link import PoseSample
    from autopark.domain.types import Pose, VehicleState
    from autopark.control.lidar_throttle import LidarThrottle
    link = turn.link
    monkeypatch.setattr(link,"local_pi",True)
    monkeypatch.setattr(link,"_running",True)
    link.start_permitted = lambda: True
    now = turn.clock()
    stamp = now - (.151 if fault=="expired" else .1203)
    link._speed_sample_t = stamp
    link._curve_sample = stamp - (.225 if fault=="gap" else .100)
    link._command_expires_at = now + .214
    link._last_tracking_fraction = sign*.47023
    pose = Pose(.2, .1, .25)
    speed = sign*.08609
    obs = VehicleState(pose, speed, .273, now)
    out = SimpleNamespace(target_speed=sign*.10796, target_steer=.2376, distance_to_end=.472, segment=1)
    link._last_sweep = (out,obs)
    link._raw_observation = PoseSample(pose, stamp, "lidar_c1_localize", False,
        longitudinal_mps=speed if fault!="wrong_way" else -speed)
    ctl = link.throttle = LidarThrottle.parking((sign,))
    for t in (stamp-.10,stamp):
        ctl.update(out.target_speed,speed,.6,t,stationary=False,speed_sample_t=t)
    monkeypatch.setattr(link.pose_source, "active_successor",
                        lambda *_:None if fault=="absent" else (object(),stamp+.1))
    monkeypatch.setattr(link,"_check_wait_corridor",lambda:None)
    if fault=="lost":
        link._pose_fault = "LOST"
    expiry = link._command_expires_at
    result=link._pending_tracking(stamp,out,obs,sign*.48,sign*.59)
    if fault=="ok":
        assert 0. < sign*result <= .47023
    else:
        assert result is None
    assert link._command_expires_at==expiry
