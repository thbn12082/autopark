"""Đối chiếu hướng xe giữa con quay BNO085 và định vị LiDAR (autopark/safety/imu_check.py, 30/11/2026)."""
from __future__ import annotations

from dataclasses import replace
import math

import pytest

from autopark.safety.imu_check import ImuHeadingCheck
from autopark.control.imu_motion import GyroMotion


def test_motion_uses_device_interval_for_batched_frames_and_wrap():
    gyro = GyroMotion()
    gyro.add(10., 0xfffffff0, .2)
    gyro.add(10., 4, .4)
    gyro.add(10.02, 24, .6)
    assert gyro.angle(9.98, 10.02) == pytest.approx(.016)
    assert gyro.angle(10.02, 10.04) == pytest.approx(.012)
    assert gyro.turns(10.02, 10.07) is None
    gyro.add(10.04, 44, None)
    assert gyro.turns(10.02, 10.04) is None
    gyro.add(10.06, 64, .4)
    gyro.add(10.18, 184, .4)
    gyro.add(10.20, 204, .4)
    assert gyro.turns(10.06, 10.20) is None
    assert gyro.angle(10.18, 10.20) == pytest.approx(.008)


def feed(check, rate, t0, t1, dt=0.05):
    t = t0
    while t <= t1 + 1e-9:
        check.add_gyro(round(t, 6), rate)
        t += dt


def test_agreeing_turn_is_quiet():
    check = ImuHeadingCheck()
    feed(check, 0.4, 0.0, 2.0)                                       # quay trái 0,4 rad/s
    results = [check.add_pose(t, 0.4 * t) for t in (0.2, 0.6, 1.0, 1.4, 1.8)]
    assert results == [None] * 5 and check.checks >= 3 and check.disagreements == 0


def test_pose_jump_without_rotation_is_reported_once():
    check = ImuHeadingCheck()
    feed(check, 0.0, 0.0, 3.0)                                       # con quay: không quay
    assert check.add_pose(0.5, 0.0) is None
    found = check.add_pose(1.2, math.radians(12))                    # LiDAR nhảy 12°: khớp nhầm
    assert found is not None and math.degrees(found.lidar_rad) == pytest.approx(12)
    assert abs(found.gyro_rad) < 1e-9 and "khớp nhầm" in found.describe()
    assert check.add_pose(1.4, math.radians(12)) is None             # đã báo: cửa sổ bắt đầu lại


def test_small_differences_and_gyro_gaps_are_tolerated():
    check = ImuHeadingCheck()
    feed(check, 0.3, 0.0, 1.0)
    assert check.add_pose(0.1, 0.03) is None
    assert check.add_pose(0.9, 0.03 + 0.24 + math.radians(4)) is None    # lệch 4° < ngưỡng 6°
    check.add_gyro(1.05, None)                                       # mất IMU: không cộng xuyên qua khoảng hở
    feed(check, 0.0, 1.5, 3.0)
    assert check.add_pose(2.0, 0.0) is None and check.add_pose(2.9, math.radians(20)) is not None
    check.reset()
    assert check.add_pose(5.0, 0.0) is None


def test_parking_run_in_simulation_has_no_false_alarm():
    from autopark.application.session import Session, SessionState
    from autopark.application.vehicle_link import DriveMode, SimTruthPose, VehicleLink
    from autopark.domain.types import VehicleState
    from autopark.storage.scenario_store import load_scenario, load_vehicle_config
    from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT, SimIOConfig, SimVehicleIO
    from tests.conftest import PROJECT_ROOT

    scenario = load_scenario(PROJECT_ROOT / "scenarios" / "thao_tac_cua_hep.json")
    session = Session(scenario, load_vehicle_config(PROJECT_ROOT / "configs" / "vehicle_default.json"))
    assert session.plan_sync().ok
    io = SimVehicleIO(session.cfg, SimIOConfig(firmware=replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=200,
                                                                max_steer_mrad=450)),     # bo MN300
                      start=VehicleState(scenario.start, 0.0, 0.0, 0.0))
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=SimTruthPose(io))
    session.set_vehicle_link(link)
    session.start_run()
    for _ in range(600):
        session.advance(0.1)
        if not session.simulating:
            break
    assert session.state == SessionState.COMPLETED
    assert link.imu_check.checks > 10 and link.imu_check.disagreements == 0
    assert all(r["gyro_z_rad_s"] != "" for r in link.telemetry_rows[5:])       # IMU vào telemetry.csv
