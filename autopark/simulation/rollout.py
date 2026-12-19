"""Chạy kín vòng ngoại tuyến: quỹ đạo + bộ bám đường + xe mô phỏng, dùng cho xem trước và kiểm thử."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from autopark.control.tracker import TrackerOutput, TrackerParams, TrajectoryTracker
from autopark.domain.computation import ComputationControl, checkpoint, computation_scope
from autopark.domain.types import Pose, Scenario, VehicleConfig, VehicleState, wrap_angle
from autopark.geometry.footprint import CollisionResult
from autopark.planning.maneuver import runtime_problem
from autopark.planning.trajectory import Trajectory
from autopark.simulation.world import SimWorld


class _RolloutWorld(SimWorld):
    """Giữ cận dưới khoảng hở giữa hai lần kiểm đa giác trên bản đồ cố định."""

    def __init__(self, scenario, cfg, dt, seed=None):
        # Danh sách riêng cho lượt kiểm, từng Obstacle và Bounds đã bất biến.
        super().__init__(replace(scenario, obstacles=list(scenario.obstacles)), cfg, dt, seed)
        front = max(cfg.rear_overhang, cfg.wheelbase + cfg.front_overhang)
        self._radius = math.hypot(front, cfg.width / 2)

    def _check_step(self, before: Pose, after: Pose) -> CollisionResult:
        checkpoint()
        # Mỗi góc thân xe dịch tối đa d + R*theta. Phần nới của swept_polygon
        # không quá (d + R*theta)/2 vì theta thuộc [0, pi]. Khoảng cách
        # từ bước trước đã xét cả mép bản đồ. Chỉ dùng cận để chứng minh
        # toàn bộ bước mới còn trống, không dùng nó để kết luận có va chạm.
        d = before.distance_to(after)
        angle = abs(before.heading_error_to(after))
        remaining = self.last_collision.min_clearance - 1.5 * (d + self._radius * angle)
        if remaining > 1e-9 and math.isfinite(remaining):
            return CollisionResult(False, min_clearance=remaining)
        return super()._check_step(before, after)


@dataclass
class RunReport:
    completed: bool
    collided: bool
    sim_time: float
    distance: float
    final_state: VehicleState
    position_error: float      # m tới đích
    heading_error: float       # rad
    collision: CollisionResult | None = None
    reason: str = ""
    path_finished: bool = False   # reached path end; distinct from meeting goal tolerances

    def describe(self) -> str:
        if self.collided and self.collision is not None:
            return f"Va chạm: {self.collision.describe()}"
        if not self.completed:
            return self.reason or "Chưa hoàn tất"
        return (f"Đỗ xong sau {self.sim_time:.1f} s, đi {self.distance * 100:.0f} cm; "
                f"sai số {self.position_error * 100:.1f} cm / {math.degrees(self.heading_error):+.1f}°")


@dataclass
class RolloutResult:
    states: list[VehicleState] = field(default_factory=list)      # mẫu ở nhịp điều khiển
    outputs: list[TrackerOutput] = field(default_factory=list)
    report: RunReport | None = None


def pose_error(state: VehicleState, goal: Pose) -> tuple[float, float]:
    return (math.hypot(state.pose.x - goal.x, state.pose.y - goal.y),
            wrap_angle(state.pose.yaw - goal.yaw))


def _rollout(scenario: Scenario, cfg: VehicleConfig, trajectory: Trajectory,
            tracker_params: TrackerParams | None = None, dt: float = 0.005,
            control_every: int = 4, max_time: float = 120.0) -> RolloutResult:
    world = _RolloutWorld(scenario, cfg, dt)
    tracker = TrajectoryTracker(trajectory, cfg, tracker_params)
    result = RolloutResult()
    target_speed = target_steer = 0.0
    completed = collided = False
    collision = None
    reason = ""
    stopping = False
    while True:
        if not stopping:
            problem = runtime_problem(scenario, cfg, world.state, world.distance, dt)
            if problem:
                stopping = True
                reason = problem[1]
        if stopping:
            target_speed = 0.0
        elif world.step_count % control_every == 0:
            checkpoint()
            out = tracker.update(world.state)
            target_speed, target_steer = out.target_speed, out.target_steer
            result.states.append(world.state)
            result.outputs.append(out)
            if out.phase == "CUSP_POSE_ERROR":
                stopping = True
                target_speed = 0.0
                reason = "Sai tư thế tại điểm đổi chiều; không được chạy đoạn kế"
            if out.done and abs(world.state.speed) < 1e-3:
                completed = True
                break
        step = world.step(target_speed, target_steer)
        if step.stopped_by_collision:
            collided = True
            collision = step.collision
            result.states.append(world.state)
            break
        if stopping and world.state.speed == 0.0:
            result.states.append(world.state)
            break
        if world.time >= max_time:
            reason = f"Quá {max_time:.0f} s mô phỏng mà chưa tới đích"
            break
    pe, he = pose_error(world.state, trajectory.goal)
    path_finished = completed
    if completed and (pe > scenario.goal.tolerance_xy or abs(he) > scenario.goal.tolerance_yaw):
        completed = False
        reason = f"Xe dừng ngoài dung sai: {pe * 100:.1f} cm / {math.degrees(he):+.1f}°"
    result.report = RunReport(completed, collided, world.time, world.distance, world.state, pe, he,
                              collision, reason, path_finished)
    checkpoint()
    return result


def rollout(scenario: Scenario, cfg: VehicleConfig, trajectory: Trajectory,
            tracker_params: TrackerParams | None = None, dt: float = 0.005,
            control_every: int = 4, max_time: float = 120.0, *,
            control: ComputationControl | None = None) -> RolloutResult:
    """Run offline; interruption raises so a partial rollout cannot be accepted."""
    with computation_scope(control):
        return _rollout(scenario, cfg, trajectory, tracker_params, dt, control_every, max_time)
