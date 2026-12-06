"""Giám sát cảm biến không chạm lệnh chuyển động, phân biệt dữ liệu và gá/hiệu chuẩn."""
from __future__ import annotations

import json
import os
import time

import pytest

from autopark.application.sensor_monitor import (DiagnosticParser, MonitorPort, SENSOR_KEYS, SensorMonitor,
                                                  SENSOR_NAMES, sensor_pin_description,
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


def test_readiness_metadata_describes_mount_without_opening_gate(tmp_path):
    current = load_readiness()
    assert all(not item.ready for item in current.values()) and len(readiness_blockers()) == 6
    for k in ("tof_front", "tof_rear", "tof_left", "tof_right", "bno085"):
        assert current[k].mounted is True and "05/12" in current[k].mount_note
        assert "201/201" in current[k].last_observation
    assert current[SPEED_SOURCE_OPTICAL].mounted is False
    assert "11 cạnh B/0 cạnh A" in current[SPEED_SOURCE_OPTICAL].last_observation
    assert "chưa nạp" in current[SPEED_SOURCE_OPTICAL].reason
    legacy = load_readiness(speed_source=SPEED_SOURCE_MT6701)
    assert legacy[SPEED_SOURCE_MT6701].mounted is False and not legacy[SPEED_SOURCE_MT6701].ready
    assert "không phải vận tốc" in legacy[SPEED_SOURCE_MT6701].last_observation
    assert "263–269 mm" in current["tof_rear"].last_observation
    assert "200 mm" in current["tof_rear"].last_observation and "chưa xác minh" in current["tof_rear"].last_observation
    assert SENSOR_NAMES["tof_rear"] == "VL53L1X giữa đuôi"
    assert "GPIO21" in sensor_pin_description("tof_front")
    assert "GPIO2 ·" in sensor_pin_description("tof_rear")
    assert "GPIO18" in sensor_pin_description("tof_left")
    assert "3V3" in sensor_pin_description("tof_right")
    assert "GPIO41" in sensor_pin_description(SPEED_SOURCE_OPTICAL) and "GPIO42" in sensor_pin_description(SPEED_SOURCE_OPTICAL)
    assert "GPIO8" in sensor_pin_description(SPEED_SOURCE_MT6701) and "GPIO9" in sensor_pin_description(SPEED_SOURCE_MT6701)
    assert "SPI" in sensor_pin_description("bno085")
    assert sensor_pin_description(SPEED_SOURCE_UNKNOWN) == "—"

    p = tmp_path / "readiness.json"
    rows = {k: {"ready": False, "reason": "not calibrated"} for k in SENSOR_KEYS}
    rows["tof_front"].update(mounted="true", mount_note=["bad"], last_observation=123)
    rows["tof_rear"].update(mounted=True, mount_note="  báo đã gá  ", last_observation="  201/201  ")
    rows["tof_left"].update(ready="true", mounted=True, mount_note="mounted", last_observation="number")
    p.write_text(json.dumps({"schema_version": 1, "sensors": rows}))
    r = load_readiness(p)
    assert len(readiness_blockers(p)) == 6
    assert r["tof_front"].mounted is None and r["tof_front"].mount_note == r["tof_front"].last_observation == ""
    assert r["tof_rear"].mounted is True and r["tof_rear"].mount_note == "báo đã gá"
    assert r["tof_rear"].last_observation == "201/201" and not r["tof_rear"].ready
    assert r["tof_left"].mounted is None and not r["tof_left"].ready
    assert r["tof_right"].mounted is None  # profiles written before presentation metadata still load.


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


@pytest.mark.parametrize(("minor", "source_name"), [(0, SPEED_SOURCE_MT6701), (2, SPEED_SOURCE_OPTICAL)])
def test_monitor_snapshot_firmware_version_comes_only_from_hello(monkeypatch, minor, source_name):
    from dataclasses import replace
    from autopark.transport.firmware_model import FirmwareConfig, FirmwareModel
    from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock

    class OfflinePort(FirmwareSerialLoopback):
        def wait_ready(self):
            return "/dev/fake-esp32"

    clock = ManualClock()
    fw = FirmwareModel(replace(FirmwareConfig(), fw_minor=minor), now_ms=0)
    port = OfflinePort(fw, clock)
    m = SensorMonitor("not-a-real-host", "main", port_factory=lambda host: port, clock=clock)
    assert m.snapshot().firmware_version == "" and m.snapshot().speed_source == SPEED_SOURCE_UNKNOWN
    iterations = 0

    def wait_as_clock(timeout):
        nonlocal iterations
        iterations += 1
        port.advance(round(timeout * 1000) if timeout > 1 else 100)
        if m.total >= 2 or iterations >= 15:
            m._stopping.set()
        return m._stopping.is_set()

    monkeypatch.setattr(m._stopping, "wait", wait_as_clock)
    m._run()  # Synchronous offline wire loopback, never open a real transport.
    s = m.snapshot()
    assert s.error == "" and s.total >= 2
    assert s.firmware_version == f"1.{minor}" and s.speed_source == source_name
    for mode in ("diag", "sim"):
        assert SensorMonitor("", mode).snapshot().firmware_version == ""
    messages = [msg for data in port.written for msg in P.FrameParser().feed(data)]
    assert any(isinstance(msg, P.Hello) for msg in messages)
    assert all(isinstance(msg, P.Hello) or isinstance(msg, P.Request) and msg.action == P.Action.PING for msg in messages)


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
        assert s.firmware_version == ""  # no physical HELLO in simulation
        assert s.sensors[4].valid > 0
    finally:
        m.stop()
        m.join()
    assert not m.running


def test_page_private_monitor_holds_overlay_reservation():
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
        assert not c.reserve_tof_overlay(object())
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


@pytest.mark.parametrize(("mode", "fw", "expected"), [
    ("pi", "1.0", SPEED_SOURCE_MT6701), ("pi", "1.2", SPEED_SOURCE_OPTICAL),
    ("pi", "9.1", SPEED_SOURCE_UNKNOWN), ("sim", "1.0", "simulated"),
])
def test_shared_sensor_adapter_keeps_receive_age_source_and_discards_old_session(mode, fw, expected):
    from types import SimpleNamespace
    from autopark.application.sensor_monitor import SharedSensorMonitor
    from autopark.transport.vehicle_io import speed_source_for_firmware

    now = [10.0]
    # Deliberately no I/O methods; the adapter must use only already-decoded telemetry,
    # timing and counters supplied by the connection owner.
    io = SimpleNamespace(connected=True, now=lambda: now[0], port="fake-session",
                         hello=SimpleNamespace(firmware_version=fw, speed_source=speed_source_for_firmware(fw)),
                         stats=SimpleNamespace(device_messages_missed=4, telemetry_unpolled_dropped=1,
                                               bad_values=2, link_errors=1),
                         parser=SimpleNamespace(stats=SimpleNamespace(errors=3)))
    monitor = SharedSensorMonitor(io, "192.0.2.10", mode)

    def frame(seq, t, valid=True):
        return SimpleNamespace(stamp=SimpleNamespace(t=t, valid=valid), sequence=seq,
                               state=P.State.DISARMED, fault=P.Fault.NONE, speed_mps=.123, imu=None,
                               tof_m=(None, .23, .24, .25), tof_healthy=None)

    a, b = frame(1, 9.7), frame(2, 9.8)
    monitor.ingest([a, b])
    monitor.ingest([a, b, frame(3, 10.2), frame(4, 9.9, False)])
    s = monitor.snapshot()
    assert s.total == 2 and s.rate == pytest.approx(10.0)
    assert s.age == pytest.approx(.2) and s.max_gap == pytest.approx(.1)
    assert s.missed == 5 and s.malformed == 6
    assert s.firmware_version == ("" if mode == "sim" else fw) and s.speed_source == expected
    assert s.sensors[0].reading.value is None and s.sensors[1].reading.value == 230.0
    assert monitor.latest_sample().at == 9.8 and monitor.samples_since(9.75)[0].seq == 2
    now[0] += .6
    assert monitor.snapshot().age == pytest.approx(.8)  # switching tab/refresh cannot reset the stamp
    io.connected = False
    assert not monitor.running and monitor.latest_sample() is None and monitor.snapshot().age is None
    monitor.finish("lost")
    io.connected = True
    monitor.ingest([frame(5, now[0])])  # old adapter can never republish live data
    assert not monitor.running and monitor.snapshot().age is None and monitor.snapshot().total == 2
