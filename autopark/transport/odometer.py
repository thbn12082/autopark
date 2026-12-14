"""Quãng đường từ tốc độ đo trong telemetry (cảm biến vận tốc, thêm 30/11/2026), cộng dồn phía laptop.

Telemetry giao thức v1 chỉ có tốc độ, không có quãng đường. Mỗi khung mới (số thứ tự khác) cộng
`tốc độ × Δ thời gian bo`, dùng đồng hồ của bo (`device_time_ms`) để Wi-Fi trễ không làm sai. Khung thiếu số đo, hoặc cách
khung trước quá `max_gap_s` (mất khung, bo khởi động lại), không cộng và báo `gaps`. Chỉ để xem và kiểm tỉ lệ cảm biến
(đẩy xe đúng 1 m); định vị vẫn dùng LiDAR.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass
class MeasuredOdometer:
    max_gap_s: float = 0.3
    distance_m: float = 0.0          # có dấu: lùi thì trừ
    travelled_m: float = 0.0         # tổng quãng đường không dấu
    gaps: int = 0
    _last_seq: int | None = None
    _last_time_ms: int | None = None
    _last_speed: float | None = None

    def reset(self) -> None:
        self.distance_m = self.travelled_m = 0.0
        self.gaps = 0
        self._last_seq = self._last_time_ms = self._last_speed = None

    def update(self, telemetry) -> None:
        """`telemetry`: `vehicle_io.VehicleTelemetry` (cần sequence, device_time_ms, speed_mps)."""
        if telemetry is None or telemetry.sequence == self._last_seq:
            return
        if self._last_seq is not None and (telemetry.sequence - self._last_seq) & 0xFFFF >= 0x8000:
            # Late frames must not move the integration origin backwards. The
            # owner resets the odometer on a new connection/board session.
            self.gaps += 1
            return
        self._last_seq = telemetry.sequence
        speed, now = telemetry.speed_mps, telemetry.device_time_ms
        if speed is not None and not math.isfinite(speed):
            speed = None
        if speed is not None and self._last_speed is not None and self._last_time_ms is not None:
            dt = ((now - self._last_time_ms) & 0xFFFFFFFF) / 1000.0
            if 0.0 < dt <= self.max_gap_s:
                step = 0.5 * (speed + self._last_speed) * dt
                self.distance_m += step
                # Integrate |v| on each side of a zero crossing. Taking |mean v|
                # cancels forward/reverse travel within the same interval.
                previous = self._last_speed
                self.travelled_m += (0.5 * (speed * speed + previous * previous)
                                     / (abs(speed) + abs(previous)) * dt
                                     if speed * previous < 0 else abs(step))
            else:
                self.gaps += 1
        self._last_time_ms = now
        self._last_speed = speed
