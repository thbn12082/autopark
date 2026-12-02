"""Chốt dừng theo 4 × VL53L1X trong lúc chạy (thêm 30/11/2026): vật thấp sát xe mà LiDAR (mặt quét 16 cm) không thấy.

```
telemetry tof_m (trước, sau, trái, phải) + hướng chạy + quãng còn lại của đoạn
└── xe đang tiến: xét cảm biến trước; đang lùi: cảm biến sau
    └── vật gần hơn max(quãng còn lại, quãng phanh) + lề → dừng (TOF_OBSTACLE)
Nếu tốc độ đo cho thấy xe còn lăn ngược hướng lệnh (đổi chiều/chưa dừng hẳn), kiểm cả hướng lăn
thật theo quãng phanh: lệnh lùi mới không làm mất chốt vật cản phía xe đang tiến, và ngược lại.
```

Chỉ dừng khi vật nằm trong quãng xe SẮP đi: lùi vào ô có tường cuối ô, xe dừng đúng kế hoạch trước tường thì không bị
dừng nhầm. Quãng phanh = tốc độ × trễ + tốc độ² / (2 × giảm tốc), để vật hiện ra muộn vẫn được tính.

Số đo không hợp lệ (ngoài tầm ≈ 1,3 m, lỗi đọc) KHÔNG làm dừng: VL53L1X báo không hợp lệ cả khi trước mặt trống, dừng
theo đó thì không chạy được. Phát hiện vật cản chính vẫn là LiDAR và bản đồ; chốt này chỉ thêm lớp cho vật thấp. Hai cảm
biến bên (trái, phải) chưa dùng để dừng: lúc vào ô, thành ô sát hai bên là bình thường.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

FRONT, REAR, LEFT, RIGHT = 0, 1, 2, 3
NAMES = ("trước", "sau", "trái", "phải")


@dataclass(frozen=True)
class TofGuardConfig:
    margin_m: float = 0.03            # lề an toàn cộng thêm (ĐỀ XUẤT)
    decel_mps2: float = 0.6           # giảm tốc giả định để tính quãng phanh (thận trọng hơn 1,5 của bo)
    latency_s: float = 0.15           # trễ từ lúc đo tới lúc bo bắt đầu giảm tốc
    moving_mps: float = 0.01          # dưới mức này coi như đứng yên (không xét hướng theo số đo)

    def __post_init__(self):
        for name in ("margin_m", "decel_mps2", "latency_s", "moving_mps"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0 or (name == "decel_mps2" and value == 0):
                raise ValueError(f"{name} phải hữu hạn, ≥ 0 (giảm tốc > 0)")


@dataclass(frozen=True)
class TofDanger:
    sensor: int
    distance_m: float
    limit_m: float

    def describe(self) -> str:
        return (f"VL53L1X {NAMES[self.sensor]} thấy vật cách {self.distance_m * 100:.0f} cm, trong quãng xe sắp đi "
                f"({self.limit_m * 100:.0f} cm)")


def travel_direction(target_speed: float, measured_speed: float | None, cfg: TofGuardConfig) -> int:
    """+1 tiến, −1 lùi, 0 đứng yên. Ưu tiên lệnh của bộ bám; lệnh 0 (dừng ở điểm đổi chiều) thì theo số đo."""
    if abs(target_speed) > 1e-3:
        return 1 if target_speed > 0 else -1
    if measured_speed is not None and abs(measured_speed) > cfg.moving_mps:
        return 1 if measured_speed > 0 else -1
    return 0


def stopping_distance(speed: float, cfg: TofGuardConfig) -> float:
    v = abs(speed)
    return v * cfg.latency_s + v * v / (2.0 * cfg.decel_mps2)


def tof_danger(tof_m, target_speed: float, measured_speed: float | None, distance_to_end: float,
               cfg: TofGuardConfig = TofGuardConfig()) -> TofDanger | None:
    """`tof_m`: 4 khoảng cách (m) hoặc None theo thứ tự trước, sau, trái, phải (`VehicleTelemetry.tof_m`)."""
    direction = travel_direction(target_speed, measured_speed, cfg)
    if direction == 0 or not tof_m or len(tof_m) < 2:
        return None
    def check(travel: int, limit: float) -> TofDanger | None:
        sensor = FRONT if travel > 0 else REAR
        distance = tof_m[sensor]
        if distance is None or not math.isfinite(distance):
            return None
        return TofDanger(sensor, distance, limit) if distance < limit else None

    measured = measured_speed if measured_speed is not None and math.isfinite(measured_speed) else 0.0
    actual_direction = travel_direction(0.0, measured, cfg)
    # Hướng lăn thật càng quan trọng khi ngược lệnh (ví dụ trễ bánh tại điểm đổi chiều).
    if actual_direction != 0 and actual_direction != direction:
        danger = check(actual_direction, stopping_distance(measured, cfg) + cfg.margin_m)
        if danger is not None:
            return danger
    # Tính thận trọng cho phần sắp chạy: khung tốc độ đo có thể còn thấp vì trễ cơ cấu.
    target = abs(target_speed) if math.isfinite(target_speed) else 0.0
    speed = max(target, abs(measured) if actual_direction in (0, direction) else 0.0)
    remaining = max(0.0, distance_to_end) if math.isfinite(distance_to_end) else 0.0
    limit = max(remaining, stopping_distance(speed, cfg)) + cfg.margin_m
    return check(direction, limit)
