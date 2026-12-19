"""Đưa hai thời điểm trễ C1 ngày 17/12 vào vòng điều khiển và bo giả."""
from dataclasses import replace

import numpy as np
import pytest

from autopark.application.session import SessionState
from autopark.transport.protocol import Command, FrameParser, State
from autopark.transport.vehicle_io import VehicleIOError
from tests.test_fsd_c1_drive import Rig


@pytest.fixture
def rig(request):
    r = Rig(getattr(request, "param", .50))
    try:
        r.link.parking_demo = True
        r.link.on_trial_end = lambda *_: None
        r.link.params = replace(r.link.params, max_pose_age_s=.25)
        r.session.start_run()
        for i in range(31):
            r.port.advance(20)
            if i % 5 == 0:
                r.scan()
            r.session.advance(.02)
        assert r.session.state == SessionState.RUNNING
        yield r
    finally:
        r.close()


def packets(r):
    return [p for p in FrameParser().feed(b"".join(r.port.written)) if isinstance(p, Command)]


def delay_scan(r, monkeypatch, *, late_send=False, issue=None):
    # t=0 là dấu vòng trước. Vòng sau thu ở +100 ms. Làm tròn theo ms của bo giả.
    link = r.link
    stamp = r.clock()
    assert stamp == pytest.approx(r.source.latest().t)

    def until(ms):
        r.port.advance(ms - round((r.clock() - stamp) * 1000))

    for ms in range(20, 101, 20):
        until(ms)
        r.session.advance(.02)
    if issue == "obstacle":
        r.scanner.extra_segments = np.array([[.21, -.05, .21, .05]])
    angles, ranges = r.scanner.scan(r.truth)
    scan = replace(r.source.last_scan, angles_rad=tuple(angles), ranges_m=tuple(ranges),
                   stamp=replace(r.source.last_scan.stamp, t=r.clock()))
    if not late_send:
        for ms in range(120, 241, 20):
            until(ms)
            r.session.advance(.02)
    until(105 if late_send else 252)
    r.source.on_scan(scan, t_perf=stamp + .1)
    if late_send:
        until(120)
        r.session.advance(.02)
        until(125)
    if issue == "queued":
        until(254)
        r.session.advance(.02)
        return

    snapshot = r.source._snapshot
    send = link._send_target

    def delayed(*args):
        until(251)
        return send(*args)

    def publish(step):
        if late_send:
            for ms in range(140, 221, 20):
                until(ms)
                r.session.advance(.02)
            until(240)
            monkeypatch.setattr(link, "_send_target", delayed)
        else:
            until(254)
        if issue == "lost":
            r.source.set_feed_kind(None)
        if issue == "expired":
            link._command_expires_at = r.io.now()
        if issue == "io":
            def failed(*args, **kwargs):
                raise VehicleIOError("Mất đường gửi")
            monkeypatch.setattr("autopark.application.fsd_vehicle_link.send_manual_fraction", failed)
        if issue == "imu":
            latest = r.io.latest
            monkeypatch.setattr(r.io, "latest", lambda: replace(latest(), imu=None))
        expiry = link._command_expires_at
        r.session.advance(.02)
        monkeypatch.setattr(link, "_send_target", send)
        if issue in ("lost", "expired", "io", "obstacle", "imu"):
            snapshot(step)
            return
        assert r.session.state == SessionState.RUNNING, r.session.stop_reason
        assert link.command_rows[-1]["kind"] == "C1_WAIT"
        assert r.session.targets.speed == 0 and r.session.last_output is None
        cmd = packets(r)[-1]
        assert cmd.enable and cmd.speed_mm_s == 0
        assert cmd.sequence == link.command_rows[-1]["seq"]
        trace = link._control_trace[-1]
        assert trace["seq"] == cmd.sequence and trace["kind"] == "C1_WAIT" and trace["fraction"] == 0.
        assert 0 < cmd.validity_ms <= 80
        assert link._command_expires_at <= min(expiry, stamp + .33) + 1e-9
        assert link._command_expires_at == pytest.approx(r.clock() + cmd.validity_ms / 1000.)
        if issue == "stop":
            r.session.request_stop()
        if not late_send:
            for ms in (274, 294):
                until(ms)
                r.session.advance(.02)
                if issue != "stop":
                    assert packets(r)[-1].sequence == cmd.sequence
            if issue == "timeout":
                until(335)
                r.session.advance(.02)
            else:
                until(295)
        else:
            until(253)
        snapshot(step)

    monkeypatch.setattr(r.source, "_snapshot", publish)
    assert r.source.pump() == 1
    monkeypatch.setattr(r.source, "_snapshot", snapshot)


@pytest.mark.parametrize("late_send", [False, True], ids=["1763-observe", "786-send"])
def test_new_scan_replaces_expired_decision(rig, monkeypatch, late_send):
    r = rig
    stamp = r.source.latest().t
    delay_scan(r, monkeypatch, late_send=late_send)
    assert r.link._speed_sample_t == stamp
    assert r.source.latest().t > stamp
    r.port.advance(20)
    r.session.advance(.02)
    assert r.session.state == SessionState.RUNNING, r.session.stop_reason
    assert r.link._speed_sample_t == r.source.latest().t
    assert r.link._waiting_stamp is None
    assert r.link.command_rows[-1]["kind"] == "TRACK"
    assert sum(row["kind"] == "C1_WAIT" for row in r.link.command_rows) == 1
    assert packets(r)[-1].speed_mm_s > 0


