"""Đường một chiều có dịch ngang nhẹ để đưa cả thân xe qua cửa hẹp."""

from dataclasses import dataclass
import math

from autopark.domain.computation import checkpoint
from autopark.domain.types import Pose
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.geometry.footprint import check_motion, check_pose
from autopark.planning.computation import controlled_plan
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult


@dataclass(frozen=True)
class CorridorParams:
    end_shift: float
    time_limit: float = .35


def applicable(start, goal, cfg, intent):
    """Chỉ xét khi hai hướng song song và đích ở phía người dùng đã chọn."""
    if intent not in ("forward", "reverse", "forward_entry", "reverse_entry"):
        return False
    x, y = start.to_body(goal.x, goal.y)
    return (abs(start.heading_error_to(goal)) < 1e-5
            and abs(y) <= cfg.width / 4
            and cfg.wheelbase <= (x if intent in ("forward", "forward_entry") else -x) <= 5 * cfg.length)


def _curve(start, x, end_y, bow, cfg):
    # Phần cos tạo độ uốn giữa cửa. Đa thức bậc ba nối hai đầu có cùng hướng.
    steps = max(24, math.ceil(abs(x) / .008))
    samples = []
    for i in range(steps + 1):
        checkpoint()
        u = i / steps
        phase = 2 * math.pi * u
        y = bow * (1 - math.cos(phase)) / 2 + end_y * u*u * (3 - 2*u)
        slope = (bow * math.pi * math.sin(phase) + end_y * 6*u*(1-u)) / x
        second = (bow * 2*math.pi**2 * math.cos(phase) + end_y * (6 - 12*u)) / x**2
        steer = math.atan(cfg.wheelbase * second / (1 + slope*slope)**1.5)
        if abs(steer) > cfg.max_steer:
            return []
        pose = Pose(*start.to_world(x*u, y), start.yaw + math.atan(slope))
        samples.append((pose, 1 if x > 0 else -1, steer))
    return samples


@controlled_plan(.35)
def plan(start, goal, cfg, obstacles, bounds, params):
    x, y = start.to_body(goal.x, goal.y)
    for pose, status in ((start, "START_INVALID"), (goal, "GOAL_INVALID")):
        if not check_pose(cfg, pose, obstacles, bounds).ok:
            return PlanResult(status, "Thân xe ở tư thế yêu cầu bị chặn")
    if abs(x) < cfg.wheelbase:
        return PlanResult("NO_PATH", "Khoảng dọc quá ngắn để chỉnh ngang")

    # Ưu tiên đường có khoảng hở. Chỉ đường qua được kiểm vùng quét mới gửi đi bám thử.
    body = FastCollisionChecker(cfg, obstacles, bounds)
    margin = FastCollisionChecker(cfg, obstacles, bounds, margin=cfg.width / 64)
    curves = []
    for scale in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 8, -8):
        raw = _curve(start, x, y + params.end_shift, cfg.width * scale / 64, cfg)
        if raw and all(body.pose_obj_ok(pose) for pose, _, _ in raw):
            clear_samples = sum(margin.pose_obj_ok(pose) for pose, _, _ in raw)
            curves.append((clear_samples, raw))
    for _, raw in sorted(curves, key=lambda item: item[0], reverse=True):
        if all(check_motion(cfg, a[0], b[0], obstacles, bounds).ok for a, b in zip(raw, raw[1:])):
            return PlanResult("OK", "Đã tìm được đường dịch ngang qua cửa",
                              build_trajectory(raw, goal, cfg, .08, .05))
    return PlanResult("NO_PATH", "Các đường dịch ngang chạm biên hoặc vật cản")
