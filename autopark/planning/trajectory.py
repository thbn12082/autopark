"""Quỹ đạo: dãy tư thế có chiều, đoạn cùng chiều và hồ sơ tốc độ theo giới hạn xe.

Hồ sơ tốc độ hình thang cho từng đoạn cùng chiều: xuất phát từ 0 ở đầu đoạn,
về 0 ở điểm đổi chiều/đích, giới hạn bởi gia tốc và phanh của xe; đoạn cuối
đi chậm hơn trong khoảng tiếp cận. Đây là mục tiêu cho bộ bám đường, không phải
lệnh trực tiếp cho cơ cấu.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

from autopark.domain.types import Pose, VehicleConfig


@dataclass(frozen=True)
class TrajectoryPoint:
    pose: Pose
    direction: int      # +1 tiến, -1 lùi
    steer: float        # góc lái danh nghĩa của đoạn sinh ra điểm này (rad)
    s: float            # quãng đường tích lũy từ đầu quỹ đạo (m)
    v: float            # độ lớn tốc độ mục tiêu (m/s)
    segment: int        # chỉ số đoạn cùng chiều


@dataclass(frozen=True)
class TerminalBrake:
    """Chỉ dùng trên tiếp tuyến cuối có vùng hãm được kiểm từ C1."""
    coast_decel: float
    max_lead_m: float


@dataclass
class Trajectory:
    points: list[TrajectoryPoint]
    goal: Pose
    segments: list[tuple[int, int]]   # (chỉ số đầu, chỉ số cuối) của từng đoạn cùng chiều
    source_id: str = "sim_planner"
    t: float = 0.0
    valid: bool = True
    # Dự phòng trả lái trên cung lùi, dùng chung khi bám thử và chạy thật.
    reverse_corner_reserve_m: float = 0.
    # Cung nối có tiếp tuyến thẳng để khởi hành và trả lái ở điểm đổi chiều.
    rolling_turns: bool = False
    terminal_brake: TerminalBrake | None = None

    @property
    def length(self) -> float:
        return self.points[-1].s if self.points else 0.0

    @property
    def n_cusps(self) -> int:
        return max(0, len(self.segments) - 1)

    @property
    def end_pose(self) -> Pose:
        return self.points[-1].pose

    def segment_points(self, i: int) -> list[TrajectoryPoint]:
        a, b = self.segments[i]
        return self.points[a:b + 1]


def reverse_left_approach(start, goal, intent):
    """Đuôi sang trái, mũi quay phải. Không áp dụng cho yêu cầu tiến."""
    if intent not in (None, "reverse", "reverse_entry") or goal is None:
        return False
    dx, dy = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    if dy <= 0. or yaw >= -math.radians(8.):
        return False
    # Đích kéo tay phía trước bên trái cũng cần lùi trái khi vào
    # vuông góc. Dùng cùng cửa sổ hướng với plan_perpendicular.
    # Không suy chiều chặng cuối chỉ từ dấu của khoảng cách dọc.
    perpendicular = abs(yaw + math.pi / 2) <= math.radians(15.) + 1e-9
    return dx <= 0. or intent == "reverse_entry" or (intent is None and perpendicular)


def shape_reverse_bends(path, cfg, reserve, cap):
    """Làm mượt tốc độ trên các cung lùi rộng trước bước kiểm bám đường."""
    pts = path.points
    # Đường từ bộ nối cung tổng quát cũng có thể gồm đúng một cung
    # lùi và tiếp tuyến như đường sinh trực tiếp. Nhận theo hình học.
    if len(path.segments) == 1 and pts[0].direction == -1 and not path.rolling_turns:
        indices = [i for i, pt in enumerate(pts) if abs(pt.steer) >= .0005]
        # Cung dài có thể bắt đầu ngay ở chỗ đứng. Bù tải vẫn chỉ
        # có hiệu lực sau khi C1 xác nhận xe đã lăn đúng chiều.
        # Bộ nối trực tiếp có thể chia cùng một cung bằng đoạn
        # thẳng ngắn. Không bù ở các điểm thẳng nằm giữa hai phần.
        continuous = bool(indices) and indices[-1]-indices[0]+1 == len(indices)
        long_bend = (indices and reserve > 0
                     and pts[indices[-1]].s - pts[indices[0]].s >= reserve + cfg.length
                     and sum(pts[j].s - pts[i].s for i,j in zip(indices,indices[1:])
                             if j > i+1) <= cfg.width/2)
        if (indices and ((continuous and pts[indices[0]].s >= cfg.width / 4) or long_bend)
                and len({round(pts[i].steer, 6) for i in indices}) == 1
                and math.radians(8.) <= abs(pts[indices[0]].steer) <= math.radians(13.)):
            path.rolling_turns = True
            path.reverse_corner_reserve_m = max(reserve, path.reverse_corner_reserve_m)
    for first, last in path.segments:
        if pts[first].direction != -1:
            continue
        # Tách các cung cùng dấu, không mang đà qua điểm trả lái.
        def curved(i):
            return (math.radians(6.) <= abs(pts[i].steer) <= math.radians(13.) + 1e-9
                    and .10 <= pts[i].v < cap)

        i = first + 1
        while i < last:
            if not curved(i):
                i += 1
                continue
            start = i
            while i < last and curved(i) and pts[i].steer * pts[start].steer > 0.:
                i += 1
            # Đoạn tiếp cận đã được tính theo chiều dài tiếp tuyến.
            # Nếu còn đủ đoạn thẳng, không rút lực trước lúc trả lái
            # chỉ vì còn 30 cm. Vẫn giữ nguyên vùng dự phòng dừng.
            tail = pts[last].s - pts[i-1].s
            runout = reserve if tail >= reserve-1e-6 else max(.30, reserve)
            end_s = min(pts[i-1].s, pts[last].s - runout)
            for j in range(start, i):
                before, pt, after = pts[j-1], pts[j], pts[j+1]
                span = max(0., min(.06, end_s - pt.s, pt.s - pts[start-1].s))
                speed = min(.10 + (cap - .10) * span / .06, cap, cfg.max_speed,
                            math.sqrt(before.v**2 + 2*cfg.max_accel*(pt.s-before.s)),
                            math.sqrt(after.v**2 + 2*cfg.max_decel*(after.s-pt.s)))
                if speed > pt.v:
                    pts[j] = replace(pt, v=speed)


def build_trajectory(
    raw: list[tuple[Pose, int, float]],
    goal: Pose,
    cfg: VehicleConfig,
    cruise_speed: float,
    approach_speed: float,
    approach_distance: float = 0.30,
    creep_speed: float = 0.03,
    min_point_gap: float = 1e-4,
    bend_reserve_m: float = 0.,
) -> Trajectory:
    """Từ dãy (tư thế, chiều, góc lái) dựng quỹ đạo có đoạn và hồ sơ tốc độ."""
    if not raw:
        raise ValueError("Đường rỗng")

    cleaned: list[tuple[Pose, int, float]] = []
    for pose, direction, steer in raw:
        if cleaned:
            prev_pose, prev_dir, _ = cleaned[-1]
            if prev_dir == direction and math.hypot(pose.x - prev_pose.x, pose.y - prev_pose.y) < min_point_gap:
                continue
        cleaned.append((pose, direction, steer))

    # Chia đoạn theo chiều; điểm đổi chiều xuất hiện ở cả cuối đoạn trước và đầu đoạn sau.
    segments_pts: list[list[tuple[Pose, int, float]]] = []
    for item in cleaned:
        if not segments_pts:
            segments_pts.append([item])
            continue
        if segments_pts[-1][-1][1] != item[1]:
            cusp_pose = segments_pts[-1][-1][0]
            segments_pts.append([(cusp_pose, item[1], item[2]), item])
        else:
            segments_pts[-1].append(item)
    segments_pts = [seg for seg in segments_pts if len(seg) >= 2]
    if not segments_pts:
        # Xuất phát đã ở đích: một đoạn suy biến gồm hai điểm trùng
        pose, direction, steer = cleaned[0]
        segments_pts = [[(pose, direction, steer), (pose, direction, steer)]]

    points: list[TrajectoryPoint] = []
    segments: list[tuple[int, int]] = []
    s_total = 0.0
    n_seg = len(segments_pts)
    for si, seg in enumerate(segments_pts):
        dists = [0.0]
        for (pa, _, _), (pb, _, _) in zip(seg, seg[1:]):
            dists.append(dists[-1] + math.hypot(pb.x - pa.x, pb.y - pa.y))
        seg_len = dists[-1]
        start_idx = len(points)
        last_segment = si == n_seg - 1
        # Trên xe thật, cắt từ 10 xuống 7 cm/s ở mốc 30 cm giữa
        # cung làm mất đà trước khi bánh kịp trả thẳng. Nếu có đủ
        # tiếp tuyến cuối, bắt đầu giảm tốc từ lúc hết cung. Vẫn
        # chừa quãng hãm và giữ nguyên các giới hạn gia tốc ở dưới.
        ramp = 0.
        approach = approach_distance
        if last_segment and bend_reserve_m > 0.:
            last_bend = next((k for k in range(len(seg)-1, -1, -1)
                              if abs(seg[k][2]) > 1e-6), None)
            if last_bend is not None:
                tail = seg_len - dists[last_bend]
                if tail >= bend_reserve_m - 1e-6:
                    approach = min(approach_distance, tail)
                    ramp = min(approach/3, cfg.width/2)
                else:
                    # Cung tới sát đích không có tiếp tuyến dài để nhả ga.
                    # Hạ dần trước vùng dự phòng, đạt tốc độ tiếp cận muộn
                    # nhất ở biên vùng này. Giữ nguyên giới hạn hãm từng điểm.
                    ramp = min(cfg.width/2, max(0., approach - bend_reserve_m))
        for k, (pose, direction, steer) in enumerate(seg):
            s_from, s_to = dists[k], seg_len - dists[k]
            v = min(cruise_speed,
                    math.sqrt(max(0.0, 2 * cfg.max_accel * s_from)),
                    math.sqrt(max(0.0, 2 * cfg.max_decel * s_to)))
            if last_segment and s_to < approach:
                weight = min(1., (approach - s_to)/ramp) if ramp else 1.
                v = min(v, approach_speed + (1. - weight)*max(0., cruise_speed - approach_speed))
            v = 0.0 if s_to <= 1e-9 else min(cfg.max_speed, max(v, creep_speed))
            points.append(TrajectoryPoint(pose, direction, steer, s_total + dists[k], v, si))
        segments.append((start_idx, len(points) - 1))
        s_total += seg_len
    return Trajectory(points, goal, segments)
