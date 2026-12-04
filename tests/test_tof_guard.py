"""Chốt dừng theo VL53L1X (autopark/safety/tof_guard.py, VehicleLink.command, 30/11/2026)."""
from __future__ import annotations

from dataclasses import replace
import math
from pathlib import Path

import numpy as np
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


# ---- hai cảm biến góc đuôi (configs/tof_mounts_v1.json, 03/12/2026) ------------------------------------------------
import json

from autopark.application.session import SessionError
from autopark.safety.tof_guard import Body, TofLayout, expected_ranges, load_layout

LAYOUT = load_layout()
BODY = Body(-0.047, 0.247, 0.08, 0.21)                         # configs/vehicle_measured.json
REAR_LEFT = 2


def corner_reading(point, mount_index=REAR_LEFT, layout=LAYOUT):
    """Khoảng cách VL53L1X góc thấy một vật điểm (hệ xe), None nếu vật ngoài chùm."""
    m = layout.mounts[mount_index]
    dx, dy = point[0] - m.x, point[1] - m.y
    off = (math.atan2(dy, dx) - m.yaw + math.pi) % (2 * math.pi) - math.pi
    return math.hypot(dx, dy) if abs(off) <= m.fov / 2 else None


def guard(tof, speed=-0.1, remaining=0.5, steer=0.0):
    return tof_danger(tof, speed, speed, remaining, CFG, layout=LAYOUT, body=BODY, steers=(steer, steer))


def test_default_layout_keeps_centre_sensors_and_moves_the_sides_to_the_rear_corners():
    assert LAYOUT.names() == ("trước", "sau", "góc sau trái", "góc sau phải")
    front, rear, left, right = LAYOUT.mounts
    assert front.axial and rear.axial and not left.axial and not right.axial
    assert left.faces(-1) and right.faces(-1) and not left.faces(1) and not right.faces(1)


def test_rear_corner_stops_only_when_the_tail_swings_towards_the_object():
    d = corner_reading((-0.10, 0.11))                            # vật thấp sau-trái, ngoài bề rộng thân xe
    assert d == pytest.approx(0.061, abs=0.001)
    tof = (None, None, d, None)
    assert guard(tof, steer=0.0) is None                         # lùi thẳng: đuôi không quét qua
    assert guard(tof, steer=-0.45) is None                       # lùi đánh phải: đuôi quét sang phải
    danger = guard(tof, steer=0.45)                              # lùi đánh trái: góc đuôi trái quét qua vật
    assert danger is not None and danger.swept and danger.sensor == REAR_LEFT
    assert "góc sau trái" in danger.describe() and "vùng thân xe" in danger.describe()


def test_slot_side_walls_do_not_stop_a_straight_reverse():
    for gap in (0.03, 0.04, 0.06, 0.10):                         # tường song song bên trái, cách thân xe `gap`
        d = gap / math.sin(math.radians(145 - 13.5))             # mép chùm gần tường nhất
        assert guard((None, None, d, None)) is None, gap


def test_corner_sensors_are_ignored_when_driving_forward_or_out_of_range():
    d = corner_reading((-0.10, 0.11))
    assert guard((None, None, d, None), speed=0.1, steer=0.45) is None
    assert guard((None, None, 0.03, None), steer=0.45) is None   # dưới tầm tối thiểu 4 cm của tệp gá
    assert guard((None, None, math.nan, None), steer=0.45) is None


def test_centre_sensors_keep_the_remaining_distance_rule_with_a_layout():
    assert guard((None, 0.09, None, None), speed=-0.03, remaining=0.04) is None
    danger = guard((None, 0.09, None, None), speed=-0.03, remaining=0.10)
    # 04/12/2026: cảm biến giữa cũng xét theo vùng thân xe quét, tới hết quãng còn lại (0,10 + lề 0,03)
    assert danger is not None and danger.swept and danger.sensor == REAR and danger.limit_m == pytest.approx(0.13)


def test_corner_check_uses_the_actual_rolling_direction_too():
    d = corner_reading((-0.10, 0.11))
    # lệnh tiến mới nhưng xe còn lùi 0,3 m/s: góc đuôi vẫn được xét theo quãng phanh
    danger = tof_danger((None, None, d, None), 0.05, -0.30, 0.10, CFG, layout=LAYOUT, body=BODY, steers=(0.45, 0.45))
    assert danger is not None and danger.sensor == REAR_LEFT


def fixture_layout(tmp_path, cfg) -> str:
    """Tệp gá như v1 nhưng theo kích thước xe của tests/conftest.py."""
    data = json.loads(Path(LAYOUT.source).read_text(encoding="utf-8"))
    tail, half = -cfg.rear_overhang, cfg.width / 2
    for row in data["sensors"]:
        if row["index"] == 0:
            row["x_m"] = cfg.wheelbase + cfg.front_overhang
        else:
            row["x_m"] = tail
        if row["index"] == 2:
            row["y_m"] = half
        if row["index"] == 3:
            row["y_m"] = -half
    path = tmp_path / "tof_mounts.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return str(path)