@pytest.mark.parametrize("late_send", [False, True])
@pytest.mark.parametrize("rig", [.50, -.50], indirect=True)
def test_full_straight_trial_after_late_scan(rig, monkeypatch, late_send):
    # Khép kín đến hết quãng đường mô phỏng, kể cả các khung dừng của bo.
    r = rig
    delay_scan(r, monkeypatch, late_send=late_send)
    for i in range(550):
        r.port.advance(20)
        if i % 5 == 0:
            r.scan()
        r.session.advance(.02)
        if not r.session.simulating:
            break
    r.port.advance(200)
    assert r.session.state == SessionState.COMPLETED, r.session.stop_reason
    assert r.truth.distance_to(r.session.scenario.goal.pose) < .05
    assert r.fw.state == State.DISARMED and r.fw.effort_permille == 0
    assert sum(s.get("kind") == "C1_WAIT" for s in r.link._control_trace) == 1
    for row in r.link._control_trace:
        if row["fraction"]:
            assert 0 <= row["sample_age_ms"] <= 250
            assert row["fraction"]*10 == round(row["fraction"]*10)
            assert abs(row["fraction"]) <= .90
            if abs(row["fraction"]) > .80:
                assert row["throttle_mode"] == "launch" and not row["confirmed_rolling"]
        if abs(row["fraction"]) > .52:
            assert row["validity_ms"] <= 100
        if row.get("curve_mode") in ("brake", "coast", "wait_fresh"):
            assert row["fraction"] == 0.


@pytest.mark.parametrize("fault", ["estop","link"])
def test_wait_rejects_unsafe_feedback(rig, monkeypatch, fault):
    from autopark.control import ControlStop
    from autopark.transport.protocol import TelemetryFlag
    tel = rig.io.latest()
    flags = (tel.flags | TelemetryFlag.ESTOP_INPUT if fault == "estop"
             else tel.flags & ~TelemetryFlag.LINK_OK)
    monkeypatch.setattr(rig.io,"latest",lambda:replace(tel,flags=flags))
    with pytest.raises(ControlStop) as err:
        rig.link._waiting_feedback()
    assert err.value.code == "STALE_TELEMETRY"


@pytest.mark.parametrize("issue,code", [
    ("queued", "STALE_POSE"), ("lost", "STALE_POSE"), ("expired", "C1_COMMAND_GAP"),
    ("timeout", "C1_COMMAND_GAP"), ("obstacle", "C1_OBSTACLE"), ("io", "SEND_FAILED"),
    ("imu", "STALE_TELEMETRY"), ("stop", None),
])
def test_wait_cannot_rearm_or_extend_command(rig, monkeypatch, issue, code):
    delay_scan(rig, monkeypatch, issue=issue)
    if code:
        assert rig.session.safety_events[0].code == code
    assert rig.session.state != SessionState.RUNNING
    cut = len(packets(rig))
    for i in range(round(rig.link.params.stop_confirm_timeout_s / .02) + 10):
        rig.port.advance(20)
        if i % 5 == 0:
            rig.scan()
        rig.session.advance(.02)
    assert not any(p.enable for p in packets(rig)[cut:])
    assert rig.fw.effort_permille == 0 and rig.fw.state == State.DISARMED


@pytest.mark.parametrize("fault", ["imu", "worker", "feed", "telemetry"])
def test_fault_when_successor_is_ready_still_stops(rig, monkeypatch, fault):
    delay_scan(rig, monkeypatch)
    latest = rig.io.latest
    if fault == "imu":
        monkeypatch.setattr(rig.io, "latest", lambda: replace(latest(), imu=None))
    elif fault == "telemetry":
        monkeypatch.setattr(rig.io, "latest", lambda: replace(latest(), stamp=replace(latest().stamp, t=0.)))
    elif fault == "worker":
        rig.source._fail(RuntimeError("Mất luồng khớp bản đồ"))
    else:
        rig.source.set_feed_kind(None)
    cut = len(packets(rig))
    rig.port.advance(20)
    rig.session.advance(.02)
    assert rig.session.state != SessionState.RUNNING
    assert not any(p.enable for p in packets(rig)[cut:])


def test_receive_times_follow_the_scan_not_the_last_callback(rig):
    from autopark.application.fsd_live import ScanInbox
    from autopark.domain.sensors import SourceStamp

    src = rig.source
    src.set_feed_kind("live")
    inbox = ScanInbox(src)
    start = rig.clock()
    rig.port.advance(100)
    inbox(replace(src.last_scan, stamp=SourceStamp("pi_lidar", start + .1, frame_id="lidar")),
          900_000_000, 1_000_000_000)
    rig.port.advance(130)
    inbox(replace(src.last_scan, stamp=SourceStamp("pi_lidar", start + .22, frame_id="lidar")),
          1_070_000_000, 1_100_000_000)
    rig.port.advance(5)
    src.pump()
    row = src.log_rows()[-1]
    assert row["pi_wait_ms"] == pytest.approx(30.)
    assert row["transport_extra_ms"] == pytest.approx(20.)
    assert row["receive_to_queue_ms"] == pytest.approx(10.)
    assert row["pre_queue_ms"] == pytest.approx(60.)
    assert row["queue_ms"] == pytest.approx(5.)
    assert row["t_perf_scan"] == pytest.approx(start + .17)
