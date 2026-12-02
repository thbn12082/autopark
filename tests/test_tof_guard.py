"""Chốt dừng theo VL53L1X (autopark/safety/tof_guard.py, VehicleLink.command, 30/11/2026)."""
from __future__ import annotations

from dataclasses import replace
import math

import pytest

from autopark.application.session import Session, SessionState
from autopark.application.vehicle_link import DriveMode, LinkParams, SimTruthPose, VehicleLink
from autopark.domain.types import ParkingGoal, Pose, VehicleState
from autopark.safety.tof_guard import FRONT, REAR, TofGuardConfig, stopping_distance, tof_danger, travel_direction
from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT, SimIOConfig, SimVehicleIO

CFG = TofGuardConfig(margin_m=0.03, decel_mps2=0.6, latency_s=0.15)


def test_direction_follows_the_command_then_the_measurement():
    assert travel_direction(0.1, -0.2, CFG) == 1                    # lệnh bộ bám thắng
    assert travel_direction(0.0, -0.05, CFG) == -1                  # dừng ở điểm đổi chiều: theo số đo
    assert travel_direction(0.0, 0.005, CFG) == 0
    assert travel_direction(0.0, None, CFG) == 0


def test_only_the_sensor_facing_the_travel_direction_can_stop_the_car():
    tof = (0.10, 0.05, 0.02, 0.02)                                  # hai bên rất sát: không xét
    assert tof_danger(tof, 0.1, 0.1, 0.50, CFG).sensor == FRONT     # trước 10 cm, còn đi 50 cm
    assert tof_danger(tof, -0.1, -0.1, 0.50, CFG).sensor == REAR
    assert tof_danger(tof, 0.0, 0.0, 0.50, CFG) is None             # đứng yên


def test_obstacle_beyond_the_planned_stop_is_allowed():
    # lùi vào ô, còn 4 cm là tới đích, tường sau cách 9 cm: dừng đúng kế hoạch trước tường, không phải dừng nhầm
    assert tof_danger((None, 0.09, None, None), -0.03, -0.03, 0.04, CFG) is None
    # cùng tường nhưng còn 10 cm phải lùi: tường nằm trong quãng sắp đi
    danger = tof_danger((None, 0.09, None, None), -0.03, -0.03, 0.10, CFG)
    assert danger is not None and danger.limit_m == pytest.approx(0.13) and "sau" in danger.describe()


def test_braking_distance_counts_when_the_segment_is_nearly_done():
    v = 0.3
    stop = stopping_distance(v, CFG)                                # 0,045 + 0,075 = 0,12 m
    assert stop == pytest.approx(0.12)
    assert tof_danger((0.14, None, None, None), v, v, 0.0, CFG) is not None
    assert tof_danger((0.16, None, None, None), v, v, 0.0, CFG) is None


@pytest.mark.parametrize("direction", [1, -1])
def test_guard_keeps_the_actual_rolling_direction_when_command_reverses(direction):
    # A contrary target must not hide the obstacle in the real stopping distance of the moving car.
    readings = (0.14, None, None, None) if direction > 0 else (None, 0.14, None, None)
    danger = tof_danger(readings, -direction * 0.05, direction * 0.30, 0.10, CFG)
    assert danger is not None and danger.sensor == (FRONT if direction > 0 else REAR)
    assert danger.limit_m == pytest.approx(0.15)
    # Beyond the stopping horizon in the old direction: not an obstacle on the new path.
    readings = (0.16, None, None, None) if direction > 0 else (None, 0.16, None, None)
    assert tof_danger(readings, -direction * 0.05, direction * 0.30, 0.10, CFG) is None


def test_guard_uses_target_speed_when_measurement_lags_acceleration():
    danger = tof_danger((0.14, None, None, None), 0.30, 0.05, 0.01, CFG)
    assert danger is not None and danger.limit_m == pytest.approx(0.15)


def test_invalid_readings_never_stop_the_car():
    assert tof_danger((None, None, None, None), 0.1, 0.1, 1.0, CFG) is None
    assert tof_danger((math.nan, 0.01, None, None), 0.1, 0.1, 1.0, CFG) is None
    assert tof_danger((), 0.1, 0.1, 1.0, CFG) is None
    with pytest.raises(ValueError):
        TofGuardConfig(decel_mps2=0.0)


# ---- phiên đỗ mô phỏng ----------------------------------------------------------------------------------------------
FRONT_OVERHANG_X = 0.19 + 0.06            # mũi xe so với tâm trục sau, theo cfg của tests/conftest.py


def straight_run(scenario, cfg, wall_x: float, *, params: LinkParams | None = None):
    scenario.obstacles = []
    scenario.start, scenario.goal = Pose(0.5, 1.0, 0.0), ParkingGoal(Pose(0.95, 1.0, 0.0))
    session = Session(scenario, cfg)
    assert session.plan_sync().ok
    sim = SimIOConfig(firmware=replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=200))
    io = SimVehicleIO(cfg, sim, start=VehicleState(scenario.start, 0.0, 0.0, 0.0))
    io.tof_model = lambda truth: (wall_x - (truth.pose.x + FRONT_OVERHANG_X), None, None, None)
    session.set_vehicle_link(VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=SimTruthPose(io),
                                         params=params or LinkParams()))
    session.start_run()
    nose = 0.0
    for _ in range(600):
        session.advance(0.05)
        nose = max(nose, io.truth.pose.x + FRONT_OVERHANG_X)
        if not session.simulating:
            break
    return session, nose


def test_unexpected_low_obstacle_in_the_path_stops_the_run(scenario, cfg):
    wall = 0.95 + FRONT_OVERHANG_X - 0.15                            # vật lạ 15 cm trước chỗ mũi xe sẽ dừng
    session, nose = straight_run(scenario, cfg, wall)
    codes = [e.code for e in session.safety_events]
    assert session.state != SessionState.COMPLETED and codes and codes[0] == "TOF_OBSTACLE"
    assert nose < wall                                              # không chạm vật
    assert any(r["kind"] == "TRACK" and r["note"].startswith("ToF thấy vật") for r in session.run_link.command_rows)


def test_wall_just_behind_the_goal_does_not_stop_the_run(scenario, cfg):
    wall = 0.95 + FRONT_OVERHANG_X + 0.05                            # tường ngay sau đích 5 cm
    session, nose = straight_run(scenario, cfg, wall)
    assert session.state == SessionState.COMPLETED, [e.code for e in session.safety_events]
    assert nose < wall


def test_guard_can_be_switched_off(scenario, cfg):
    wall = 0.95 + FRONT_OVERHANG_X - 0.15
    session, _ = straight_run(scenario, cfg, wall, params=LinkParams(tof_guard=False))
    assert "TOF_OBSTACLE" not in [e.code for e in session.safety_events]
