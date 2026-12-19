"""Sa bàn diễn tập hai hộp. Khoảng hở được nới so với bộ đánh giá gốc."""
from dataclasses import replace
import math

import numpy as np

from autopark.application.c1_cases import SLOT_MODES
from autopark.application.lidar_pose_source import build_sim_map
from autopark.application.lidar_real_parking import RealLidarMap
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, ParkingMode, Pose, Scenario
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.storage.vehicle_trial import load_demo_bays


def box_centers(entry, reference):
    """Tọa độ tâm hai hộp trong hệ trục sau lúc bắt đầu, đơn vị mét."""
    key = entry.key
    if key in SLOT_MODES or key == "park_invalid_start":
        parallel = SLOT_MODES.get(key) == ParkingMode.PARALLEL
        bay_name = {ParkingMode.PARALLEL: "parallel", ParkingMode.HEAD_IN: "forward"}.get(SLOT_MODES.get(key), "reverse")
        bay = load_demo_bays()[bay_name]
        dx = (bay.length_m + .20)/2 if parallel else 0
        dy = 0 if parallel else (bay.width_m + .15)/2
        return [(bay.center_x_m+side*dx, bay.center_y_m+side*dy) for side in (-1, 1)]
    if "door_" in key:
        x = -.22 if "reverse" in key else .34
        offset = -.015 if "offset_left" in key else .015 if "right" in key or "yaw" in key else 0
        return [(x, offset + side*.32) for side in (-1, 1)]
    if "slot_" in key or key == "demo_lui_vao_khe":
        x = .06 if "exit" in key else -.40
        offset = -.02 if "offset" in key else 0
        return [(x, offset + side*.29) for side in (-1, 1)]
    dx, dy = reference.start.to_body(reference.goal.pose.x, reference.goal.pose.y)
    if "columns" in key:
        sign = 1 if "left" in key else -1
        return [(.16, .41*sign), (.44, -.26*sign)]
    if key == "demo_cua_hep":
        return [(dx*.35, dy*.65 + .40), (dx*1.85, dy*.25 - .35)]
    if "turn_" in key:
        side = 1 if dy > 0 else -1
        inner_x = dx*.35 + (.01 if "inner_clearance" in key else 0)
        outer_x = dx*1.65 + (.025 if "outer_clearance" in key else 0)
        return [(inner_x, dy*.65 + side*.25), (outer_x, dy*.25 - side*.22)]
    if "correction" in key:
        return [(-.51, .14), (.86, -.14)]
    return [(.48, .32), (.48, -.32)]


def classroom_scene(entry, reference, conf):
    """Hình học thật của sàn tổng hợp; chỉ bộ phát tia và bộ chấm được đọc."""
    origin = conf.mount.vehicle_pose(Pose(0, 0, 0))
    # Xoay cả bố trí so với tường phòng; ca lệch dịch riêng điểm xuất phát.
    angle = math.pi/2 if entry.key.endswith("_rotated") else 0.
    nominal = Pose(origin.x, origin.y, origin.yaw + angle)
    start = nominal
    if entry.key.endswith("_shifted"):
        start = Pose(*nominal.to_world(.08, -.04), nominal.yaw + math.radians(3))
    if entry.key in ("maneuver_slot_reverse_yaw", "maneuver_door_forward_yaw"):
        angle = 4 if "slot" in entry.key else 3
        start = Pose(nominal.x, nominal.y, nominal.yaw + math.radians(angle))
    centers = box_centers(entry, reference)
    boxes = [Obstacle(f"hop_{i}", *nominal.to_world(x,y), .20,.15, nominal.yaw)
             for i,(x,y) in enumerate(centers)]
    return Scenario("Sàn hai hộp", Bounds(-1.8,-1.5,2.2,1.5), start, ParkingGoal(start), boxes)


def classroom_map(entry, reference):
    conf = load_lidar_pose_config()
    conf = replace(conf, sim=replace(conf.sim, noise_m=.003, dropout=.03, map_placements=1))
    floor = classroom_scene(entry, reference, conf)
    start, boxes = floor.start, floor.obstacles
    local, _ = build_sim_map(floor, conf, np.random.default_rng(13), conf.mount.sensor_pose(start))
    coords = [tuple(round(v, 3) for v in start.to_body(ob.cx, ob.cy)) for ob in boxes]
    return RealLidarMap(local.states, local.grid, start, ["synthetic_one_scan_position"]), coords
