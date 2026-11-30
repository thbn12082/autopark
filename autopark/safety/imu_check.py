"""Đối chiếu hướng xe giữa con quay BNO085 và định vị LiDAR (thêm 30/11/2026).

```
telemetry (đồng hồ io) ── tốc độ quay ──► cộng dồn góc theo thời gian
mẫu tư thế LiDAR OK ──────── hướng ──────► so: Δhướng LiDAR với Δgóc con quay trên cùng khoảng thời gian
                                           └── lệch quá max(ngưỡng, tỉ lệ × |Δ|) → báo IMU_POSE_DISAGREE
```

Định vị khớp nhầm (nhảy sang đỉnh khác của bản đồ) làm hướng LiDAR đổi mà con quay không thấy quay. Con quay trôi chậm
nên chỉ so trên cửa sổ ngắn (`min_window_s`…`max_window_s`). Hiện CHỈ GHI LOG (cảnh báo), không dừng xe: ngưỡng chưa
chỉnh trên xe thật (ĐỀ XUẤT – CHỜ ĐO). Cả hai đồng hồ đều là io (lúc laptop nhận), trễ Wi-Fi gần như triệt tiêu khi trừ.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
import math


def wrap(angle: float) -> float:
    return (angle + math.pi) % (2 * math.pi) - math.pi


@dataclass(frozen=True)
class HeadingDisagreement:
    window_s: float
    lidar_rad: float
    gyro_rad: float

    def describe(self) -> str:
        return (f"Trong {self.window_s:.1f} s, LiDAR thấy hướng xe đổi {math.degrees(self.lidar_rad):+.1f}° còn con "
                f"quay BNO085 đo {math.degrees(self.gyro_rad):+.1f}°: định vị có thể khớp nhầm (chỉ cảnh báo)")


class ImuHeadingCheck:
    def __init__(self, *, threshold_deg: float = 6.0, ratio: float = 0.25, min_window_s: float = 0.5,
                 max_window_s: float = 3.0, max_gap_s: float = 0.3):
        self.threshold = math.radians(threshold_deg)
        self.ratio, self.min_window_s, self.max_window_s, self.max_gap_s = ratio, min_window_s, max_window_s, max_gap_s
        self._times: deque[float] = deque()          # thời điểm (io) của từng mẫu con quay
        self._angles: deque[float] = deque()         # góc cộng dồn tại đó
        self._last: tuple[float, float] | None = None
        self._poses: deque[tuple[float, float]] = deque()    # (t, hướng) của mẫu LiDAR OK
        self.checks = 0
        self.disagreements = 0

    def reset(self) -> None:
        self._times.clear()
        self._angles.clear()
        self._poses.clear()
        self._last = None

    def add_gyro(self, t: float, rate_rad_s: float | None) -> None:
        if rate_rad_s is None or not math.isfinite(rate_rad_s):
            self._last = None
            self._times.clear()                       # khoảng không có IMU: không cộng xuyên qua
            self._angles.clear()
            return
        if self._last is not None:
            t0, r0 = self._last
            if not 0 < t - t0 <= self.max_gap_s:
                self._times.clear()
                self._angles.clear()
            elif self._angles:
                self._times.append(t)
                self._angles.append(self._angles[-1] + 0.5 * (rate_rad_s + r0) * (t - t0))
        if not self._times:
            self._times.append(t)
            self._angles.append(0.0)
        self._last = (t, rate_rad_s)
        while len(self._times) > 2 and t - self._times[0] > self.max_window_s * 2:
            self._times.popleft()
            self._angles.popleft()

    def _angle_at(self, t: float) -> float | None:
        times = self._times
        if not times or t < times[0] or t > times[-1]:
            return None
        i = bisect_left(times, t)
        if times[i] == t or i == 0:
            return self._angles[i]
        t0, t1 = times[i - 1], times[i]
        a0, a1 = self._angles[i - 1], self._angles[i]
        return a0 + (a1 - a0) * (t - t0) / (t1 - t0)

    def add_pose(self, t: float, yaw: float) -> HeadingDisagreement | None:
        """Mẫu tư thế LiDAR OK. Trả bất đồng khi có, không thì None."""
        if self._poses and t <= self._poses[-1][0]:
            return None
        self._poses.append((t, yaw))
        while self._poses and t - self._poses[0][0] > self.max_window_s:
            self._poses.popleft()
        a1 = self._angle_at(t)
        if a1 is None:
            return None
        # mốc: mẫu gần nhất đủ cũ (≥ min_window_s) mà con quay còn phủ (sau một khoảng mất IMU, mẫu cũ không so được)
        ref, a0 = None, None
        for pose in reversed(self._poses):
            if t - pose[0] >= self.min_window_s:
                angle = self._angle_at(pose[0])
                if angle is not None:
                    ref, a0 = pose, angle
                    break
        if ref is None:
            return None
        lidar, gyro = wrap(yaw - ref[1]), a1 - a0
        self.checks += 1
        if abs(lidar - gyro) > max(self.threshold, self.ratio * max(abs(lidar), abs(gyro))):
            self.disagreements += 1
            self._poses.clear()                       # báo một lần cho mỗi đoạn, không lặp mỗi vòng quét
            return HeadingDisagreement(t - ref[0], lidar, gyro)
        return None
