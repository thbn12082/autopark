"""Laptop lái xe qua Wi-Fi → Pi → ESP32 (người dùng chốt 30/11/2026).

Phần chạy được không cần xe: phiên đỗ trọn vẹn qua liên kết mô phỏng có trễ, rung trễ và nghẽn kiểu Wi-Fi (SSH/TCP: byte
không mất mà tới muộn, đúng thứ tự); mất Wi-Fi giữa chừng thì bo tự dừng; ngưỡng `LinkParams.for_pi`; địa chỉ `ssh://`;
nguồn LiDAR "C1 qua Pi" với đồng hồ Pi đổi sang đồng hồ laptop; firmware báo góc lái suy từ xung servo.
"""
from __future__ import annotations

import configparser
from dataclasses import replace
import math
from pathlib import Path
import re

import pytest

from autopark.application.session import Session, SessionState
from autopark.application.vehicle_link import (PI_POSE_EXTRA_AGE_S, DriveMode, LinkParams, SimTruthPose,
                                               VehicleLink)
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import VehicleState
from autopark.storage.scenario_store import load_scenario, load_vehicle_config
from autopark.transport.protocol import State, StopReason
from autopark.transport.vehicle_io import (SIM_FIRMWARE_DEFAULT, SerialVehicleIO, SimIOConfig, SimLinkConfig,
                                           SimSensorConfig, SimVehicleIO, parse_pi_url)
from tests.conftest import PROJECT_ROOT

FIRMWARE = PROJECT_ROOT / "firmware" / "esp32_vehicle"
WIFI = SimLinkConfig(host_to_device_latency_ms=15, device_to_host_latency_ms=15, jitter_ms=40,
                     stall_probability=0.01, stall_ms=120)
# Bo MN300 (bản build -DAP_MAX_STEER_MRAD=450): khớp góc lái 25,8° của configs/vehicle_default.json (07/12/2026)
FAST_FW = replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=200, max_steer_mrad=450)


def parking(link_config: SimLinkConfig, params: LinkParams, *, seed: int = 3):
    scenario = load_scenario(PROJECT_ROOT / "scenarios" / "thao_tac_cua_hep.json")
    session = Session(scenario, load_vehicle_config(PROJECT_ROOT / "configs" / "vehicle_default.json"))
    assert session.plan_sync().ok
    sim = SimIOConfig(link=link_config, firmware=FAST_FW, sensors=SimSensorConfig(speed_model="mt6701"), seed=seed)
    io = SimVehicleIO(session.cfg, sim, start=VehicleState(scenario.start, 0.0, 0.0, 0.0))
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=SimTruthPose(io), params=params)
    session.set_vehicle_link(link)
    session.start_run()
    return session, io, link


def run(session, step=0.1, calls=900, until=None):
    for _ in range(calls):
        session.advance(step)
        if until is not None and until():
            return
        if not session.simulating:
            return
    raise AssertionError(f"phiên không kết thúc: {session.state}")


def test_parking_completes_over_a_jittery_stalling_wifi_link():
    session, io, link = parking(WIFI, LinkParams.for_pi())
    run(session)
    assert session.state == SessionState.COMPLETED, (session.stop_reason, [e.code for e in session.safety_events])
    assert session.report.position_error < 0.04 and abs(session.report.heading_error) < math.radians(4)
    assert io.link_stalls > 0                                   # Wi-Fi có nghẽn thật trong lần chạy
    assert io.firmware.state == State.DISARMED


def test_usb_thresholds_would_stop_on_the_same_wifi():
    """Lý do có `for_pi`: ngưỡng USB (telemetry cũ quá 0,15 s) dừng xe vì Wi-Fi nghẽn, dù xe vẫn ổn."""
    session, _, _ = parking(replace(WIFI, stall_probability=0.05), LinkParams())
    run(session)
    assert session.state != SessionState.COMPLETED
    assert "STALE_TELEMETRY" in [e.code for e in session.safety_events]


