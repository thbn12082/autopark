"""Giám sát cảm biến không chạm lệnh chuyển động, phân biệt dữ liệu và gá/hiệu chuẩn."""
from __future__ import annotations

import json
import os
import time

import pytest

from autopark.application.sensor_monitor import (DiagnosticParser, MonitorPort, SENSOR_KEYS, SensorMonitor,
                                                  SensorTelemetryIO, from_telemetry, load_readiness,
                                                  configured_speed_source, readiness_blockers, sensor_keys,
                                                  speed_source_mismatch, tof_reading)
from autopark.transport import protocol as P
from autopark.transport.vehicle_io import SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL, SPEED_SOURCE_UNKNOWN


def row(seq=1, events=6, yaw="-170.1", rear=300, left=125, right=990, mt="148.1deg"):
    return (f"DOC #{seq} truoc=-- sau={rear}mm(range valid) trai={left}mm(range valid) "
            f"phai={right}mm(range valid) mt6701={mt} yaw={yaw}deg imu_su_kien={events}\r\n").encode()


def test_fragmented_diagnostic_and_invalid_range():
    p = DiagnosticParser()
    line = row(left=18)
    assert p.feed(b"ESP-ROM: boot\r\n" + line[:25], 1.0) == []
    a, = p.feed(line[25:], 1.2)
    assert a.seq == 1 and len(a.readings) == 6
    assert not a.readings[0].valid and a.readings[0].value is None
    assert a.readings[1].valid and a.readings[1].value == 300
    assert not a.readings[2].valid and a.readings[2].value == 18
    assert a.readings[4].valid and a.readings[4].unit == "°"
    assert a.readings[5].valid
    assert not tof_reading(120, "signal fail").valid
    assert not tof_reading(1300).valid


def test_diags_count_missing_reset_and_stale_imu():
    p = DiagnosticParser()
    a, = p.feed(row(seq=1, events=0, yaw="nan"), 1)
    assert not a.readings[5].valid
    b, = p.feed(row(seq=3, events=12), 2)
    assert b.readings[5].valid and p.missed == 1
    c, = p.feed(row(seq=4, events=12), 3)
    assert not c.readings[5].valid
    assert p.feed(row(seq=4, events=12), 3.1) == []
    p.feed(b"DOC #5 damaged\n", 4)
    assert p.malformed == 1
    d, = p.feed(row(seq=1, events=3), 5)
    assert d.readings[5].valid and p.resets == 1


class FakePort:
    def __init__(self):
        self.writes = []

    def write(self, data):
        self.writes.append(data)
        return len(data)


def test_port_only_allows_hello_ping():
    port = FakePort()
    monitor = MonitorPort(port, binary=True)
    hello = P.encode_frame(P.Hello(1, 0))
    ping = P.encode_frame(P.Request(1, 1, P.Action.PING))
    monitor.write(hello)
    monitor.write(ping)
    for action in (P.Action.ARM, P.Action.DISARM, P.Action.CLEAR_FAULT):
        with pytest.raises(OSError):
            monitor.write(P.encode_frame(P.Request(1, 1, action)))
    with pytest.raises(OSError):
        monitor.write(P.encode_frame(P.Command(1, 2, 100, 1, 0, 0)))
    with pytest.raises(OSError):
        monitor.write(hello + ping)
    with pytest.raises(OSError):
        MonitorPort(port, binary=False).write(hello)
    assert port.writes == [hello, ping]


def test_snapshot_tracks_age_and_never_turns_missing_tof_into_zero():
    now = [1.0]
    m = SensorMonitor("", "diag", clock=lambda: now[0])
    p = DiagnosticParser()
    m._record(p.feed(row(), now[0]))
    now[0] = 3.0
    s = m.snapshot()
    assert s.age == 2.0 and s.sensors[1].age == 2.0
    assert s.sensors[0].age is None and s.sensors[0].reading.value is None
    now[0] = 130.0
    assert m.snapshot().sensors[1].count == 0


