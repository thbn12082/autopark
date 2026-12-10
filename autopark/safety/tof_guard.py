"""Chốt dừng theo 4 × VL53L1X trong lúc chạy (thêm 30/11/2026): vật thấp sát xe mà LiDAR (mặt quét 16 cm) không thấy.

```
telemetry tof_m (theo tof_mm[0..3]) + hướng chạy + quãng còn lại của đoạn + góc lái
├── không có tệp gá (hoặc axial_swept=False): cảm biến THẲNG TRỤC (giữa mũi nhìn trước, giữa đuôi nhìn sau)
│   └── vật gần hơn max(quãng còn lại, quãng phanh) + lề → dừng (TOF_OBSTACLE)
├── có tệp gá (mặc định từ 04/12/2026): cảm biến thẳng trục cũng xét theo vùng thân xe quét như cảm biến góc
├── có bản đồ (`expected`): số đo khớp thành đã biết chỉ thu ngắn tầm xét về quãng phanh + lề; không bỏ chốt dừng gần
└── cảm biến GÓC / CHÉO quay về phía xe đang đi (03/12/2026, configs/tof_mounts_v1.json: hai góc đuôi)
    └── điểm đo (rải trên cả chùm 27°) nằm trong vùng thân xe sắp quét qua → dừng (TOF_OBSTACLE)
Nếu tốc độ đo cho thấy xe còn lăn ngược hướng lệnh (đổi chiều/chưa dừng hẳn), kiểm cả hướng lăn
thật theo quãng phanh: lệnh lùi mới không làm mất chốt vật cản phía xe đang tiến, và ngược lại.
```

Cảm biến thẳng trục chỉ dừng khi vật nằm trong quãng xe SẮP đi: lùi vào ô có tường cuối ô, xe dừng đúng kế hoạch trước
tường thì không bị dừng nhầm. Quãng phanh = tốc độ × trễ + tốc độ² / (2 × giảm tốc), để vật hiện ra muộn vẫn được tính.

Cảm biến góc (03/12/2026). VL53L1X chỉ báo MỘT khoảng cách cho cả chùm, không biết vật ở hướng nào trong chùm, nên
điểm đo được rải trên cung tròn bán kính bằng số đo trong cả góc nhìn (thận trọng: điểm nào rơi vào vùng quét cũng
dừng). Vùng quét = thân xe (nới hai bên `side_margin_m`) trượt theo cung tròn của góc lái hiện tại (cả góc lái lệnh
lẫn góc lái đo, và góc giữa) trong quãng `min(max(quãng còn lại, quãng phanh), quãng phanh + corner_lookahead_m) +
lề`. Quãng nhìn trước ngắn vì góc lái còn đổi dọc đoạn: cung tròn chỉ đúng ở gần. Thành ô hai bên nằm ngoài vùng thân
xe đi thẳng nên không làm dừng; khi đánh lái, góc xe quét ra phía nào thì vật ở phía đó mới làm dừng. Cảm biến chéo
chỉ được xét khi quay về phía xe đang đi (thành phần dọc trục cùng dấu hướng chạy); cảm biến hông nhìn ngang 90° của
bản gá cũ (tof_mounts_v0.json) vì vậy vẫn không dùng để dừng, như trước.

Số đo không hợp lệ (ngoài tầm ≈ 1,3 m, lỗi đọc) KHÔNG làm dừng: VL53L1X báo không hợp lệ cả khi trước mặt trống, dừng
theo đó thì không chạy được. Với cảm biến góc, số đo ngoài [min_range_m, max_range_m) của tệp gá cũng bị bỏ. Phát hiện
vật cản chính vẫn là LiDAR và bản đồ; chốt này chỉ thêm lớp cho vật thấp.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from pathlib import Path

FRONT, REAR, LEFT, RIGHT = 0, 1, 2, 3
# Tên theo kiểu gá mặc định (configs/tof_mounts_v1.json, 03/12/2026): #3, #4 đã dời từ hai hông ra hai góc đuôi.
NAMES = ("trước", "sau", "góc sau trái", "góc sau phải")
DEFAULT_LAYOUT_PATH = Path(__file__).resolve().parents[2] / "configs" / "tof_mounts_v1.json"
SENSOR_LABELS = {"tof_front": "trước", "tof_rear": "sau", "tof_left": "trái", "tof_right": "phải",
                 "tof_rear_left": "góc sau trái", "tof_rear_right": "góc sau phải",
                 "tof_front_left": "góc trước trái", "tof_front_right": "góc trước phải"}

AXIAL_OFFSET_M = 0.01          # cách trục dọc xe dưới mức này và
AXIAL_YAW_RAD = math.radians(5)  # lệch hướng 0°/180° dưới mức này → cảm biến thẳng trục
FACING_MIN = 0.2               # cos(góc giữa hướng nhìn và hướng chạy) tối thiểu để cảm biến chéo được xét
CONE_SAMPLES = 7               # số hướng rải trong chùm
SWEEP_STEP_M = 0.01            # bước trượt thân xe dọc cung


@dataclass(frozen=True)
class TofGuardConfig:
    margin_m: float = 0.03            # lề an toàn cộng thêm (ĐỀ XUẤT)
    decel_mps2: float = 0.6           # giảm tốc giả định để tính quãng phanh (thận trọng hơn 1,5 của bo)
    latency_s: float = 0.15           # trễ từ lúc đo tới lúc bo bắt đầu giảm tốc
    moving_mps: float = 0.01          # dưới mức này coi như đứng yên (không xét hướng theo số đo)
    side_margin_m: float = 0.01       # nới thân xe hai bên khi xét cảm biến góc (ĐỀ XUẤT; lớn hơn thì ô chật dừng nhầm)
    corner_lookahead_m: float = 0.10  # cảm biến góc nhìn trước thêm chừng này ngoài quãng phanh (ĐỀ XUẤT)
    # 04/12/2026: cảm biến thẳng trục (giữa mũi/đuôi) cũng xét theo vùng thân xe quét khi có tệp gá. Mô phỏng
    # evaluation/tof_layout_bench.py cho thấy quy tắc cũ (coi như xe đi thẳng hết quãng còn lại) làm xe dừng nhầm vì
    # thành sa bàn ở 3/4 kịch bản: lúc cua, tường mà xe sắp rẽ tránh vẫn nằm trong chùm cảm biến giữa mũi.
    axial_swept: bool = True
    # Phần chùm (tỉ lệ nửa góc nhìn) dùng để rải điểm đo: 1 = cả chùm (thận trọng nhất), 0 = chỉ tia giữa.
    cone_fraction: float = 1.0
    # Cảm biến thẳng trục xét vùng quét tới hết quãng còn lại (như quy tắc cũ) thay vì quãng ngắn của cảm biến góc:
    # vật ở góc đầu/đuôi chỉ lọt chùm 27° của cảm biến giữa khi còn xa (≈ 0,33 m), quãng ngắn thì bỏ lỡ.
    axial_long_horizon: bool = True
    # Khớp bản đồ chỉ loại cảnh báo ở xa, nơi cung lái hiện tại chưa phải đường tương lai.
    # Trong quãng phanh + lề, số đo vẫn chặn dù vật đã có trên bản đồ.
    map_tolerance_m: float = 0.03

    def __post_init__(self):
        for name in ("margin_m", "decel_mps2", "latency_s", "moving_mps", "side_margin_m", "corner_lookahead_m",
                     "map_tolerance_m"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0 or (name == "decel_mps2" and value == 0):
                raise ValueError(f"{name} phải hữu hạn, ≥ 0 (giảm tốc > 0)")
        if not (math.isfinite(self.cone_fraction) and 0.0 <= self.cone_fraction <= 1.0):
            raise ValueError("cone_fraction phải trong [0, 1]")


@dataclass(frozen=True)
class TofMount:
    """Một VL53L1X trong HỆ XE (gốc tâm trục sau, x tiến, y trái, yaw ngược chiều kim đồng hồ, rad)."""
    index: int
    name: str
    x: float
    y: float
    yaw: float
    fov: float
    min_range: float
    max_range: float

    @property
    def axial(self) -> bool:
        c = math.cos(self.yaw)
        return abs(self.y) < AXIAL_OFFSET_M and abs(abs(c) - 1.0) < 1.0 - math.cos(AXIAL_YAW_RAD)

    def faces(self, travel: int) -> bool:
        return math.cos(self.yaw) * travel > FACING_MIN


@dataclass(frozen=True)
class TofLayout:
    mounts: tuple[TofMount, ...]
    source: str | None = None

    def names(self) -> tuple[str, ...]:
        by_index = {m.index: m.name for m in self.mounts}
        return tuple(by_index.get(k, NAMES[k]) for k in range(len(NAMES)))

    @classmethod
    def load(cls, path=DEFAULT_LAYOUT_PATH) -> "TofLayout":
        from autopark.fusion.layers import TofMountConfig
        cfg = TofMountConfig.load(path)
        return cls(tuple(TofMount(s.index, SENSOR_LABELS.get(s.sensor_id, s.sensor_id), s.mount.x, s.mount.y,
                                  s.mount.yaw, math.radians(s.mount.fov_deg), s.min_range_m, s.max_range_m)
                         for s in cfg.sensors), str(path))


@lru_cache(maxsize=8)
def load_layout(path: str | None = None) -> TofLayout:
    """Nạp (có nhớ) tệp gá; None = configs/tof_mounts_v1.json. Lỗi tệp → OSError/ValueError cho người gọi."""
    return TofLayout.load(Path(path) if path else DEFAULT_LAYOUT_PATH)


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
class TofDanger:
    sensor: int
    distance_m: float
    limit_m: float
    name: str = ""
    swept: bool = False               # True: cảm biến góc, điểm đo nằm trong vùng thân xe sắp quét

    def describe(self) -> str:
        name = self.name or (NAMES[self.sensor] if 0 <= self.sensor < len(NAMES) else f"#{self.sensor + 1}")
        if self.swept:
            return (f"VL53L1X {name} thấy vật cách {self.distance_m * 100:.0f} cm, nằm trong vùng thân xe sắp quét "
                    f"qua ({self.limit_m * 100:.0f} cm tới)")
        return (f"VL53L1X {name} thấy vật cách {self.distance_m * 100:.0f} cm, trong quãng xe sắp đi "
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


RANGE_RAYS = 9                 # số tia rải trong chùm khi tính khoảng cách mong đợi từ bản đồ


def expected_ranges(layout: TofLayout, pose, segments) -> list[float]:
    """Khoảng cách mỗi VL53L1X sẽ đo nếu chỉ có thành/vật trong `segments` (đoạn (N, 4) hệ bản đồ, ví dụ
    `lidar.synthetic.scenario_segments`), xe ở `pose` (tâm trục sau). Gần nhất trong chùm; không chạm trong tầm → inf."""
    from autopark.lidar.synthetic import raycast
    n = max(m.index for m in layout.mounts) + 1
    out = [math.inf] * n
    c, s = math.cos(pose.yaw), math.sin(pose.yaw)
    for m in layout.mounts:
        x, y = pose.x + c * m.x - s * m.y, pose.y + s * m.x + c * m.y
        _, r = raycast((x, y, pose.yaw + m.yaw), segments, beams=RANGE_RAYS, fov_rad=m.fov, max_range_m=m.max_range,
                       min_range_m=m.min_range)
        finite = r[r == r]
        out[m.index] = float(finite.min()) if len(finite) else math.inf
    return out


def _cone_points(mount: TofMount, distance: float, fraction: float = 1.0):
    for k in range(CONE_SAMPLES):
        a = mount.yaw + fraction * mount.fov * (k / (CONE_SAMPLES - 1) - 0.5)
        yield mount.x + distance * math.cos(a), mount.y + distance * math.sin(a)


def _kappas(steers, body: Body) -> tuple[float, ...]:
    values = [s for s in steers if s is not None and math.isfinite(s)] or [0.0]
    lo, hi = min(values), max(values)
    picked = sorted({lo, hi, 0.5 * (lo + hi)})
    return tuple(math.tan(s) / body.wheelbase for s in picked)


def tof_danger(tof_m, target_speed: float, measured_speed: float | None, distance_to_end: float,
               cfg: TofGuardConfig = TofGuardConfig(), *, layout: TofLayout | None = None,
               body: Body | None = None, steers=(), expected=None) -> TofDanger | None:
    """`tof_m`: khoảng cách (m) hoặc None theo thứ tự logic trước/sau/trái/phải (`VehicleTelemetry.tof_m`).
    Với bo thật, SerialVehicleIO đã áp dụng configs/tof_channels.json; không truyền mảng raw trên dây vào đây.

    Không có `layout`/`body`: chỉ cảm biến #1 (trước) và #2 (sau) theo quãng còn lại, như bản 30/11/2026. Có cả hai:
    mọi cảm biến của tệp gá, cảm biến thẳng trục theo quãng còn lại, cảm biến góc theo vùng thân xe quét
    (`steers`: các góc lái, rad, để dựng cung; thường là góc lái lệnh và góc lái đo).

    `expected` (tùy chọn, 04/12/2026): khoảng cách mỗi cảm biến SẼ đo được nếu chỉ có thành/vật trên bản đồ (None: không
    biết). Số đo khớp bản đồ chỉ rút tầm xét về quãng phanh + lề; không được bỏ vật trong vùng dừng bắt buộc."""
    direction = travel_direction(target_speed, measured_speed, cfg)
    if direction == 0 or not tof_m or len(tof_m) < 2:
        return None
    if layout is not None and body is not None:
        mounts = [m for m in layout.mounts if m.index < len(tof_m)]
    else:
        mounts = [TofMount(FRONT, NAMES[FRONT], 0.0, 0.0, 0.0, 0.0, 0.0, math.inf),
                  TofMount(REAR, NAMES[REAR], 0.0, 0.0, math.pi, 0.0, 0.0, math.inf)]
    kappas = _kappas(steers, body) if body is not None else ()

    def check(travel: int, limit: float, horizon: float, brake_limit: float) -> TofDanger | None:
        for m in mounts:
            if not m.faces(travel):
                continue
            distance = tof_m[m.index]
            if distance is None or not math.isfinite(distance):
                continue
            known = expected[m.index] if expected is not None and m.index < len(expected) else None
            known_match = known is not None and math.isfinite(known) and distance >= known - cfg.map_tolerance_m
            if body is None or (m.axial and not cfg.axial_swept):
                effective_limit = min(limit, brake_limit) if known_match else limit
                if distance < effective_limit:
                    return TofDanger(m.index, distance, effective_limit, m.name)
                continue
            if m.axial and distance < m.min_range:
                return TofDanger(m.index, distance, horizon, m.name)   # vật sát mũi/đuôi dưới tầm tin cậy: dừng như cũ
            if not m.min_range <= distance < m.max_range:
                continue
            reach = limit if (m.axial and cfg.axial_long_horizon) else horizon
            if known_match:
                reach = min(reach, brake_limit)
            if any(swept_contains(px, py, travel, reach, kappas, body, cfg.side_margin_m)
                   for px, py in _cone_points(m, distance, cfg.cone_fraction)):
                return TofDanger(m.index, distance, reach, m.name, swept=True)
        return None

    measured = measured_speed if measured_speed is not None and math.isfinite(measured_speed) else 0.0
    actual_direction = travel_direction(0.0, measured, cfg)
    # Hướng lăn thật càng quan trọng khi ngược lệnh (ví dụ trễ bánh tại điểm đổi chiều).
    if actual_direction != 0 and actual_direction != direction:
        stop = stopping_distance(measured, cfg) + cfg.margin_m
        danger = check(actual_direction, stop, stop, stop)
        if danger is not None:
            return danger
    # Tính thận trọng cho phần sắp chạy: khung tốc độ đo có thể còn thấp vì trễ cơ cấu.
    target = abs(target_speed) if math.isfinite(target_speed) else 0.0
    speed = max(target, abs(measured) if actual_direction in (0, direction) else 0.0)
    remaining = max(0.0, distance_to_end) if math.isfinite(distance_to_end) else 0.0
    stop = stopping_distance(speed, cfg)
    limit = max(remaining, stop) + cfg.margin_m
    horizon = min(max(remaining, stop), stop + cfg.corner_lookahead_m) + cfg.margin_m
    return check(direction, limit, horizon, stop + cfg.margin_m)
