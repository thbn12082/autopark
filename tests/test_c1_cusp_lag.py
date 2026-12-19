"""Tái hiện một vòng C1 mất 220 ms khi đang hãm tại điểm đổi chiều.

Chỉ thay đầu ra bộ bám để tạo STOP_AT_CUSP trên đường tổng hợp.
FsdVehicleLink giữ trạng thái chờ và hạn lệnh. I/O qua bo giả của Rig.
"""

from dataclasses import replace
from threading import Event

import pytest

from autopark.application.session import SessionState
from autopark.transport.protocol import State
from tests.test_c1_pose_handoff import packets, rig


def _wait_tick(r):
    link = r.link
    expiry = link._command_expires_at
    stamp = link._speed_sample_t
    count = len(packets(r))
    r.port.advance(20)
    r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert r.session.targets.speed == 0 and r.session.last_output is None
    assert link._speed_sample_t == stamp
    assert r.io.now() < link._command_expires_at <= expiry
    assert len(packets(r)) == count
    assert r.fw.effort_permille == 0


@pytest.fixture
def cusp(rig, monkeypatch):
    r = rig
    link, src = r.link, r.source
    link.local_pi = True
    link.start_permitted = lambda: True
    assert link._last_sweep is not None
    command = link.command

    def stop_at_cusp(t, out, observed):
        out = replace(out, phase="STOP_AT_CUSP", target_speed=0., distance_to_end=0.)
        return command(t, out, observed)

    monkeypatch.setattr(link, "command", stop_at_cusp)
    # Chờ số đo đứng yên và phản hồi ga 0 thật từ bo giả.
    for i in range(1, 51):
        r.port.advance(20)
        if i % 5 == 0:
            r.scan()
        r.session.advance(.02)
        assert r.session.state == SessionState.RUNNING, r.session.stop_reason
        if (i % 5 == 0 and src.latest().longitudinal_mps == 0.
                and link._confirmed_neutral()):
            break
    else:
        pytest.fail("Chưa xác nhận đứng yên tại điểm đổi chiều")

    stamp = src.latest().t
    assert stamp == pytest.approx(r.clock())
    # Thu vòng kế ở +100 ms, công bố ở +320 ms. Vòng thô vẫn đến đều.
    src.threaded = True
    try:
        for ms in range(20, 241, 20):
            r.port.advance(20)
            if ms % 100 == 0:
                r.scan(process=False)
            if ms == 100:
                pending = src._queue.popleft()
                src._processing_t = pending.t_perf
                src._processing_done = Event()
            r.session.advance(.02)
            assert r.session.state == SessionState.RUNNING, r.session.stop_reason

        assert link._speed_sample_t == link._curve_sample == stamp
        assert link.command_rows[-1]["phase"] == "STOP_AT_CUSP"
        assert link._confirmed_neutral()
        assert src.has_successor(stamp, link.params.pose_age_limit_s)
        cmd = packets(r)[-1]
        assert cmd.enable and cmd.speed_mm_s == 0
        assert cmd.sequence == link.command_rows[-1]["seq"]
        assert link._command_expires_at > stamp + link.params.pose_age_limit_s + .080
        _wait_tick(r)
        assert r.clock() - stamp == pytest.approx(.260)
        yield r, pending
    finally:
        src.threaded = False


@pytest.mark.parametrize("rig", [.50, -.50], indirect=True)
def test_cusp_waits_for_220_ms_scan_without_resending(cusp):
    r, pending = cusp
    _wait_tick(r)
    r.port.advance(20)
    r.scan(process=False)
    expiry = r.link._command_expires_at
    count = len(packets(r))
    r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert len(packets(r)) == count
    assert r.io.now() < r.link._command_expires_at <= expiry
    assert r.fw.effort_permille == 0

    r.port.advance(20)
    assert r.clock() - pending.t_perf == pytest.approx(.220)
    r.source._process(pending)
    r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert r.link._speed_sample_t == r.source.latest().t == pending.t_perf
    assert not any(p.speed_mm_s for p in packets(r)[count:])
    assert r.fw.effort_permille == 0


@pytest.mark.parametrize("fault,code", [
    ("imu", "STALE_TELEMETRY"), ("feed", "STALE_POSE"),
    ("expired", "C1_COMMAND_GAP"), ("stop", "FSD_UI_TIMEOUT"),
    ("timeout", None),
])
def test_cusp_wait_stops_on_fault_or_deadline(cusp, monkeypatch, fault, code):
    r, _ = cusp
    if fault == "imu":
        latest = r.io.latest
        monkeypatch.setattr(r.io, "latest", lambda: replace(latest(), imu=None))
    elif fault == "feed":
        r.source.set_feed_kind(None)
    elif fault == "expired":
        r.link._command_expires_at = r.io.now()
    elif fault == "stop":
        r.link.start_permitted = lambda: False
    else:
        # Trên Pi thời hạn ga 0 là 180 ms sau ngưỡng tuổi tư thế.
        # Vòng đang khớp nhận ở +100 ms tự nó hết hạn ở +350 ms.
        for _ in range(4):
            _wait_tick(r)
        assert r.clock() - r.link._speed_sample_t == pytest.approx(.340)

    cut = len(packets(r))
    r.port.advance(20)
    r.session.advance(.02)
    assert r.session.state != SessionState.RUNNING
    actual = r.session.safety_events[0].code
    if code is not None:
        assert actual == code
    else:
        assert actual in ("STALE_POSE", "C1_COMMAND_GAP")
    for _ in range(round(r.link.params.stop_confirm_timeout_s / .02) + 10):
        r.port.advance(20)
        r.session.advance(.02)
    assert not any(p.enable for p in packets(r)[cut:])
    assert r.fw.state == State.DISARMED and r.fw.effort_permille == 0


@pytest.mark.parametrize("rig", [.50, -.50], indirect=True)
@pytest.mark.parametrize("case", ["coast", "opposite", "effort", "sequence", "obstacle"])
def test_cusp_coasting_requires_braking_clearance(cusp, monkeypatch, case):
    r, _ = cusp
    link = r.link
    stop, vehicle, seq, deadline = link._cusp_stop
    direction = link._leg_directions[stop.segment]
    v = .084*direction
    link._cusp_stop = stop, replace(vehicle, speed=v), seq, deadline
    link._raw_observation = replace(link._raw_observation, longitudinal_mps=-v if case=="opposite" else v)
    latest = link.io.latest
    if case == "effort":
        monkeypatch.setattr(link.io,"latest",lambda:replace(latest(),effort=.01))
    if case == "sequence":
        monkeypatch.setattr(link.io,"latest",lambda:replace(latest(),last_cmd_seq=seq-1))
    if case == "obstacle":
        frame = link.pose_source.last_scan
        import math
        mount = link.pose_source.config.mount
        ox,oy,yaw = mount.as_tuple()
        x = (link._body.x_max+.01) if direction>0 else (link._body.x_min-.01)
        angle = math.atan2(-oy,x-ox)-yaw
        link.pose_source.last_scan=replace(frame, angles_rad=tuple(frame.angles_rad)+(angle,),
            ranges_m=tuple(frame.ranges_m)+(math.hypot(x-ox,oy),))
    from autopark.application.vehicle_link import WaitingForPose
    from autopark.control import ControlStop
    cut = len(packets(r))
    with pytest.raises(WaitingForPose if case=="coast" else ControlStop) as result:
        link._wait_for_scan(r.clock())
    if case == "obstacle":
        assert result.value.code == "C1_OBSTACLE"
    assert len(packets(r))==cut and link._cusp_stop[-1]==deadline
