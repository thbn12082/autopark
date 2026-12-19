import math

try:
    from autopark.control import _kernels
except ImportError:
    _kernels = None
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
        gyro_delta=None,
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
        self._gyro_delta = gyro_delta
        kernel = getattr(_kernels, "LidarMotion", None)
        self._native = kernel(*values, gyro_delta) if kernel is not None else None
        self._history: deque[tuple[float, Pose]] = deque()
        self.reset()

    @property
    def stationary(self) -> bool:
        return self._speed == 0.0

    def reset(self) -> None:
        if self._native is not None:
            self._native.reset()
        self._history.clear()
        self._speed: float | None = None

    @staticmethod
    def _turn(a: Pose, b: Pose) -> float:
        return math.remainder(b.yaw - a.yaw, math.tau)

    def _slope(self, ta, a, tb, b):
        # C1 quyết định dấu và độ dời. Gyro chỉ hiệu chỉnh hình học cung tròn.
        dt = tb - ta
        turn = self._turn(a, b)
        dx, dy = b.x - a.x, b.y - a.y
        if _kernels is not None:
            gyro = self._gyro_delta(ta, tb) if self._gyro_delta is not None and (dx or dy) else None
            return _kernels.slope(dt, dx, dy, a.yaw, turn, gyro, self._max_yaw_rate, self._idle_yaw)
        yaw = a.yaw + turn / 2
        raw = (dx * math.cos(yaw) + dy * math.sin(yaw)) / dt
        if self._gyro_delta is None or not raw:
            return raw
        angle = self._gyro_delta(ta, tb)
        if (angle is None or not math.isfinite(angle)
                or abs(angle) > self._max_yaw_rate * dt
                or abs(angle - turn) > self._idle_yaw):
            return raw
        half = angle / 2
        yaw = a.yaw + half
        arc = (dx * math.cos(yaw) + dy * math.sin(yaw)) / dt
        if abs(half) > 1e-9 and abs(half) < math.pi / 2:
            arc *= half / math.sin(half)
        return arc if abs(arc - raw) <= .025 * abs(raw) else raw

    def update(self, pose: Pose, t: float) -> float | None:
        if self._native is not None:
            self._speed = self._native.update(pose.x, pose.y, pose.yaw, t)
            return self._speed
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
            steps = []
            for i, (ta, a) in enumerate(recent):
                for j, (tb, b) in enumerate(recent[i + 1:], i + 1):
                    v = self._slope(ta, a, tb, b)
                    slopes.append(v)
                    if j == i + 1:
                        steps.append((tb - ta, v))
            # C1 thật hay mất 100,35 ms/vòng. Mượn điểm sát rìa 300 ms
            # để phát hiện đổi vận tốc, không kéo dài phép đo trung vị.
            if len(steps) == 2 and len(samples) >= 4 and t-samples[-4][0] <= self._speed_window + .015:
                ta, a = samples[-4]
                tb, b = samples[-3]
                steps.insert(0, (tb-ta, self._slope(ta, a, tb, b)))
            if len(steps) >= 3:
                # Thu cửa sổ khi hai khoảng cuối cùng xác nhận thay đổi.
                da, va = steps[-2]
                db, vb = steps[-1]
                old = median(v for _, v in steps[:-2])
                threshold = self._idle_distance / min(da, db)
                raw = median(slopes)
                if (abs(raw) < .22 and va*vb > 0 and vb*raw > 0
                        and (va - old) * (vb - old) > 0
                        and min(abs(va - old), abs(vb - old)) > threshold
                        and abs(va - vb) <= threshold):
                    slopes = [(da * va + db * vb) / (da + db)]
                elif self._speed and max(slopes) - min(slopes) > 1e-8:
                    # Giữ nguyên vị trí C1, giảm độ lợi vận tốc khi chỉ có nhiễu.
                    measured = median(slopes)
                    if (.025 < abs(measured) < .20 and measured * self._speed > 0
                            and abs(measured - self._speed) < threshold / 2
                            and abs(vb - measured) <= threshold):
                        slopes = [self._speed + .4 * (measured - self._speed)]
        # Trung vị có thể bằng 0 ngay lúc khởi hành hoặc sắp dừng.
        # Dùng độ dời trên cửa sổ dài hơn, không báo đứng yên sớm.
        self._speed = median(slopes) if slopes else None
        if self._speed == 0.0 or (self._speed is None and idle_start is not None):
            ta, a = samples[0]
            longitudinal = a.to_body(pose.x, pose.y)[0]
            self._speed = (longitudinal / (t - ta)) or None
        return self._speed
