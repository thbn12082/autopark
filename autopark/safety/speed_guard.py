"""Dự báo ngắn hạn từ mẫu tốc độ để yêu cầu dừng sớm khi đang tăng nhanh.

Lớp này chỉ xử lý số đo và thời gian, không gửi lệnh. Dự báo tuyến tính là chốt
phụ; không thay thế giới hạn tốc độ đo, watchdog hay hiệu chuẩn quãng phanh.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SpeedPrediction:
    measured_mps: float
    acceleration_mps2: float
    receive_age_s: float
    horizon_s: float
    projected_mps: float
    limit_mps: float

    @property
    def should_stop(self) -> bool:
        return self.projected_mps > self.limit_mps


class SpeedGuard:
    """Giữ hai mẫu gần nhất; mẫu lặp không tạo thêm gia tốc giả."""

    def __init__(self, limit_mps: float, *, horizon_s: float, max_gap_s: float):
        if any(isinstance(x, bool) or not math.isfinite(x) or x <= 0
               for x in (limit_mps, horizon_s, max_gap_s)):
            raise ValueError('Ngưỡng và khoảng thời gian dự báo phải hữu hạn, dương')
        self.limit_mps = limit_mps
        self.horizon_s = horizon_s
        self.max_gap_s = max_gap_s
        self._last: tuple[int, int, float] | None = None
        self._acceleration = 0.

    def observe(self, *, speed_mps: float, device_time_ms: int,
                received_at_s: float, now_s: float, sequence: int) -> SpeedPrediction:
        if any(isinstance(x, bool) or not math.isfinite(x)
               for x in (speed_mps, received_at_s, now_s)):
            raise ValueError('Mẫu tốc độ/thời gian không hữu hạn')
        if (type(sequence) is not int or not 0 <= sequence <= 65535 or
                type(device_time_ms) is not int or not 0 <= device_time_ms <= 0xffffffff or received_at_s < 0):
            raise ValueError('Số thứ tự hoặc thời gian mẫu không hợp lệ')
        age = now_s-received_at_s
        if age < 0 or age > self.max_gap_s:
            raise ValueError('Mẫu tốc độ quá hạn hoặc nằm trong tương lai')
        speed = abs(speed_mps)
        if self._last is not None:
            last_seq, last_t, last_raw_speed = self._last
            # Gói nhận cùng lô có thể trùng stamp; chỉ đồng hồ bo cho đúng khoảng lấy mẫu.
            dt_ms = (device_time_ms-last_t) & 0xffffffff
            if sequence == last_seq:
                if device_time_ms != last_t or speed_mps != last_raw_speed:
                    raise ValueError('Mẫu trùng số nhưng khác nội dung')
            else:
                if dt_ms == 0 or dt_ms >= 0x80000000:
                    raise ValueError('Đồng hồ mẫu tốc độ không tăng')
                dt = dt_ms/1000.
                if dt > self.max_gap_s:
                    raise ValueError('Khoảng lấy mẫu tốc độ quá lớn')
                self._acceleration = max(0., (speed-abs(last_raw_speed))/dt)
                self._last = (sequence, device_time_ms, speed_mps)
        else:
            self._last = (sequence, device_time_ms, speed_mps)
        # Dự báo tới nhịp báo kế tiếp, cộng tuổi mẫu đã trôi qua ở thời điểm nhận.
        projected = speed+self._acceleration*(age+self.horizon_s)
        if not math.isfinite(projected):
            raise ValueError('Dự báo tốc độ không hữu hạn')
        return SpeedPrediction(speed, self._acceleration, age, self.horizon_s,
                               projected, self.limit_mps)
