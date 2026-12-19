"""Tích phân gyro ngắn hạn giữa các vòng C1, dùng giờ bo để chia các khung nhận theo lô."""

from bisect import bisect_right
from collections import deque
import math
from statistics import median
from itertools import pairwise
from threading import Lock

from autopark.domain.types import Pose, wrap_angle


def advance_with_gyro(pose, speed, turns):
    """Tiến hoặc lùi theo tốc độ C1 và góc quay đo trên từng khoảng ngắn."""
    x, y, yaw = pose.x, pose.y, pose.yaw
    for dt, delta in turns:
        half = delta / 2
        distance = speed * dt * (math.sin(half) / half if abs(half) > 1e-9 else 1.)
        x += distance * math.cos(yaw + half)
        y += distance * math.sin(yaw + half)
        yaw += delta
    return Pose(x, y, wrap_angle(yaw))


class GyroMotion:
    def __init__(self, *, max_gap_s=.08, max_tail_s=.04):
        self.max_gap_s = max_gap_s
        self.max_tail_s = max_tail_s
        self._lock = Lock()
        self._samples = deque(maxlen=64)
        self._device_ms = None
        self._device_s = 0.
        self._offset = math.inf

    def reset(self):
        with self._lock:
            self._samples.clear()
            self._device_ms = None
            self._device_s = 0.
            self._offset = math.inf

    def add(self, received_at, device_ms, yaw_rate):
        with self._lock:
            if not math.isfinite(received_at) or yaw_rate is None or not abs(yaw_rate) <= 2.:
                self._samples.clear()
                return
            if self._device_ms is not None:
                elapsed = ((device_ms - self._device_ms) & 0xffffffff) / 1000
                if elapsed == 0:
                    return
                if elapsed > self.max_gap_s + 1e-9:
                    self._samples.clear()
                    self._offset = math.inf
                    self._device_s = 0.
                else:
                    self._device_s += elapsed
            self._device_ms = device_ms
            self._offset = min(self._offset, received_at - self._device_s)
            self._samples.append((self._device_s, yaw_rate))

    def turns(self, start, end):
        """Các cặp (giây, rad) trên toàn khoảng. Thiếu một phần thì trả None."""
        if not (math.isfinite(start) and math.isfinite(end) and end > start):
            return None
        with self._lock:
            samples = tuple(self._samples)
            offset = self._offset
        if len(samples) < 2:
            return None
        first, last = start - offset, end - offset
        times, rates = zip(*samples)
        if first < times[0] - 1e-9 or last > times[-1] + self.max_tail_s + 1e-9:
            return None
        first = max(times[0], first)
        if last <= first:
            return None

        def rate_at(t):
            i = bisect_right(times, t) - 1
            if i == len(times) - 1:
                return rates[i]
            fraction = (t - times[i]) / (times[i + 1] - times[i])
            return rates[i] + fraction * (rates[i + 1] - rates[i])

        edges = [first, *(t for t in times if first < t < last), last]
        return tuple((b - a, (b - a) * (rate_at(a) + rate_at(b)) / 2)
                     for a, b in zip(edges, edges[1:]))

    def angle(self, start, end):
        turns = self.turns(start, end)
        return None if turns is None else sum(delta for _, delta in turns)


def decel_speed(previous, sample, speed, age, *, max_gap=.15):
    """Thu ngắn bước dự báo khi hai vòng C1 đều cho thấy giảm tốc.

    Không sửa vận tốc, tuổi phép đo, góc quay hoặc khoảng hãm cứng.
    Không suy rằng xe đã dừng chỉ vì gyro bằng 0.
    """
    if (previous is None or not .0 < age <= .25 or abs(speed) <= .01
            or previous.longitudinal_mps is None or previous.longitudinal_mps*speed <= 0.):
        return speed
    dt = sample.t - previous.t
    if not .075 <= dt <= max_gap or abs(previous.longitudinal_mps) < abs(speed):
        return speed
    dx,dy = previous.pose.to_body(sample.pose.x,sample.pose.y)
    raw = dx/dt
    if (raw*speed <= 0. or abs(dy) > .004 or abs(raw)+.005 >= abs(speed)
            or abs(previous.pose.heading_error_to(sample.pose)) > math.radians(4)):
        return speed
    return math.copysign(max(abs(raw), .5*abs(speed)),speed)


