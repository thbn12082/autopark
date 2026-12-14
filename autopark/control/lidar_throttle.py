from math import isfinite, sqrt

from autopark.control import ControlStop


class LidarThrottle:
    """Tính mức ga có dấu theo phần của dải ga tay, từ -1 đến 1."""

    # Một nấc cho mỗi vòng định vị mới trong lúc khởi hành tiến.
    # Đơn vị là phần dải ga trực tiếp của bo, không phải tốc độ.
    LAUNCH_STEP = .02
    LAUNCH_MAX_EXTRA = .12
    LAUNCH_MAX = .60
    LAUNCH_SAMPLE_INTERVAL_S = .075
    LAUNCH_MAX_AGE_S = .25

    def __init__(self, *, speed_cap: float = 0.12, feedforward: float = 0.45,
                 throttle_cap: float = 0.52, kp: float = 1.0, launch_cap: float | None = None,
                 segment_launch: bool = False, stop_band: float = 0.025, coast_decel: float = 0.25,
                 delay_s: float = 0.20, dwell_s: float = 0.20,
                 timeout_s: float = 1.0, motion_eps: float = 0.01,
                 progress_eps: float = 0.005, overspeed: float = 0.24):
        values = (speed_cap, feedforward, throttle_cap, kp, stop_band, coast_decel, delay_s,
                  dwell_s, timeout_s, motion_eps, progress_eps, overspeed)
        if (not all(isfinite(v) and v > 0 for v in values)
                or not feedforward <= throttle_cap <= 1 or not motion_eps < speed_cap < overspeed):
            raise ValueError("Tham số điều khiển ga không hợp lệ")
        # Trần riêng phải được bật rõ ràng. Không tự nâng trần của cấu hình khác.
        if launch_cap is not None and (not isfinite(launch_cap) or not throttle_cap <= launch_cap <= self.LAUNCH_MAX):
            raise ValueError("Giới hạn ga khởi hành không hợp lệ")
        self.segment_launch = segment_launch
        self.launch_cap = throttle_cap if launch_cap is None else launch_cap
        self.speed_cap, self.feedforward, self.throttle_cap = speed_cap, feedforward, throttle_cap
        self.kp, self.stop_band, self.coast_decel = kp, stop_band, coast_decel
        self.delay_s, self.dwell_s, self.timeout_s = delay_s, dwell_s, timeout_s
        self.motion_eps, self.progress_eps, self.overspeed = motion_eps, progress_eps, overspeed
        self.reset()

    def reset(self) -> None:
        self._direction = 0
        self._moved = self._latched = False
        self._last_t = self._neutral_since = None
        self._motion_at = self._progress_at = None
        self._progress_from = 0.0
        self._leg_moved = False
        self._reset_launch()

    def _reset_launch(self):
        """Cho phép một lần bù ga ở đầu đoạn vừa bắt đầu."""
        self._launch_at = None
        self._launch_last_sample = None
        self._last_pose_for_launch = None
        self._launch_remaining = 0.0
        self._launch_done = False
        self.launch_extra = 0.0

    @property
    def launch_available(self) -> bool:
        """Còn trong lần khởi hành đầu, dùng để dự phòng vùng dừng trước khi gửi ga."""
        return not self._launch_done

    def _end_launch(self) -> None:
        self._launch_done = True
        self.launch_extra = 0.0

    def _launch(self, t: float, sample_t: float | None, stopped: bool,
                remaining_m: float, effort: float) -> None:
        """Chỉ hỗ trợ lần xuất phát đầu. Nhịp bám 50 Hz có thể đọc lại một mẫu C1 nhiều lần."""
        if self._launch_done:
            return
        # Cần đủ đường cho cả độ trễ và quãng trôi ở ngưỡng dừng quá tốc.
        reserve = (self.stop_band + self.overspeed * max(self.delay_s, self.LAUNCH_MAX_AGE_S)
                   + self.overspeed**2 / (2 * self.coast_decel))
        if (not stopped or sample_t is None or not isfinite(sample_t)
                or not 0 <= t - sample_t <= self.LAUNCH_MAX_AGE_S
                or remaining_m <= reserve or (effort >= self.throttle_cap and not self.segment_launch)):
            self._end_launch()
            return
        if self.segment_launch and self._last_pose_for_launch is not None:
            # Trong ca ảo C1 chạy ở 10 Hz: mẫu đảo thời gian hoặc hụt một vòng đóng hỗ trợ.
            gap = sample_t - self._last_pose_for_launch
            if gap < 0 or gap > .15:
                self._end_launch()
                return
        self._last_pose_for_launch = sample_t
        if self._launch_at is None:
            self._launch_at = t
            self._launch_remaining = remaining_m
            self._launch_last_sample = t
            return
        # Không dùng số đo trước lệnh, nhiễu nhỏ giữa hai đồng hồ, hay
        # một khoảng mất dữ liệu để tăng nhiều nấc cùng lúc.
        dt = sample_t - self._launch_last_sample
        if (abs(self._launch_remaining - remaining_m) >= self.progress_eps
                or t - self._launch_at >= self.timeout_s or dt > self.LAUNCH_MAX_AGE_S):
            self._end_launch()
        elif dt >= self.LAUNCH_SAMPLE_INTERVAL_S:
            self._launch_last_sample = sample_t
            self.launch_extra = min(self.launch_extra + self.LAUNCH_STEP,
                                    self.LAUNCH_MAX_EXTRA, self.launch_cap - min(effort, self.throttle_cap))

    def update(self, target_mps: float, measured_mps: float, remaining_m: float,
               t: float, *, stationary: bool, launch_sample_t: float | None = None) -> float:
        if not all(map(isfinite, (target_mps, measured_mps, remaining_m, t))):
            raise ValueError("Dữ liệu ga không hữu hạn")
        if self._last_t is not None and t < self._last_t:
            raise ValueError("Thời gian quay ngược")
        self._last_t = t
        if abs(measured_mps) > self.overspeed:
            raise ControlStop("C1_OVERSPEED", "Vượt tốc")
        direction = (target_mps > 0) - (target_mps < 0)
        flow = measured_mps * (self._direction or direction)
        if flow < -self.motion_eps:
            raise ControlStop("C1_WRONG_DIRECTION", "Xe chuyển động ngược chiều")
        stopped = stationary and abs(measured_mps) <= self.motion_eps
        if self._direction and flow > self.motion_eps:
            self._moved = self._leg_moved = True
        if remaining_m <= self.stop_band and (self._moved or direction):
            self._latched = True

        if stopped and (not direction or remaining_m > self.stop_band + self.progress_eps):  # đoạn mới
            self._latched = self._moved = False

        reversing = bool(direction and self._direction and direction != self._direction)
        ready = (stopped and self._neutral_since is not None
                 and t - self._neutral_since >= self.dwell_s)
        if not direction or self._latched or (reversing and not ready):
            if self._direction or direction:
                self._end_launch()
            if not stopped:
                self._neutral_since = None
            elif self._neutral_since is None:
                self._neutral_since = t
            self._motion_at = self._progress_at = None
            return 0.0

        if reversing:
            if self.segment_launch and self._leg_moved:
                self._reset_launch()
            self._leg_moved = self._moved = False
        self._direction = direction
        self._neutral_since = None
        if self._motion_at is None or direction * measured_mps > self.motion_eps:
            self._motion_at = t
        if self._progress_at is None or self._progress_from - remaining_m >= self.progress_eps:
            self._progress_at, self._progress_from = t, remaining_m
        if t - min(self._motion_at, self._progress_at) >= self.timeout_s:
            self._end_launch()
            raise ControlStop("C1_NO_PROGRESS", "Xe không chạy hoặc không tiến gần đích")

        # Dự chừa quãng đường trôi trong thời gian trễ và khi giảm tốc.
        distance = max(0.0, remaining_m - self.stop_band)
        reserve = self.coast_decel * self.delay_s
        safe_speed = sqrt(reserve**2 + 2 * self.coast_decel * distance) - reserve
        demand = min(abs(target_mps), self.speed_cap, safe_speed)
        # Ga bám thông thường không tích lũy sai số khi xe đã lăn rồi kẹt.
        effort = self.feedforward * (0.78 + 0.22 * min(1.0, safe_speed / self.speed_cap))
        effort += self.kp * (demand - direction * measured_mps)
        self._launch(t, launch_sample_t, (direction > 0 or self.segment_launch) and stopped and measured_mps == 0.0,
                     remaining_m, effort)
        # Chỉ cộng phần hỗ trợ sau khi đã kẹp ga bám đường. Khi xe lăn,
        # _end_launch xóa phần cộng ngay trong cùng nhịp và không cho kích lại.
        tracking = max(0.0, min(self.throttle_cap, effort))
        return direction * min(self.launch_cap, tracking + self.launch_extra)