def test_current_hardware_readiness_not_implied_by_samples(tmp_path):
    assert tuple(load_readiness()) == sensor_keys(configured_speed_source())
    p = tmp_path / "readiness.json"
    assert len(readiness_blockers(p)) == 6  # thiếu hồ sơ không được chạy
    p.write_text(json.dumps({"schema_version": 1, "sensors": {k: {"ready": True, "reason": "measured"} for k in SENSOR_KEYS}}))
    assert readiness_blockers(p) == []
    p.write_text(json.dumps({"schema_version": 1, "sensors": {"mt6701": {"ready": "true", "reason": "x"}}}))
    assert len(readiness_blockers(p)) == 6


def test_optical_readiness_is_separate_and_unknown_sources_fail_closed(tmp_path):
    p = tmp_path / "readiness.json"
    rows = {k: {"ready": True, "reason": "legacy measured"} for k in SENSOR_KEYS}
    profile = {"schema_version": 1, "speed_source": SPEED_SOURCE_OPTICAL, "sensors": rows}
    p.write_text(json.dumps(profile))
    assert configured_speed_source(p) == SPEED_SOURCE_OPTICAL
    assert not load_readiness(p)[SPEED_SOURCE_OPTICAL].ready
    assert len(readiness_blockers(p)) == 1 and "TCRT5000" in readiness_blockers(p)[0]
    rows[SPEED_SOURCE_OPTICAL] = {"ready": True, "reason": "future real measurement"}
    p.write_text(json.dumps(profile))
    assert readiness_blockers(p) == []
    assert load_readiness(p, speed_source=SPEED_SOURCE_MT6701)[SPEED_SOURCE_MT6701].ready
    profile["speed_source"] = "bad"
    rows[SPEED_SOURCE_UNKNOWN] = {"ready": True, "reason": "not a known source"}
    p.write_text(json.dumps(profile))
    assert configured_speed_source(p) == SPEED_SOURCE_UNKNOWN
    assert not load_readiness(p)[SPEED_SOURCE_UNKNOWN].ready
    assert speed_source_mismatch(None, SPEED_SOURCE_UNKNOWN)


def test_optical_hello_identifies_source_and_monitor_never_claims_mt6701():
    from dataclasses import replace
    from autopark.transport.firmware_model import FirmwareConfig, FirmwareInputs, FirmwareModel
    from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
    from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError
    clock = ManualClock()
    fw = FirmwareModel(replace(FirmwareConfig(), fw_minor=2), now_ms=0)
    source = FirmwareSerialLoopback(fw, clock, inputs=lambda _: FirmwareInputs(speed_valid=True))
    io = SerialVehicleIO(source, clock=clock)
    try:
        hello = io.connect()
        assert hello.speed_source == SPEED_SOURCE_OPTICAL and hello.sensor_only and hello.tof_health_supported
        assert speed_source_mismatch(hello, SPEED_SOURCE_MT6701)
        assert speed_source_mismatch(hello, SPEED_SOURCE_OPTICAL) is None
        assert replace(hello, firmware_version="1.1").speed_source == SPEED_SOURCE_MT6701
        assert replace(hello, firmware_version="1.3").speed_source == SPEED_SOURCE_UNKNOWN
        # Even if future profile is ready, 1.2 is strictly sensor-only: no ARM or enabled COMMAND on wire.
        previous = list(source.written)
        with pytest.raises(VehicleIOError, match="chỉ đo"):
            io.arm()
        with pytest.raises(VehicleIOError, match="chỉ đo"):
            io.send(.03, 0.0)
        assert source.written == previous
        io.ping()
        source.advance(100)
        io.poll(block=False)
        sample = from_telemetry(io.latest(), clock(), speed_source=hello.speed_source)
        assert sample.speed_source == SPEED_SOURCE_OPTICAL
        assert "TCRT5000" in sample.readings[4].detail and "không chứng minh" in sample.readings[4].detail
        from autopark.application.system_soak import _readings
        assert SPEED_SOURCE_OPTICAL in _readings([sample]) and SPEED_SOURCE_MT6701 not in _readings([sample])
    finally:
        io.close()


def test_health_is_independent_of_range_and_unknown_on_older_firmware():
    from types import SimpleNamespace
    t = SimpleNamespace(tof_m=(None, None, .2, .3), tof_healthy=(False, True, True, True),
                        speed_mps=None, imu=None, sequence=1, state=P.State.DISARMED, fault=P.Fault.NONE)
    s = from_telemetry(t, 1.0)
    assert s.readings[0].health is False and not s.readings[0].valid
    assert s.readings[1].health is True and not s.readings[1].valid
    assert s.readings[2].health is True and s.readings[2].valid
    t.tof_healthy = None
    old = from_telemetry(t, 2.0)
    assert all(r.health is None for r in old.readings[:4])


