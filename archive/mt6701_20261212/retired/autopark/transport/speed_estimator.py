"""Bản tham chiếu Python của `firmware/esp32_vehicle/src/core/speed_estimator.cpp` (thêm 30/11/2026).

Góc MT6701 14 bit → nối vòng → quãng đường và tốc độ trên cửa sổ `window_samples` mẫu. Cùng phép tính số nguyên với
C++ (chia có dấu cắt về 0); kiểm khớp bằng mục "speed_estimator" của test/vectors.json. Dùng trong mô phỏng
(`vehicle_io.SimSensorConfig.speed_model = "mt6701"`) để vòng tốc độ mô phỏng nhận đúng số đo bo sẽ báo.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from autopark.transport.firmware_model import tdiv

COUNTS_PER_REV = 16384
MAX_WINDOW = 16


@dataclass(frozen=True)
class SpeedEstimatorConfig:
    um_per_rev: int = 232478
    direction: int = 1
    window_samples: int = 5
    max_counts_per_sample: int = 4096
    max_failures: int = 3
    max_gap_ms: int = 50

    def to_dict(self) -> dict:
        return asdict(self)


class SpeedEstimator:
    def __init__(self, config: SpeedEstimatorConfig | None = None):
        self.begin(config or SpeedEstimatorConfig())

    def begin(self, config: SpeedEstimatorConfig) -> None:
        window = min(max(config.window_samples, 1), MAX_WINDOW)
        self.cfg = SpeedEstimatorConfig(config.um_per_rev, -1 if config.direction < 0 else 1, window,
                                        config.max_counts_per_sample, config.max_failures, config.max_gap_ms)
        self.has_last = False
        self.last_raw = 0
        self.last_ms = 0
        self.total_counts = 0
        self.failures = 0
        self.read_errors = 0
        self.glitches = 0
        size = window + 1
        self.times = [0] * size
        self.marks = [0] * size
        self.count = 0
        self.head = 0
        self.speed_mm_s = 0

    def _restart_window(self, now_ms: int) -> None:
        self.count = self.head = self.speed_mm_s = 0
        self._push(now_ms)

    def _push(self, now_ms: int) -> None:
        size = self.cfg.window_samples + 1
        self.times[self.head] = now_ms & 0xFFFFFFFF
        self.marks[self.head] = self.total_counts
        self.head = (self.head + 1) % size
        if self.count < size:
            self.count += 1
        if self.count < size:
            self.speed_mm_s = 0
            return
        newest, oldest = (self.head + size - 1) % size, self.head
        dt = _i32(self.times[newest] - self.times[oldest])
        if dt <= 0:
            self.speed_mm_s = 0
            return
        um = tdiv((self.marks[newest] - self.marks[oldest]) * self.cfg.um_per_rev, COUNTS_PER_REV) * self.cfg.direction
        v = tdiv(um, dt)
        self.speed_mm_s = max(-32767, min(32767, v))

    def update(self, now_ms: int, ok: bool, raw: int) -> None:
        now_ms &= 0xFFFFFFFF
        if not ok:
            self.read_errors += 1
            self.failures += 1
            if self.failures > self.cfg.max_failures:
                self.count = self.head = self.speed_mm_s = 0
                self.has_last = False
            return
        self.failures = 0
        raw &= COUNTS_PER_REV - 1
        if not self.has_last:
            self.has_last, self.last_raw, self.last_ms = True, raw, now_ms
            self._restart_window(now_ms)
            return
        delta = raw - self.last_raw
        if delta >= COUNTS_PER_REV // 2:
            delta -= COUNTS_PER_REV
        elif delta < -COUNTS_PER_REV // 2:
            delta += COUNTS_PER_REV
        gap = _i32(now_ms - self.last_ms) > self.cfg.max_gap_ms
        self.last_raw, self.last_ms = raw, now_ms
        if abs(delta) > self.cfg.max_counts_per_sample:
            self.glitches += 1
            self._restart_window(now_ms)
            return
        self.total_counts += delta
        if gap:
            self._restart_window(now_ms)
            return
        self._push(now_ms)

    @property
    def valid(self) -> bool:
        return self.has_last and self.failures <= self.cfg.max_failures and self.count == self.cfg.window_samples + 1

    @property
    def distance_um(self) -> int:
        return tdiv(self.total_counts * self.cfg.um_per_rev, COUNTS_PER_REV) * self.cfg.direction


def _i32(x: int) -> int:
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x
