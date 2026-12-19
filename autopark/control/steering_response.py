"""Quan sát đáp ứng lái trong từng cung. Chỉ bù góc danh nghĩa, không sửa tư thế đo."""
from collections import deque
import math

from autopark.domain.types import clamp, wrap_angle


def wide_reverse_limit(speed_mps):
    """Góc đặt tối đa trên cung lùi rộng, dùng chung cho lái và bù tải."""
    return math.radians(17.5 + clamp((speed_mps - .045) / .045, 0., 1.))


class SteeringResponse:
    """So sánh góc quay thân xe với mô hình xe đạp trên từng đoạn đủ dài."""

    MIN_NOMINAL = math.radians(8)
    DELAY_S = .10  # Trễ đáp ứng lái giả định, không gồm tuổi mẫu C1.

    def __init__(self, wheelbase, *, max_nominal=math.radians(13.)):
        self.max_nominal = max_nominal
        self.wheelbase = wheelbase
        self.reset()

    def reset(self):
        self.gain = 1.
        self._learned = False
        self._turn_key = None
        self._history = deque(maxlen=32)
        self._clear_window()

    def _clear_window(self):
        self._history.clear()
        self._anchor = self._previous = None
        self._travel = self._expected = 0.

    def correct(self, state, nominal, direction, *, reverse_gains=None, forward_gains=None, start=None):
        moving = direction * state.speed
        # Nội suy một lần từ góc khởi hành tới góc đã bù đáp ứng.
        base = nominal if start is None else start
        blend = clamp((moving - .025) / .030, 0., 1.)
        minimum = math.radians(6.) if direction < 0 and reverse_gains else self.MIN_NOMINAL
        if (moving < .025 or not minimum <= abs(nominal) <= self.max_nominal + 1e-9
                or nominal * state.steer <= 0):
            self._clear_window()
            return base + blend * (nominal - base)
        key = direction, nominal > 0
        t, pose = state.t, state.pose
        if self._turn_key != key or (self._history and not 0 < t-self._history[-1][0] <= .150):
            self.reset()
            self._turn_key = key
            # Với cùng một góc đặt, hai chiều bẻ lái trên xe thật
            # có độ cong khác nhau. Chỉ khởi tạo một lần mỗi cung,
            # sau đó cập nhật theo số đo mới khi đủ quãng đường.
            gains = reverse_gains if direction < 0 else forward_gains
            if gains is not None:
                self.gain = gains[0 if nominal > 0 else 1]
                self._learned = True
        history = self._history
        history.append((t, state.steer))

        # Ghép góc đặt với thời điểm đáp ứng để không học nhầm trễ vào cua.
        while len(history) > 1 and history[1][0] <= t - self.DELAY_S:
            history.popleft()
        if history[0][0] <= t - self.DELAY_S:
            delayed = history[0][1]
            if self._anchor is None:
                self._anchor = self._previous = pose
            dx, _ = self._previous.to_body(pose.x, pose.y)
            self._previous = pose
            if not -.005 <= direction * dx <= .035 or delayed * nominal <= 0:
                self._clear_window()
            else:
                # Tích phân có dấu để ngoại suy rồi hiệu chỉnh không tạo thêm quãng đường.
                self._travel += direction * dx
                self._expected += dx * math.tan(delayed) / self.wheelbase
                if self._travel >= .070:
                    yaw = wrap_angle(pose.yaw - self._anchor.yaw)
                    if abs(self._expected) >= .045:
                        ratio = yaw / self._expected
                        if .45 <= ratio <= 1.35:
                            weight = .45 if self._learned else 1.
                            low = .45 if direction > 0 and forward_gains is not None else .55
                            self.gain += weight * (clamp(ratio, low, 1.) - self.gain)
                            self._learned = True
                    self._anchor = pose
                    self._travel = self._expected = 0.

        corrected = math.atan(math.tan(nominal) / self.gain)
        return base + blend * (corrected - base)


class MeasuredTurn:
    """Hiệu chỉnh cung bất kỳ từ chuyển động C1 có con quay xác nhận."""

    def __init__(self, wheelbase):
        self.wheelbase = wheelbase
        self.reset()

    def reset(self):
        self.previous = self.key = None
        self.expected = self.lidar_turn = self.imu_turn = self.travel = self.trim = 0.

    def correct(self, sample, nominal, direction, expected_gain=1.):
        if sample is None:
            self.reset()
            return nominal
        stamp, pose, speed, steer, gyro_angle = sample
        if (not all(map(math.isfinite, (stamp, pose.x, pose.y, pose.yaw, speed, steer, nominal)))
                or speed * direction < .025 or nominal*steer <= 0 or abs(nominal) < math.radians(6)):
            self.reset()
            return nominal
        key = (direction, nominal > 0)
        if self.key != key:
            self.reset()
            self.key = key
        before = self.previous
        self.previous = stamp, pose, steer
        if before is None:
            return nominal
        t0, start, angle = before
        if stamp == t0:
            self.previous = before
            return nominal + self.trim
        dx, dy = start.to_body(pose.x, pose.y)
        yaw = wrap_angle(pose.yaw - start.yaw)
        gyro = gyro_angle(t0, stamp)
        if (not .075 <= stamp - t0 <= .150 or not 0 < direction*dx <= .035
                or abs(dy) > .005 or abs(angle - steer) > math.radians(4)
                or gyro is None or not math.isfinite(gyro) or abs(yaw - gyro) > math.radians(1.5)):
            self.reset()
            return nominal
        self.travel += abs(dx)
        # Góc bo là lệnh servo. Khi đã đo đáp ứng, chỉ bù phần sai lệch
        # còn lại giữa chuyển động dự đoán và hai cảm biến.
        self.expected += expected_gain * dx * math.tan(angle) / self.wheelbase
        self.lidar_turn += yaw
        self.imu_turn += gyro
        if self.travel >= .07 and abs(self.expected) >= .04:
            # Không học độ rơ từ nhiễu C1 ở điểm đổi chiều. Cả hai cảm biến
            # phải thấy cùng một chiều hụt hoặc dư góc đủ lớn trong cửa sổ.
            lidar_error = self.lidar_turn - self.expected
            imu_error = self.imu_turn - self.expected
            gain = (self.lidar_turn + self.imu_turn) / (2*self.expected)
            if (.50 <= gain <= 1.35 and lidar_error * imu_error > 0
                    and min(abs(lidar_error), abs(imu_error)) >= max(math.radians(.8), .12*abs(self.expected))):
                delta = math.atan(math.tan(nominal) / gain) - nominal
                self.trim = clamp(.5*self.trim + .5*delta, -math.radians(2), math.radians(2))
            else:
                self.trim = 0.
            self.expected = self.lidar_turn = self.imu_turn = self.travel = 0.
        return nominal + self.trim
