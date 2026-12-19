"""EKF tư thế tâm trục sau, chỉ bổ trợ dự báo giữa hai vòng C1."""
import math

try:
    from autopark.control import _kernels
except ImportError:
    _kernels = None
import numpy as np

from autopark.domain.types import Pose, wrap_angle


class C1GyroEkf:
    """Tích phân cung ngắn từ tốc độ dọc C1 và độ quay BNO085.

    Cập nhật bằng tư thế C1 một lần mỗi vòng. Giữ nguyên mẫu đo độc
    lập cho kiểm tuổi, tốc độ, vùng quét và xác nhận dừng.
    """

    def __init__(self):
        # Nhiễu mô hình tính theo m và rad, không phải độ chính xác đã hiệu chuẩn.
        self._r = np.diag([.002**2, .002**2, math.radians(.35)**2])
        self.reset()

    def reset(self):
        self.origin = None
        self._last = None
        self._p = self._r.copy()

    def update(self, pose, t, speed, gyro_delta):
        previous = self._last
        if previous is not None and t == previous[0] and pose == previous[1]:
            return
        if speed is None or not math.isfinite(speed) or abs(speed) <= .02:
            self.reset()
            return
        dt = t - previous[0] if previous else 0.
        if (previous is None or not .02 <= dt <= .15 or previous[2]*speed <= 0
                or abs(previous[2] - speed) > .06):
            self.reset()
            self._last = (t, pose, speed, pose)
            return
        angle = gyro_delta(previous[0], t)
        if (angle is None or not math.isfinite(angle) or abs(angle) > 2.*dt
                or abs(wrap_angle(pose.yaw - previous[1].yaw - angle)) > .04):
            self.reset()
            self._last = (t, pose, speed, pose)
            return

        last = previous[3]
        half = .5 * angle
        ds = .5 * (speed + previous[2]) * dt
        if abs(half) > 1e-8:
            ds *= math.sin(half) / half
        dx = ds * math.cos(last.yaw + half)
        dy = ds * math.sin(last.yaw + half)
        if _kernels is not None:
            delta, covariance = _kernels.ekf(
                self._p, self._r, dt, dx, dy, pose.x-last.x-dx, pose.y-last.y-dy,
                wrap_angle(pose.yaw-last.yaw-angle))
        else:
            # Đạo hàm của chuyển động phi tuyến theo x, y, yaw.
            f = np.array([[1., 0., -dy], [0., 1., dx], [0., 0., 1.]])
            noise = np.diag([(.03*dt)**2, (.03*dt)**2, (.045*dt)**2])
            pred = f @ self._p @ f.T + noise
            residual = np.array([pose.x-last.x-dx, pose.y-last.y-dy,
                                 wrap_angle(pose.yaw-last.yaw-angle)])
            # Quan sát trực tiếp cả ba thành phần, H là ma trận đơn vị.
            gain = np.linalg.solve(pred+self._r, pred.T).T
            rest = np.eye(3) - gain
            delta = -rest @ residual
            covariance = rest @ pred @ rest.T + gain @ self._r @ gain.T
        if (not np.all(np.isfinite(delta)) or math.hypot(*delta[:2]) > .002
                or abs(delta[2]) > math.radians(.5)):
            self.reset()
            self._last = (t, pose, speed, pose)
            return
        self._p = covariance
        estimate = Pose(pose.x+float(delta[0]), pose.y+float(delta[1]),
                        wrap_angle(pose.yaw+float(delta[2])))
        self._last = (t, pose, speed, estimate)
        self.origin = (t, pose, estimate)
