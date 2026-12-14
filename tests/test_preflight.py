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


def run_board(config=None, seconds=1.0):
    io = SimVehicleIO(VEHICLE, config or pf.car_like_sim_config())
    hello, frames = pf.collect(io, seconds)
    limits = io.check_limits(VEHICLE, emit_event=False)
    io.close()
    return {c.name: c for c in pf.board_checks(hello, frames, limits)}


def test_car_like_board_passes_board_checks_and_flags_measure_only_speed():
    checks = run_board()
    assert checks["Liên lạc"].status == checks["Giới hạn"].status == checks["Góc lái"].status == pf.OK
    assert checks["Tốc độ đo"].status == pf.WARN and "chỉ đo" in checks["Tốc độ đo"].detail
    assert checks["IMU (BNO085)"].status == pf.OK


def test_missing_speed_and_risky_limits_are_blocking():
    cfg = pf.car_like_sim_config()
    cfg = replace(cfg, sensors=SimSensorConfig(speed_available=False),
                  firmware=replace(cfg.firmware, max_steer_mrad=524))   # bo cho lái quá góc planner giả định
    checks = run_board(cfg)
    assert checks["Tốc độ đo"].status == pf.MISSING and "chưa có" in checks["Tốc độ đo"].detail
    assert checks["Giới hạn"].status == pf.MISSING


def test_preflight_refuses_signed_speed_noise_that_averages_to_zero():
    io = SimVehicleIO(VEHICLE, pf.car_like_sim_config())
    hello, frames = pf.collect(io, 1.0)
    io.close()
    noisy = [replace(f, speed_mps=(0.12 if i % 2 == 0 else -0.12)) for i, f in enumerate(frames)]
    checks = {c.name: c for c in pf.board_checks(hello, noisy)}
    assert checks["Tốc độ đo"].status == pf.MISSING
    assert "chưa xác nhận đứng yên" in checks["Tốc độ đo"].detail


@pytest.mark.parametrize("minor,expected", [(2, pf.MISSING), (3, pf.OK), (4, pf.OK), (5, pf.OK), (6, pf.OK), (7, pf.OK)])
def test_mt_source_versions_and_measurement_only_gate(minor, expected):
    from autopark.transport.vehicle_io import SPEED_SOURCE_LEGACY
    cfg = pf.car_like_sim_config()
    io = SimVehicleIO(VEHICLE, replace(cfg, firmware=replace(cfg.firmware, fw_minor=minor)))
    hello, frames = pf.collect(io, 1.0)
    io.close()
    checks = {c.name: c for c in pf.board_checks(hello, frames, expected_speed_source=SPEED_SOURCE_LEGACY)}
    assert checks["Nguồn đo tốc độ"].status == expected
    if minor in (2, 3, 5, 6, 7):
        assert checks["Chế độ firmware"].status == pf.MISSING
        if minor in (5, 6, 7):
            assert "thử ga thấp" in checks["Chế độ firmware"].detail
    else:
        assert "Chế độ firmware" not in checks


def test_no_board_is_reported_without_crashing():
    checks = pf.board_checks(None, [])
    assert [c.status for c in checks] == [pf.MISSING] and "HELLO_ACK" in checks[0].detail


def test_localization_gates_and_map(tmp_path):
    config = load_lidar_pose_config()
    checks = pf.localization_checks(config, None)
    gates = [c for c in checks if c.name == "Chốt bo thật"]
    if config.unmet():
        assert [c.detail for c in gates] == config.unmet()
        assert all(c.status == pf.MISSING for c in gates)
    else:
        assert len(gates) == 1 and gates[0].status == pf.OK
    assert checks[-1].status == pf.MISSING and "--ban-do" in checks[-1].detail
    assert "không có costmap.json" in pf.map_problem(tmp_path)
    (tmp_path / "costmap.json").write_text(json.dumps({"costmap": {}}), encoding="utf-8")
    assert pf.map_problem(tmp_path)                                     # không phải bản đồ map_builder


def test_render_summarises_and_cli_exit_code(capsys):
    text = pf.render([pf.Check("Bo", "Liên lạc", pf.OK, "x"), pf.Check("Bo", "Giới hạn", pf.WARN, "y")])
    assert "SẴN SÀNG: 0 mục chưa đạt, 1 cảnh báo." in text
    assert pf.main(["--mo-phong", "--giay", "0.5"]) == 1               # thiếu bản đồ tĩnh cho CLI
    assert "CHƯA SẴN SÀNG" in capsys.readouterr().out


@pytest.mark.parametrize("minor", [13, 14])
def test_current_profile_does_not_require_wheel_feedback(minor):
    from autopark.transport.vehicle_io import SPEED_SOURCE_NONE
    cfg = pf.car_like_sim_config()
    io = SimVehicleIO(VEHICLE, replace(cfg, firmware=replace(cfg.firmware, fw_minor=minor)))
    try:
        hello, frames = pf.collect(io, 1.0)
    finally:
        io.close()
    checks = {c.name: c for c in pf.board_checks(hello, frames, expected_speed_source=SPEED_SOURCE_NONE)}
    assert checks["Nguồn đo tốc độ"].status == pf.OK
    assert "Tốc độ đo" not in checks
    if minor == 14:
        assert checks["Chế độ firmware"].status == pf.MISSING
    else:
        missing = [replace(f, imu=None) for f in frames]
        assert next(c for c in pf.board_checks(hello, missing) if "BNO085" in c.name).status == pf.MISSING