def reverse_run(scenario, cfg, tof_model, params: LinkParams):
    scenario.obstacles = []
    scenario.start, scenario.goal = Pose(0.95, 1.0, 0.0), ParkingGoal(Pose(0.6, 1.0, 0.0))
    session = Session(scenario, cfg)
    assert session.plan_sync().ok
    sim = SimIOConfig(firmware=replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=200))
    io = SimVehicleIO(cfg, sim, start=VehicleState(scenario.start, 0.0, 0.0, 0.0))
    io.tof_model = tof_model
    session.set_vehicle_link(VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=SimTruthPose(io), params=params))
    session.start_run()
    for _ in range(800):
        session.advance(0.05)
        if not session.simulating:
            break
    return session


def test_reverse_into_a_slot_with_a_close_side_wall_completes(scenario, cfg, tmp_path):
    params = LinkParams(tof_layout_path=fixture_layout(tmp_path, cfg))
    mount = TofLayout.load(params.tof_layout_path).mounts[REAR_LEFT]
    wall_y = 1.0 + cfg.width / 2 + 0.04                          # tường trái cách thân xe 4 cm

    def tof_model(truth):
        p = truth.pose
        sx = p.x + math.cos(p.yaw) * mount.x - math.sin(p.yaw) * mount.y
        sy = p.y + math.sin(p.yaw) * mount.x + math.cos(p.yaw) * mount.y
        best = max(math.sin(p.yaw + mount.yaw + a) for a in (-mount.fov / 2, 0.0, mount.fov / 2))
        return (None, None, (wall_y - sy) / best if best > 0 else None, None)

    session = reverse_run(scenario, cfg, tof_model, params)
    assert session.state == SessionState.COMPLETED, [e.message for e in session.safety_events]


def test_missing_layout_file_refuses_the_start(scenario, cfg, tmp_path):
    with pytest.raises(SessionError, match="tệp gá VL53L1X"):
        reverse_run(scenario, cfg, lambda truth: (None, None, None, None),
                    LinkParams(tof_layout_path=str(tmp_path / "khong_co.json")))


# ---- cảm biến giữa theo vùng quét và lọc theo bản đồ (04/12/2026) ---------------------------------------------------
def test_centre_sensor_ignores_a_wall_the_path_turns_away_from():
    # Tiến, đánh hết lái trái; tường thẳng phía trước-phải cách mũi 0,30 m, lọt mép chùm của cảm biến giữa mũi.
    tof = (0.30, None, None, None)
    old_rule = TofGuardConfig(axial_swept=False)
    assert tof_danger(tof, 0.1, 0.1, 0.5, old_rule, layout=LAYOUT, body=BODY, steers=(0.45, 0.45)) is not None
    assert tof_danger(tof, 0.1, 0.1, 0.5, CFG, layout=LAYOUT, body=BODY, steers=(0.45, 0.45)) is None
    assert tof_danger(tof, 0.1, 0.1, 0.5, CFG, layout=LAYOUT, body=BODY, steers=(0.0, 0.0)) is not None   # đi thẳng


def test_readings_explained_by_the_map_do_not_stop_but_new_objects_do():
    from autopark.domain.types import Pose as P
    from autopark.lidar.synthetic import box_segments
    wall = box_segments(-0.20, 0.0, 0.02, 1.0)                 # thành ngang sau đuôi 15 cm
    expected = expected_ranges(LAYOUT, P(0.0, 0.0, 0.0), wall)
    assert expected[REAR] == pytest.approx(0.20 - 0.01 - 0.047, abs=0.002)
    assert expected[0] == math.inf                               # mũi không thấy gì trong tầm
    reading = (None, expected[REAR], None, None)
    assert guard(reading, remaining=0.5) is not None             # không có bản đồ: thành trên đường lùi → dừng
    assert tof_danger(reading, -0.1, -0.1, 0.5, CFG, layout=LAYOUT, body=BODY, steers=(0.0, 0.0),
                      expected=expected) is None                 # thành đã có trên bản đồ: bộ lập đường đã tính
    closer = (None, expected[REAR] - 0.06, None, None)           # vật thấp mới trước thành 6 cm
    assert tof_danger(closer, -0.1, -0.1, 0.5, CFG, layout=LAYOUT, body=BODY, steers=(0.0, 0.0),
                      expected=expected) is not None


def test_layout_bench_runs_and_map_filter_removes_wall_stops():
    from autopark.evaluation import tof_layout_bench as tb
    from autopark.storage.scenario_store import load_vehicle_config
    from autopark.decision.bench import scenarios
    from autopark.lidar.synthetic import scenario_segments
    cfg = load_vehicle_config(tb.ROOT / "configs" / "vehicle_measured.json")
    name, sc = next((n, s) for n, s in scenarios(cfg) if n == "lui_vao_khe")
    path = tb.densify(tb.plan(sc, cfg))
    base = scenario_segments(sc, room_margin_m=0.0)
    lay = tb.layouts(cfg)["goc_duoi_4"]
    baseline = tb.run_episode(name, "x", lay, cfg, path, base, None, TofGuardConfig(), map_filter=True)
    assert not baseline.stopped
    boxes = tb.sample_boxes(sc, cfg, path, 6, np.random.default_rng(1))
    eps = [tb.run_episode(name, "x", lay, cfg, path, base, b, TofGuardConfig(), None, True) for b in boxes]
    assert {e.outcome for e in eps} <= {"chan_kip", "va", "dung_nham", "dung"}
    s = tb.summarize([baseline] + eps, ["x"])["x"]
    assert s["luot_khong_vat"] == 1 and s["dung_nham_vi_thanh"] == 0 and s["vat_tren_duong"] == s["vat_cham_duoc"]