def test_wifi_loss_mid_run_stops_the_car_on_the_board_alone():
    session, io, _ = parking(WIFI, LinkParams.for_pi())
    run(session, until=lambda: abs(io.truth.speed) > 0.1)
    io.set_link(False)                                          # Wi-Fi rớt: không byte nào qua lại nữa
    t_cut = io.now()
    while abs(io.truth.speed) > 1e-3 and io.now() - t_cut < 2.0:
        io.advance(0.01)
    stopped_after = io.now() - t_cut
    assert stopped_after < 0.25 + 0.5                           # lệnh hết hạn 0,25 s, rồi bo giảm tốc
    assert io.firmware.stop_reason in (StopReason.COMMAND_TIMEOUT, StopReason.LINK_TIMEOUT)
    run(session)
    codes = [e.code for e in session.safety_events]
    # laptop thấy telemetry ngừng; không xác nhận được đứng yên nên phiên vào FAULT, không bao giờ tự chạy lại
    assert session.state in (SessionState.FAULT, SessionState.STOPPED) and "TELEMETRY_STALE" in codes


def test_jitter_and_stalls_keep_byte_order():
    io = SimVehicleIO(load_vehicle_config(PROJECT_ROOT / "configs" / "vehicle_default.json"),
                      SimIOConfig(link=replace(WIFI, stall_probability=0.3), firmware=FAST_FW, seed=1))
    io.connect()
    io.wait_ready()
    for _ in range(200):
        io.send(0.0, 0.0)
        times = [t for t, _ in io._h2d]
        assert times == sorted(times)
        io.advance(0.01)
    assert io.link_stalls > 0 and io.stats.device_messages_missed == 0
    assert SimIOConfig.from_dict(io.config.to_dict()) == io.config


def test_pi_link_params_and_address():
    p = LinkParams.for_pi(0.25)
    assert p.max_state_age_s == 0.30 and p.command_validity_s == 0.25 and p.predict_pose
    assert p.max_pose_age_s == pytest.approx(0.25 + PI_POSE_EXTRA_AGE_S)
    assert not LinkParams.for_pi().predict_pose and LinkParams.for_pi().max_pose_age_s is None
    link = VehicleLink.pi_bridge(DriveMode.VEHICLE_IO, "10.12.194.1")
    assert link.io.port == "ssh://xe@10.12.194.1" and link.io.transport is None   # chưa mở SSH khi chọn
    assert link.realtime and link.hardware_actuators and link.io.telemetry_timeout_s == 0.5
    assert parse_pi_url("ssh://xe@pi.local") == ("xe", "pi.local") and parse_pi_url("ssh://10.0.0.2")[1] == "10.0.0.2"
    with pytest.raises(ValueError):
        parse_pi_url("ssh://")


def test_ssh_address_opens_the_pi_bridge(monkeypatch):
    opened = []

    class FakeBridge:
        port, in_waiting = "/dev/ttyACM0", 0

        def read(self, n):
            return b""

        def write(self, data):
            return len(data)

        def reset_input_buffer(self):
            pass

        def close(self):
            opened.append("closed")

    import autopark.transport.vehicle_io as vio
    monkeypatch.setattr(vio, "open_pi_bridge", lambda url, timeout: opened.append(url) or FakeBridge())
    io = SerialVehicleIO.deferred("ssh://xe@10.0.0.9")
    io.reopen()
    assert opened == ["ssh://xe@10.0.0.9"] and isinstance(io.transport, FakeBridge)
    io.close()


# ---- LiDAR trên xe qua luồng Quan sát xe -------------------------------------------------------------------------
def scan(n=4):
    return LidarScan(SourceStamp("pi_lidar", 0.0, frame_id="lidar"), tuple(0.1 * k for k in range(n)),
                     tuple(1.0 for _ in range(n)))


def test_clock_offset_uses_the_fastest_delivery_and_slides():
    from autopark.lidar.pi_source import ClockOffset
    off = ClockOffset(window_s=10.0)
    assert off.update(100.0, 500.050) == pytest.approx(500.050)        # mẫu đầu: chưa biết trễ, coi như 0
    assert off.update(100.1, 500.110) == pytest.approx(500.110)        # nhanh hơn mẫu đầu 40 ms: mốc mới
    assert off.update(100.2, 500.400) == pytest.approx(500.210)        # tới muộn 190 ms so với mốc: tuổi thấy được
    assert off.update(120.0, 520.300) == pytest.approx(520.300)        # mốc cũ quá 10 s đã trượt khỏi cửa sổ