class LongitudinalMotion:
    """Dự báo ngắn giữa hai vòng C1. Chủ trạng thái là luồng điều khiển trên Pi.

    Dữ liệu rail2 trên xe cho hướng dọc gần -Y. Kiểm lại dấu bằng
    chuyển động thật mỗi chặng, không dùng dự báo để xác nhận xe lăn.
    """

    def __init__(self, *, axis="y", sign=-1):
        if axis not in ("x", "y") or sign not in (-1, 1):
            raise ValueError("Sai cấu hình trục dọc BNO085")
        self.axis, self.sign = axis, sign
        self.samples = deque(maxlen=32)
        self.idle = deque(maxlen=40)
        self.bias = None
        self.noise = None
        self.calibrated_at = -math.inf
        self.offset = math.inf
        self.rx = self.device = None
        self.elapsed = 0.
        self.reset_motion()

    def reset_motion(self):
        self.samples.clear()
        self.anchor = None
        self.previous_pose = self.interval = None
        self.votes = 0
        self.direction = 0

    def add(self, rx, device, acceleration, *, at_rest=False):
        """Ghép giờ bo với giờ I/O. Mất mẫu, rung lớn hoặc khởi động lại thì bỏ dự báo."""
        if (not math.isfinite(rx) or not isinstance(device, int) or acceleration is None
                or not math.isfinite(acceleration) or abs(acceleration) > 3.):
            self.reset_motion()
            self.idle.clear()
            self.rx = self.device = None
            return
        if self.device is not None:
            dt = ((device - self.device) & 0xffffffff) * .001
            if not dt:
                return
            if dt > .065 or not 0 <= rx-self.rx <= .09:
                self.reset_motion()
                self.idle.clear()
                self.device = None
            else:
                self.elapsed += dt
        if self.device is None:
            self.elapsed, self.offset = 0., rx
        self.device, self.rx = device, rx
        self.offset = min(self.offset, rx-self.elapsed)
        value = self.sign * acceleration
        if rx-self.offset-self.elapsed > .05:
            self.reset_motion()
            self.idle.clear()
            return
        if at_rest:
            self.reset_motion()
            self.idle.append((self.elapsed, value))
            # Trễ một lô USB không làm mất ước lượng vừa đo lúc đứng yên.
            # Vẫn phải đo lại nếu rung mạnh, lệch mức hoặc đã chờ quá 1 s.
            if rx-self.calibrated_at > 1. or abs(value) > .3:
                self.bias = None
            if len(self.idle) >= 10 and self.elapsed-self.idle[0][0] >= .36:
                values = [v for _, v in self.idle]
                bias = median(values)
                noise = median(abs(v-bias) for v in values)
                if abs(bias) <= .18 and noise <= .06 and max(abs(v-bias) for v in values) < .25:
                    self.bias, self.noise = bias, max(.025, 2.5*noise)
                    self.calibrated_at = rx
                else:
                    self.bias = None
            return
        self.idle.clear()
        if self.bias is None:
            return
        self.samples.append((self.elapsed, value-self.bias))

    def telemetry(self, tel, *, at_rest=False):
        imu = tel.imu if tel.stamp.valid and not tel.fault else None
        value = None if imu is None else (imu.accel_y_mps2 if self.axis == "y" else imu.accel_x_mps2)
        self.add(tel.stamp.t, tel.device_time_ms, value, at_rest=at_rest)

    def _integrate(self, start, end):
        if len(self.samples) < 3 or not 0. < end-start <= .15:
            return None
        lo, hi = start-self.offset, end-self.offset
        if lo < self.samples[0][0] or hi > self.samples[-1][0]+.035:
            return None
        # Tích phân theo thời gian bo, kể cả khi vài khung cùng tới một lần.
        total = 0.
        for (ta, a), (tb, b) in pairwise(self.samples):
            dt = min(tb, hi)-max(ta, lo)
            if dt > 0.:
                if max(abs(a), abs(b)) > 1.8:
                    return None
                total += .5*(a+b)*dt
        last_t, last_value = self.samples[-1]
        tail = max(0., hi-max(lo, last_t))
        if tail and abs(last_value) > 1.8:
            return None
        total += tail * last_value
        return total

    def observe(self, stamp, speed, pose):
        """So gia tốc với hai vận tốc dọc tại trung điểm hai khoảng quét.

        Tốc độ lọc 300 ms trễ hơn gia tốc. Không so tín hiệu của hai
        thời điểm khác nhau để quyết định dấu trục dọc.
        """
        if (self.bias is None or stamp is None or speed is None or pose is None
                or not all(map(math.isfinite, (stamp, speed, pose.x, pose.y, pose.yaw)))):
            self.reset_motion()
            return
        if self.anchor and stamp == self.anchor[0]:
            if pose != self.previous_pose or speed != self.anchor[1]:
                self.reset_motion()
            return
        if self.anchor and not .065 <= stamp-self.anchor[0] <= .15:
            self.reset_motion()
        if self.direction and self.direction*speed < -.01:
            self.reset_motion()
        previous = self.interval
        self.interval = None
        if abs(speed) <= .01:
            self.votes, self.direction = 0, 0
        else:
            self.direction = 1 if speed > 0. else -1
            if self.anchor:
                old = self.anchor[0]
                dx, dy = self.previous_pose.to_body(pose.x, pose.y)
                v = dx/(stamp-old)
                mid = .5*(stamp+old)
                if abs(dy) <= .004 and 0. < self.direction*v < .24:
                    self.interval = mid, v
                    if previous:
                        delta = self._integrate(previous[0], mid)
                        change = v-previous[1]
                        if (delta is not None and abs(change) > .015
                                and abs(delta) > self.noise*(mid-previous[0])):
                            if change*delta < 0. or abs(change-delta) > .09:
                                self.votes = 0
                            else:
                                self.votes = min(3, self.votes+1)
        self.anchor = (stamp, speed)
        self.previous_pose = pose

    def predict(self, stamp, speed, now):
        """Kết quả có dấu. Không ngoại suy khi C1 đứng yên hay mất đồng bộ."""
        if (self.votes < 2 or self.anchor != (stamp, speed) or self.rx is None
                or not .02 < abs(speed) < .24 or not 0. < now-stamp <= .12
                or not 0. <= now-self.rx <= .04):
            return None
        delta = self._integrate(stamp, now)
        if delta is None or abs(delta) > .06:
            return None
        if abs(delta) <= self.noise*(now-stamp):
            delta = 0.
        value = speed + max(-.015, min(.015, .5*delta))
        return value if value*speed > 0 and abs(value) < .24 else None


# Giữ giao diện khung ESP32 ở biên, tính tích phân và dự báo trong C++.
try:
    from autopark.control._kernels import GyroMotion, LongitudinalMotion as _NativeLongitudinal
except ImportError:
    pass
else:
    class LongitudinalMotion(_NativeLongitudinal):
        def telemetry(self, tel, *, at_rest=False):
            imu = tel.imu if tel.stamp.valid and not tel.fault else None
            value = None if imu is None else (imu.accel_y_mps2 if self.axis == "y" else imu.accel_x_mps2)
            self.add(tel.stamp.t, tel.device_time_ms, value, at_rest=at_rest)
