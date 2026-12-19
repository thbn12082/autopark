"""Chặn vật mới trên cung tiến hoặc lùi dù bản đồ tham chiếu vẫn cố định."""

import math

from dataclasses import dataclass

import numpy as np

try:
    from autopark.geometry import _kernels
except ImportError:
    _kernels = None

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


@dataclass(frozen=True)
class CorridorIssue:
    code: str
    message: str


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


def corridor_distances(speed: float, remaining: float, cfg: Corridor) -> tuple[float, float]:
    """Cùng quãng hãm và tầm nhìn trước cho lập đường và kiểm từng vòng C1."""
    brake = stopping_distance(speed, cfg)
    horizon = max(brake, min(remaining, brake + cfg.corner_lookahead_m))
    return brake + cfg.margin_m, horizon + cfg.margin_m


def arc_pose(sigma: float, kappa: float) -> tuple[float, float, float]:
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
            x, y, th = arc_pose(travel * horizon * i / n, kappa)
            dx, dy = px - x, py - y
            c, s = math.cos(th), math.sin(th)
            lx, ly = c * dx + s * dy, -s * dx + c * dy
            if body.x_min <= lx <= body.x_max and abs(ly) <= half:
                return True
    return False


def check_c1_corridor(scan, mount, body: Body, out, observed, *, latency_s, decel_mps2,
                      neutral_feedback=False) -> CorridorIssue | None:
    """Xét điểm trong hệ xe tại thời điểm quét, không phụ thuộc tọa độ phòng."""
    cfg = Corridor(latency_s=latency_s, decel_mps2=decel_mps2)
    if scan is None or not getattr(getattr(scan, "stamp", None), "valid", True):
        return CorridorIssue("C1_SCAN_INVALID", "C1: thiếu vòng quét hợp lệ")
    if not all(math.isfinite(v) for v in (out.target_speed, observed.speed, out.target_steer,
                                          observed.steer, out.distance_to_end)):
        return CorridorIssue("C1_MOTION_INVALID", "C1: thiếu tốc độ, góc lái hoặc chiều dài chặng hợp lệ")
    travel = travel_direction(out.target_speed, observed.speed, cfg)
    if not travel:
        return None
    ox, oy, yaw = mount.as_tuple()
    ranges = np.asarray(scan.ranges_m, dtype=float)
    angles = np.asarray(scan.angles_rad, dtype=float) + yaw
    if ranges.shape != angles.shape or ranges.ndim != 1:
        return CorridorIssue("C1_SCAN_INVALID", "C1: vòng quét sai kích thước")
    good = np.isfinite(ranges) & np.isfinite(angles) & (ranges > 0)
    if not np.any(good):
        return CorridorIssue("C1_SCAN_INVALID", "C1: vòng quét không có tia hợp lệ")
    # Không suy đường trống khi mất cả dải quét theo hướng di chuyển.
    ranges, angles = ranges[good], angles[good]
    directions = {travel}
    if abs(observed.speed) > cfg.moving_mps:
        directions.add(1 if observed.speed > 0 else -1)
    cosines = np.cos(angles)
    for direction in sorted(directions):
        if not np.any(direction * cosines >= math.cos(math.radians(15))):
            side = "trước mũi" if direction > 0 else "sau đuôi"
            return CorridorIssue("C1_SCAN_COVERAGE", f"C1: thiếu tia đo {side} xe")
    horizons = {}
    braking = {}
    for direction in directions:
        speed = max(abs(out.target_speed), abs(observed.speed))
        if neutral_feedback and direction * out.target_speed < 0:
            # Đã về ga 0. Ở chiều cũ xe chỉ còn trôi với tốc độ C1 đo được.
            speed = abs(observed.speed)
        braking[direction], horizons[direction] = corridor_distances(speed, out.distance_to_end, cfg)
    radius = math.hypot(max(abs(body.x_min), body.x_max), body.half_width + cfg.side_margin_m)
    near = ranges <= math.hypot(ox, oy) + radius + max(horizons.values())
    x = ox + ranges[near] * cosines[near]
    y = oy + ranges[near] * np.sin(angles[near])
    outside = (x < body.x_min) | (x > body.x_max) | (np.abs(y) > body.half_width)
    x, y = x[outside], y[outside]
    steers = {observed.steer, out.target_steer, (observed.steer + out.target_steer) / 2}
    kappas = tuple(math.tan(s) / body.wheelbase for s in steers)
    for direction, horizon in horizons.items():
        if _kernels is not None:
            first = _kernels.hit(x, y, direction, horizon, kappas, body.x_min, body.x_max,
                                 body.half_width + cfg.side_margin_m, max(1, math.ceil(horizon / SWEEP_STEP_M)))
        else:
            first = next((i for i, (px, py) in enumerate(zip(x, y))
                          if swept_contains(float(px), float(py), direction, horizon, kappas,
                                            body, cfg.side_margin_m)), -1)
        if first >= 0:
            px, py = x[first], y[first]
            leg = "tiến" if direction > 0 else "lùi"
            point = f"x={px * 100:+.1f}, y={py * 100:+.1f} cm từ tâm trục sau"
            if swept_contains(float(px), float(py), direction, braking[direction], kappas, body, cfg.side_margin_m):
                return CorridorIssue("C1_OBSTACLE", f"C1: vật cản trong vùng dừng khi {leg} ({point})")
            # Báo điểm chặn đầu tiên để trả lệnh dừng ngay khi gặp cản.
            return CorridorIssue("C1_LOOKAHEAD", f"C1: vật cản trong hành lang nhìn trước khi {leg} ({point})")
    return None


def blocked_by_c1(scan, mount, body: Body, out, observed, *, latency_s, decel_mps2, neutral_feedback=False):
    return check_c1_corridor(scan, mount, body, out, observed, latency_s=latency_s, decel_mps2=decel_mps2,
                             neutral_feedback=neutral_feedback) is not None