def test_pi_source_stamps_include_wifi_delay_and_honours_mirror():
    from autopark.lidar.pi_source import PiLidarSource
    listeners = []
    t = [10.0]
    source = PiLidarSource(clock=lambda: t[0], register=listeners.append, unregister=listeners.remove,
                           read_timeout_s=0.01)
    assert listeners and source.now() == 10.0                          # chưa start: t0 = 0
    listeners[0](scan(), 1_000_000_000, 10.0)                          # chưa start(): bỏ
    with pytest.raises(TimeoutError, match="Quan sát xe"):
        source.read()
    source.start()
    listeners[0](scan(), 1_000_000_000, 10.020)                        # nhanh nhất: trễ coi là 0
    first = source.read()
    t[0] = 10.30
    listeners[0](scan(), 1_200_000_000, 10.30)                         # tới muộn 80 ms so với mẫu nhanh nhất
    late = source.read()
    assert first.stamp.source_id == "pi_c1" and source.now() - late.stamp.t == pytest.approx(0.08, abs=1e-6)
    source.mirror = True
    listeners[0](scan(), 1_300_000_000, 10.40)
    assert source.read().angles_rad[1] == pytest.approx(-0.1)
    source.close()
    assert not listeners


def test_remote_link_listener_errors_do_not_break_the_stream():
    from autopark.rig import remote_view_link as rvl
    got = []

    def bad(*_):
        raise RuntimeError("hỏng")

    rvl.add_scan_listener(bad)
    rvl.add_scan_listener(lambda s, t, r: got.append(t))
    try:
        rvl._publish_scan(scan(), 42, 1.0)
    finally:
        rvl.remove_scan_listener(bad)
        rvl._SCAN_LISTENERS.clear()
    assert got == [42]


# ---- firmware: góc lái suy từ xung servo --------------------------------------------------------------------------
def test_car_firmware_reports_steer_from_the_servo_command():
    code = re.sub(r"//[^\n]*", "", (FIRMWARE / "src" / "main.cpp").read_text(encoding="utf-8"))
    body = code[code.index("ap::Inputs read_inputs(uint32_t now)"):]
    body = body[:body.index("\n}\n")]
    assert re.search(r"#if AP_STEER_FROM_SERVO\s+in\.steer_valid = true;\s+in\.steer_mrad = g_core\.steer_ref_mrad\(\);",
                     body)
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    assert "-DAP_STEER_FROM_SERVO=1" in ini["env:esp32s3_16mb_pwm"]["build_flags"].split()
    assert not any("STEER_FROM_SERVO" in f for f in ini["env:esp32s3"]["build_flags"].split())


# ---- trang Đỗ xe: ô "Bo điều khiển" có xe thật qua Pi --------------------------------------------------------------
def test_parking_page_offers_the_pi_board_and_builds_a_wifi_link(monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.ui import lidar_app, main_window

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "saved_pi_host", lambda: "10.0.0.7")
    window, dock = lidar_app.build_window(None, port="COM9", recording=None)
    try:
        window._refresh_ports()
        key = main_window.pi_board_key("10.0.0.7")
        index = window.combo_port.findData(key)
        assert index >= 0 and "Xe thật qua Pi (10.0.0.7)" in window.combo_port.itemText(index)
        link = window._build_link(DriveMode.VEHICLE_IO, key, "sim_truth")
        assert link.io.port == "ssh://xe@10.0.0.7" and link.io.transport is None      # chọn bo không mở SSH
        assert link.params.command_validity_s == 0.25
        with pytest.raises(ValueError, match="bản đồ LiDAR"):
            window._build_link(DriveMode.VEHICLE_IO, key, "lidar_real")               # chưa nạp bản đồ
        with pytest.raises(ValueError, match="mô phỏng"):
            window._build_link(DriveMode.VEHICLE_IO, key, "lidar_sim")
        assert dock.source is None
    finally:
        dock.timer.stop()
        window._timer.stop()
        dock.shutdown()
        window.close()


def test_lidar_dock_pi_key_attaches_the_car_lidar_from_the_pi_stream():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.lidar.pi_source import PiLidarSource
    from autopark.rig import remote_view_link as rvl
    from autopark.ui import lidar_app

    QApplication.instance() or QApplication([])
    window, dock = lidar_app.build_window(None, port="COM9", recording=None)
    try:
        dock.edit_port.setText("pi")
        dock.connect_source()
        assert isinstance(dock.source, PiLidarSource) and dock.feed_kind() == "live"   # LiDAR thật trên xe
        assert dock.source._listener in rvl._SCAN_LISTENERS
        dock.disconnect_source()
    finally:
        dock.timer.stop()
        window._timer.stop()
        dock.shutdown()
        window.close()
    assert not rvl._SCAN_LISTENERS                                              # ngắt thì thôi nghe luồng Pi
