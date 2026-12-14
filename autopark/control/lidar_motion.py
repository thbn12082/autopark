import math
from collections import deque
from statistics import median

from autopark.domain.types import Pose


class LidarMotion:
    """Ước lượng vận tốc dọc từ các tư thế tâm trục sau."""

    def __init__(
        self,
        *,
        speed_window: float = 0.30,
        idle_time: float = 0.40,
        idle_distance: float = 0.006,
        idle_yaw: float = 0.04,
        max_gap: float = 0.25,
        max_speed: float = 0.55,
        max_yaw_rate: float = 2.0,
    ) -> None:
        values = (speed_window, idle_time, idle_distance, idle_yaw,
                  max_gap, max_speed, max_yaw_rate)
        if any(not math.isfinite(value) or value <= 0 for value in values):
            raise ValueError("Các tham số phải hữu hạn và dương")
        self._speed_window = speed_window
        self._idle_time = idle_time
        self._idle_distance = idle_distance
        self._idle_yaw = idle_yaw
        self._max_gap = max_gap
        self._max_speed = max_speed
        self._max_yaw_rate = max_yaw_rate
        self._history: deque[tuple[float, Pose]] = deque()
        self.reset()

    @property
    def stationary(self) -> bool:
        return self._speed == 0.0

    def reset(self) -> None:
        self._history.clear()
        self._speed: float | None = None

    @staticmethod
    def _turn(a: Pose, b: Pose) -> float:
        return math.remainder(b.yaw - a.yaw, math.tau)

    def update(self, pose: Pose, t: float) -> float | None:
        if not all(map(math.isfinite, (t, pose.x, pose.y, pose.yaw))):
            raise ValueError("Thời điểm và tư thế phải hữu hạn")
        epsilon = 1e-5
        if self._history:
            last_t, last_pose = self._history[-1]
            dt = t - last_t
            if abs(dt) < epsilon and pose != last_pose:
                raise ValueError("Hai tư thế khác nhau cùng thời điểm")
            if abs(dt) < epsilon:
                return self._speed
            if dt < 0:
                raise ValueError("Thời điểm đi lùi")
            if (pose.distance_to(last_pose) > self._max_speed * dt + self._idle_distance
                    or abs(self._turn(last_pose, pose)) > self._max_yaw_rate * dt + self._idle_yaw):
                raise ValueError("Tư thế thay đổi quá nhanh")
            if dt > self._max_gap:
                self.reset()

        self._history.append((t, pose))
        # Giữ một mẫu ở hoặc ngay trước mốc xác nhận dừng.
        while (len(self._history) > 1
               and t - self._history[1][0] >= max(self._speed_window, self._idle_time) - epsilon):
            self._history.popleft()

        samples = list(self._history)
        idle_start = next(
            (i for i in range(len(samples) - 1, -1, -1)
             if t - samples[i][0] >= self._idle_time - epsilon), None
        )
        if idle_start is not None:
            idle = samples[idle_start:]
            if len(idle) >= 3 and all(
                a.distance_to(b) <= self._idle_distance and abs(self._turn(a, b)) <= self._idle_yaw
                for i, (_, a) in enumerate(idle) for _, b in idle[i + 1:]
            ):
                self._speed = 0.0
                return self._speed

        recent = [(stamp, p) for stamp, p in samples if t - stamp <= self._speed_window + epsilon]
        slopes = []
        if len(recent) >= 3 and t - recent[0][0] >= self._speed_window / 2:
            for i, (ta, a) in enumerate(recent):
                for tb, b in recent[i + 1:]:
                    yaw = a.yaw + self._turn(a, b) / 2
                    slopes.append(((b.x - a.x) * math.cos(yaw)
                                   + (b.y - a.y) * math.sin(yaw)) / (tb - ta))
        # Trung vị có thể bằng 0 ngay lúc khởi hành hoặc sắp dừng.
        # Dùng độ dời trên cửa sổ dài hơn, không báo đứng yên sớm.
        self._speed = median(slopes) if slopes else None
        if self._speed == 0.0 or (self._speed is None and idle_start is not None):
            ta, a = samples[0]
            longitudinal = a.to_body(pose.x, pose.y)[0]
            self._speed = (longitudinal / (t - ta)) or None
        return self._speed
