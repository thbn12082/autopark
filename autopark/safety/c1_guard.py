"""Chặn vật mới trên cung tiến hoặc lùi dù bản đồ tham chiếu vẫn cố định."""

import math

from dataclasses import dataclass

import numpy as np

SWEEP_STEP_M = .01


@dataclass(frozen=True)
class Corridor:
    latency_s: float
    decel_mps2: float
    margin_m: float = .03
    side_margin_m: float = .01
    corner_lookahead_m: float = .10
    moving_mps: float = .01

    def __post_init__(self):
        if (not math.isfinite(self.latency_s) or self.latency_s < 0 or
                not math.isfinite(self.decel_mps2) or self.decel_mps2 <= 0):
            raise ValueError("Thời gian trễ hoặc giảm tốc không hợp lệ")


@dataclass(frozen=True)
class Body:
    """Hộp thân xe trong hệ xe: x ∈ [x_min, x_max], |y| ≤ half_width; `wheelbase` để đổi góc lái ra độ cong."""
    x_min: float
    x_max: float
    half_width: float
    wheelbase: float

    @classmethod
    def from_vehicle(cls, cfg) -> "Body":
        return cls(-cfg.rear_overhang, cfg.wheelbase + cfg.front_overhang, cfg.width / 2.0, cfg.wheelbase)


def travel_direction(target_speed: float, measured_speed: float | None, cfg: Corridor) -> int:
    """+1 tiến, −1 lùi, 0 đứng yên. Ưu tiên lệnh của bộ bám; lệnh 0 (dừng ở điểm đổi chiều) thì theo số đo."""
    if abs(target_speed) > 1e-3:
        return 1 if target_speed > 0 else -1
    if measured_speed is not None and abs(measured_speed) > cfg.moving_mps:
        return 1 if measured_speed > 0 else -1
    return 0


def stopping_distance(speed: float, cfg: Corridor) -> float:
    v = abs(speed)
    return v * cfg.latency_s + v * v / (2.0 * cfg.decel_mps2)


def _arc_pose(sigma: float, kappa: float) -> tuple[float, float, float]:
    """Tư thế tâm trục sau sau quãng có dấu `sigma` trên cung độ cong `kappa`, xuất phát từ gốc hệ xe."""
    if abs(kappa) < 1e-9:
        return sigma, 0.0, 0.0
    th = kappa * sigma
    return math.sin(th) / kappa, (1.0 - math.cos(th)) / kappa, th


def swept_contains(px: float, py: float, travel: int, horizon: float, kappas, body: Body,
                   side_margin: float) -> bool:
    """Điểm (px, py) hệ xe hiện tại có nằm trong thân xe (nới hai bên) ở một vị trí nào đó trên quãng `horizon`
    theo hướng `travel` với một trong các độ cong `kappas` không."""
    half = body.half_width + side_margin
    n = max(1, math.ceil(horizon / SWEEP_STEP_M))
    for kappa in kappas:
        for i in range(n + 1):
            x, y, th = _arc_pose(travel * horizon * i / n, kappa)
            dx, dy = px - x, py - y
            c, s = math.cos(th), math.sin(th)
            lx, ly = c * dx + s * dy, -s * dx + c * dy
            if body.x_min <= lx <= body.x_max and abs(ly) <= half:
                return True
    return False


def blocked_by_c1(scan, mount, body: Body, out, observed, *, latency_s, decel_mps2):
    """Xét điểm trong hệ xe tại thời điểm quét, không phụ thuộc tọa độ phòng."""
    cfg = Corridor(latency_s=latency_s, decel_mps2=decel_mps2)
    if scan is None or not getattr(getattr(scan, "stamp", None), "valid", True):
        return True
    if not all(math.isfinite(v) for v in (out.target_speed, observed.speed, out.target_steer,
                                          observed.steer, out.distance_to_end)):
        return True
    travel = travel_direction(out.target_speed, observed.speed, cfg)
    if not travel:
        return False
    ox, oy, yaw = mount.as_tuple()
    ranges = np.asarray(scan.ranges_m, dtype=float)
    angles = np.asarray(scan.angles_rad, dtype=float) + yaw
    if ranges.shape != angles.shape or ranges.ndim != 1:
        return True
    good = np.isfinite(ranges) & np.isfinite(angles) & (ranges > 0)
    if not np.any(good):
        return True
    # Không suy đường trống khi mất cả dải quét theo hướng di chuyển.
    ranges, angles = ranges[good], angles[good]
    directions = {travel}
    if abs(observed.speed) > cfg.moving_mps:
        directions.add(1 if observed.speed > 0 else -1)
    cosines = np.cos(angles)
    if any(not np.any(direction * cosines >= math.cos(math.radians(15))) for direction in directions):
        return True
    speed = max(abs(out.target_speed), abs(observed.speed))
    brake = stopping_distance(speed, cfg)
    horizon = max(brake, min(out.distance_to_end, brake + cfg.corner_lookahead_m)) + cfg.margin_m
    radius = math.hypot(max(abs(body.x_min), body.x_max), body.half_width + cfg.side_margin_m)
    near = ranges <= math.hypot(ox, oy) + radius + horizon
    x = ox + ranges[near] * cosines[near]
    y = oy + ranges[near] * np.sin(angles[near])
    outside = (x < body.x_min) | (x > body.x_max) | (np.abs(y) > body.half_width)
    steers = {observed.steer, out.target_steer, (observed.steer + out.target_steer) / 2}
    kappas = tuple(math.tan(s) / body.wheelbase for s in steers)
    return any(swept_contains(float(px), float(py), direction, horizon, kappas, body, cfg.side_margin_m)
               for direction in directions for px, py in zip(x[outside], y[outside]))
