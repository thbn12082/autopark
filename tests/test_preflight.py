"""Kiểm tra trước khi chạy xe thật (autopark/application/preflight.py, 30/11/2026), trên bo mô phỏng."""
from __future__ import annotations

from dataclasses import replace
import json

import pytest

from autopark.application import preflight as pf
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.vehicle_io import SimSensorConfig, SimVehicleIO
from tests.conftest import PROJECT_ROOT

VEHICLE = load_vehicle_config(PROJECT_ROOT / "configs" / "vehicle_measured.json")


def run_board(config=None, tof=None, seconds=1.0):
    io = SimVehicleIO(VEHICLE, config or pf.car_like_sim_config())
    if tof is not None:
        io.tof_model = lambda truth: tof
    hello, frames = pf.collect(io, seconds)
    limits = io.check_limits(VEHICLE, emit_event=False)
    io.close()
    return {c.name: c for c in pf.board_checks(hello, frames, limits)}


def test_car_like_board_passes_board_checks_and_flags_measure_only_speed():
    checks = run_board(tof=(0.30, 0.45, None, 0.12))
    assert checks["Liên lạc"].status == checks["Giới hạn"].status == checks["Góc lái"].status == pf.OK
    assert checks["Tốc độ (MT6701)"].status == pf.WARN and "chỉ đo" in checks["Tốc độ (MT6701)"].detail
    assert checks["VL53L1X trước"].status == pf.OK and checks["VL53L1X trước"].detail == "30 cm"
    assert checks["VL53L1X góc sau trái"].status == pf.WARN                   # ngoài tầm hay chưa nối: cảnh báo, không chặn
    assert checks["IMU (BNO085)"].status == pf.OK


def test_missing_speed_and_risky_limits_are_blocking():
    cfg = pf.car_like_sim_config()
    cfg = replace(cfg, sensors=SimSensorConfig(speed_available=False),
                  firmware=replace(cfg.firmware, max_steer_mrad=524))   # bo cho lái quá góc planner giả định
    checks = run_board(cfg)
    assert checks["Tốc độ (MT6701)"].status == pf.MISSING and "thu_mt6701" in checks["Tốc độ (MT6701)"].detail
    assert checks["Giới hạn"].status == pf.MISSING


def test_tof_valid_bit_alone_does_not_mean_usable_measurement():
    checks = run_board(tof=(0.017, 1.5, None, 0.18))
    assert checks["VL53L1X góc sau phải"].status == pf.OK
    for sensor in ("trước", "sau", "góc sau trái"):
        check = checks[f"VL53L1X {sensor}"]
        assert check.status == pf.WARN and "hợp lệ 0%" in check.detail and "không coi là trống" in check.detail
    assert "có số thô 100%" in checks["VL53L1X trước"].detail


def test_preflight_refuses_signed_speed_noise_that_averages_to_zero():
    io = SimVehicleIO(VEHICLE, pf.car_like_sim_config())
    hello, frames = pf.collect(io, 1.0)
    io.close()
    noisy = [replace(f, speed_mps=(0.12 if i % 2 == 0 else -0.12)) for i, f in enumerate(frames)]
    checks = {c.name: c for c in pf.board_checks(hello, noisy)}
    assert checks["Tốc độ (MT6701)"].status == pf.MISSING
    assert "chưa xác nhận đứng yên" in checks["Tốc độ (MT6701)"].detail


def test_preflight_health_is_independent_and_old_fw_is_not_real_ready():
    cfg = pf.car_like_sim_config()
    old = SimVehicleIO(VEHICLE, cfg)
    hello, frames = pf.collect(old, 1.0)
    old.close()
    checks = {c.name: c for c in pf.board_checks(hello, frames, require_tof_health=True)}
    assert checks["Health ToF"].status == pf.MISSING
    assert all(f.tof_healthy is None for f in frames)
    new = SimVehicleIO(VEHICLE, replace(cfg, firmware=replace(cfg.firmware, fw_minor=1)))
    new.tof_model = lambda _: (None, None, 0.18, 0.22)
    new.tof_health_model = lambda _: (True, False, True, True)
    hello, frames = pf.collect(new, 1.0)
    new.close()
    checks = {c.name: c for c in pf.board_checks(hello, frames, require_tof_health=True)}
    assert checks["VL53L1X trước"].status == checks["VL53L1X sau"].status == pf.WARN
    assert checks["Health ToF trước"].status == pf.OK and checks["Health ToF sau"].status == pf.MISSING


def test_optical_speed_source_is_explicit_and_1_2_sensor_only_is_blocking():
    from autopark.transport.vehicle_io import SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL
    cfg = pf.car_like_sim_config()
    io = SimVehicleIO(VEHICLE, replace(cfg, firmware=replace(cfg.firmware, fw_minor=2)))
    hello, frames = pf.collect(io, 1.0)
    io.close()
    checks = {c.name: c for c in pf.board_checks(hello, frames, expected_speed_source=SPEED_SOURCE_OPTICAL)}
    assert checks["Nguồn đo tốc độ"].status == pf.OK
    assert checks["Chế độ firmware"].status == pf.MISSING and "không PWM" in checks["Chế độ firmware"].detail
    assert "Tốc độ (MT6701)" not in checks
    assert "không chứng minh" in checks["Tốc độ (Encoder quang TCRT5000 (A/B))"].detail
    checks = {c.name: c for c in pf.board_checks(hello, frames, expected_speed_source=SPEED_SOURCE_MT6701)}
    assert checks["Nguồn đo tốc độ"].status == pf.MISSING


def test_no_board_is_reported_without_crashing():
    checks = pf.board_checks(None, [])
    assert [c.status for c in checks] == [pf.MISSING] and "HELLO_ACK" in checks[0].detail


def test_localization_gates_and_map(tmp_path):
    config = load_lidar_pose_config()
    checks = pf.localization_checks(config, None)
    gates = [c for c in checks if c.name == "Chốt bo thật"]
    assert gates and all(c.status == pf.MISSING for c in gates)        # hướng gá, p04, DV-2, DV-1 chưa làm
    assert checks[-1].status == pf.MISSING and "--ban-do" in checks[-1].detail
    assert "không có costmap.json" in pf.map_problem(tmp_path)
    (tmp_path / "costmap.json").write_text(json.dumps({"costmap": {}}), encoding="utf-8")
    assert pf.map_problem(tmp_path)                                     # không phải bản đồ map_builder


def test_render_summarises_and_cli_exit_code(capsys):
    text = pf.render([pf.Check("Bo", "Liên lạc", pf.OK, "x"), pf.Check("Bo", "Giới hạn", pf.WARN, "y")])
    assert "SẴN SÀNG: 0 mục chưa đạt, 1 cảnh báo." in text
    assert pf.main(["--mo-phong", "--giay", "0.5"]) == 1               # chốt định vị còn chặn
    assert "CHƯA SẴN SÀNG" in capsys.readouterr().out
