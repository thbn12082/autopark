"""Ứng viên nối trực tiếp dành cho đích xa trong vùng thoáng.

Các từ Reeds–Shepp không đổi chiều được xét từ ngắn đến dài với dư góc lái cho
bộ bám và lề tìm kiếm như chặng đầu của lưới. Không nhận đường vòng quá dài chỉ
để giữ một chiều. Kiểm tra vùng quét toàn thân trên mọi đoạn trước khi trả về;
portfolio vẫn kiểm chứng kín vòng và giới hạn thao tác như các ứng viên khác.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from autopark.domain.computation import checkpoint
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.geometry.footprint import check_pose, check_motion
from autopark.planning import reeds_shepp_full as rs
from autopark.planning.computation import controlled_plan
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult


@dataclass(frozen=True)
class DirectParams:
    min_distance: float = .70
    max_distance_ratio: float = 1.6
    steer_ratio: float = .85
    safety_margin: float = .03
    sample_step: float = .02
    cruise_speed: float = .15
    approach_speed: float = .08
    time_limit: float = .35


@controlled_plan(.35)
def plan(start, goal, cfg, obstacles, bounds, params: DirectParams | None = None) -> PlanResult:
    p = params or DirectParams()
    t0 = time.perf_counter()

    def failed(status, message):
        return PlanResult(status, message, elapsed=time.perf_counter() - t0)

    distance = start.distance_to(goal)
    if distance < p.min_distance:
        return failed("NO_PATH", "Thao tác gần: chuyển cho lưới nhịp gộp")
    # Không trả START/GOAL_INVALID do lề TÌM KIẾM: chỉ hình học xe thật.
    a = check_pose(cfg, start, obstacles, bounds)
    b = check_pose(cfg, goal, obstacles, bounds)
    if not a.ok:
        return failed("START_INVALID", f"Xuất phát không hợp lệ: {a.describe()}")
    if not b.ok:
        return failed("GOAL_INVALID", f"Đích không hợp lệ: {b.describe()}")
    margin = max(0.0, min(p.safety_margin, a.min_clearance / 2, b.min_clearance / 2))
    max_steer = cfg.max_steer * p.steer_ratio
    maxc = math.tan(max_steer) / cfg.wheelbase
    if maxc <= 0:
        return failed("NO_PATH", "Không có giới hạn góc lái dùng được")
    checker = FastCollisionChecker(cfg, obstacles, bounds, margin)
    tried = 0
    for path in sorted(rs.candidate_paths(start, goal, maxc), key=lambda path: path.length):
        checkpoint()
        if path.n_cusps != 0 or path.length / maxc > p.max_distance_ratio * distance:
            continue
        tried += 1
        samples = rs.sample_path(start, path, maxc, p.sample_step)
        # Lọc nhanh, sau đó SAT không thay thế kiểm tra vùng quét giữa mẫu.
        clear = True
        for pose, _, _ in samples:
            checkpoint()
            if not checker.pose_obj_ok(pose):
                clear = False
                break
        if not clear:
            continue
        for (pa, _, _), (pb, _, _) in zip(samples, samples[1:]):
            checkpoint()
            if not check_motion(cfg, pa, pb, obstacles, bounds, margin).ok:
                clear = False
                break
        if not clear or len(samples) < 2:
            continue
        steer = {"L": max_steer, "R": -max_steer, "S": 0.0}
        raw = [(pose, direction, steer[m]) for pose, direction, m in samples]
        raw[0] = (raw[0][0], raw[1][1], raw[1][2])
        traj = build_trajectory(raw, goal, cfg, p.cruise_speed, p.approach_speed)
        return PlanResult("OK", f"Nối trực tiếp {traj.length:.2f} m, không đổi chiều", traj,
                          time.perf_counter() - t0, rs_tries=tried, margin_used=margin)
    return PlanResult("NO_PATH", "Không có nối trực tiếp ngắn và an toàn một chiều", elapsed=time.perf_counter() - t0,
                      rs_tries=tried, margin_used=margin)
