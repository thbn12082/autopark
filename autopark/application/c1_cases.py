"""Chuyển yêu cầu của từng bài tập sang hệ trục sau của bản đồ C1 hiện hành."""
import math
from dataclasses import dataclass, replace

import numpy as np

from autopark.domain.types import ParkingGoal, ParkingMode, Pose, wrap_angle
from autopark.geometry.footprint import check_pose
from autopark.perception.costmap import FREE, OCCUPIED


@dataclass(frozen=True)
class CaseChoice:
    offset: Pose | None = None
    slot_index: int | None = None
    mode: ParkingMode | None = None
    intent: str | None = None
    message: str = ""
    diagnostic: bool = False
    template: ParkingGoal | None = None


def head_in_case(perpendicular):
    """Cùng bài tìm khe vuông góc, chọn hướng vào bằng đầu xe trên menu FSD."""
    return replace(perpendicular, key="c1_head_in", title="Tìm khe vuông góc, tiến vào ô")


def entry_intent(mode):
    return {ParkingMode.HEAD_IN: "forward_entry", ParkingMode.REVERSE_IN: "reverse_entry"}.get(mode)


SLOT_MODES = {
    "c1_head_in": ParkingMode.HEAD_IN,
    "demo_vuong_goc": ParkingMode.REVERSE_IN, "park_perp_rotated": ParkingMode.REVERSE_IN,
    "park_perp_shifted": ParkingMode.REVERSE_IN, "demo_song_song": ParkingMode.PARALLEL,
    "park_parallel_rotated": ParkingMode.PARALLEL, "park_parallel_shifted": ParkingMode.PARALLEL,
}


def _diagnose(key, real, scene, cfg):
    """Kiểm một tư thế giả định bằng hình học C1, không đổi tư thế xuất phát của phiên."""
    start_case = key == "park_invalid_start" or "start_" in key
    which = "xuất phát" if start_case else "đích"
    if key.endswith("body_outside"):
        b = scene.bounds
        x = (b.xmin + cfg.rear_overhang / 2 if start_case else
             b.xmax - (cfg.wheelbase + cfg.front_overhang) / 2)
        result = check_pose(cfg, Pose(x, scene.start.y, 0), [], b)
        if result.out_of_bounds:
            return f"Từ chối {which} giả định: trục sau ở trong bản đồ, {'đuôi' if start_case else 'mũi'} xe vượt biên."
        return "Chưa tái hiện được lỗi vượt biên trên bản đồ này."

    rows, cols = np.nonzero(real.states == OCCUPIED)
    grid = real.grid
    xs = grid.x_min + (cols + .5) * grid.resolution
    ys = grid.y_min + (rows + .5) * grid.resolution
    distance = np.hypot(xs - scene.start.x, ys - scene.start.y)
    tail = key.endswith("tail_overlap")
    for i in np.argsort(distance)[:128]:
        x, y = float(xs[i]), float(ys[i])
        yaw = math.atan2(scene.start.y - y, scene.start.x - x)
        point = Pose(x, y, yaw)
        if tail:
            # Đặt điểm C1 vào góc đuôi. Tâm trục sau và phần thân trước phải ở vùng đã thấy trống.
            point = Pose(*point.to_world(cfg.rear_overhang - .005, cfg.width / 2 - .005), yaw)
            free_points = [point.to_world(a, b) for a in (0, cfg.wheelbase)
                           for b in (-cfg.width / 2, 0, cfg.width / 2)]
            if any(not scene.bounds.contains_point(*p) or real.states[grid.index(*p)] != FREE
                   for p in free_points):
                continue
        hit = check_pose(cfg, point, scene.obstacles, scene.bounds)
        if hit.collides and not hit.out_of_bounds:
            part = "góc đuôi chạm" if tail else "thân xe chồng lên"
            return f"Từ chối {which} giả định: {part} vật C1 tại ({x:.2f}, {y:.2f}) m."
    return "Chưa có điểm vật cản C1 phù hợp để tái hiện lỗi trên bản đồ này."


def _intent(key):
    if "two_cusps" in key:
        return "two_changes"
    if "columns_" in key:
        return "left_s" if "left_s" in key else "right_s"
    if ("reverse" in key and not key.endswith("then_reverse")) or key == "demo_lui_vao_khe":
        return "reverse"
    if key == "maneuver_slot_forward_exit" or key.startswith(("maneuver_turn_", "maneuver_door_", "maneuver_followup_")):
        return "forward"
    return None


def resolve_case(entry, real, scene, cfg, candidates=(), chosen=None):
    """Chỉ xuất đích tương đối, chỉ số ô thật hoặc kết quả kiểm hình học."""
    key = entry.key
    if key.startswith("maneuver_refuse_") or key == "park_invalid_start":
        return CaseChoice(message=_diagnose(key, real, scene, cfg), diagnostic=True)
    ref = entry.build().scenario
    mode = SLOT_MODES.get(key)
    if mode is not None:
        matches = [i for i, c in enumerate(candidates) if mode in c.modes]
        if not matches:
            kind = "vuông góc" if mode != ParkingMode.PARALLEL else "song song"
            return CaseChoice(message=f"Bản đồ C1 chưa tìm thấy khe {kind} phù hợp.")
        # Ưu tiên ô người dùng đang chọn, tiếp đến là ô gần nhất trong các ứng viên cùng kiểu.
        def priority(i):
            candidate = candidates[i]
            distance = math.hypot(candidate.slot.cx - scene.start.x, candidate.slot.cy - scene.start.y)
            return (candidate.boundary_unknown, not candidate.open_pair, distance)
        ordered = [chosen] if chosen in matches else sorted(matches, key=priority)
        index = next((i for i in ordered if check_pose(
            cfg, candidates[i].slot.goal_pose(cfg, mode, scene.start.yaw),
            scene.obstacles, scene.bounds).ok), None)
        if index is None:
            return CaseChoice(message="C1 thấy khe, nhưng thân xe ở đích chạm vật hoặc vùng chưa quét.")
        return CaseChoice(slot_index=index, mode=mode, template=ref.goal,
                          intent=entry_intent(mode))
    pose = ref.goal.pose
    dx, dy = ref.start.to_body(pose.x, pose.y)
    return CaseChoice(offset=Pose(dx, dy, wrap_angle(pose.yaw - ref.start.yaw)), intent=_intent(key), template=ref.goal)