def test_main_protocol_readonly_handles_real_wire_format():
    from autopark.transport.firmware_model import FirmwareInputs, FirmwareModel
    from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock

    clock = ManualClock()
    fw = FirmwareModel(now_ms=0)
    source = FirmwareSerialLoopback(fw, clock, inputs=lambda _: FirmwareInputs(
        speed_valid=True, imu_valid=True, tof_valid_mask=0b1110, tof_mm=(0, 280, 120, 990)))
    io = SensorTelemetryIO(MonitorPort(source, binary=True), clock=clock, telemetry_timeout_s=0.5)
    io.connect()
    for _ in range(12):
        io.ping()
        source.advance(100)
        io.poll(block=False)
    t = io.latest()
    s = from_telemetry(t, clock())
    assert t.state == P.State.DISARMED and not s.readings[0].valid
    assert s.readings[1].value == pytest.approx(280) and s.readings[4].unit == "mm/s"
    # Mất telemetry: snapshot báo cũ, không cố phát DISARM hoặc bất kỳ lệnh chấp hành nào.
    sent = len(source.written)
    clock.advance_ms(2000)
    io.check()
    assert len(source.written) == sent
    parser = P.FrameParser()
    messages = [msg for data in source.written for msg in parser.feed(data)]
    assert all(isinstance(msg, P.Hello) or isinstance(msg, P.Request) and msg.action == P.Action.PING for msg in messages)
    io.close()


def test_actual_pi_autostart_refuses_unverified_sensors_before_open(monkeypatch):
    from autopark.application.vehicle_link import DriveMode, NoPoseSource, VehicleLink, VehicleLinkError
    from autopark.application import sensor_monitor
    monkeypatch.setattr(sensor_monitor, "readiness_blockers", lambda: ["MT6701: chưa có nam châm"])
    source = NoPoseSource()
    source.available = True  # Test chỉ chốt cảm biến; coi chốt LiDAR đã qua.
    link = VehicleLink.pi_bridge(DriveMode.VEHICLE_IO, "192.168.137.151", pose_source=source)
    with pytest.raises(VehicleLinkError, match="Cảm biến chưa sẵn sàng"):
        link.begin_run(None, None, 0.02)
    assert link.io.transport is None and link.io.stats.frames_sent == 0
    assert link.start_refusals[-1]["code"] == "START_SENSORS_UNVERIFIED"
    link.close()


def test_simulation_monitor_stays_disarmed():
    m = SensorMonitor("", "sim").start()
    try:
        end = time.monotonic() + 5
        while (m.snapshot().total < 5 or "DISARMED" not in m.snapshot().board) and time.monotonic() < end:
            time.sleep(0.02)
        s = m.snapshot()
        assert not s.error and s.total >= 5, s
        assert "DISARMED" in s.board
        assert s.sensors[4].valid > 0
    finally:
        m.stop()
        m.join()
    assert not m.running


def test_page_monitor_locks_driving_connection():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from autopark.ui.car_connection import CarConnection
    from autopark.ui.sensor_monitor import SensorMonitorPage
    app = QApplication.instance() or QApplication([])
    c = CarConnection(auto_tick=False)
    page = SensorMonitorPage(c)
    try:
        assert page.monitor is None
        page.mode.setCurrentIndex(page.mode.findData("sim"))
        page.toggle()
        assert c.sensor_monitor_active
        assert not c.connect_to("sim", "sim")
        end = time.monotonic() + 5
        while page.monitor.snapshot().total < 5 and time.monotonic() < end:
            QTest.qWait(30)
        page.refresh()
        assert page.status.text() == "Đang nhận dữ liệu"
        assert page.rows["tof_front"][3].text().startswith("Mô phỏng")
        page.toggle()
        page.monitor.join()
        page.refresh()
        assert not c.sensor_monitor_active and page.rows["mt6701"][0].text() == "—"
    finally:
        page.close()
        c.shutdown()
