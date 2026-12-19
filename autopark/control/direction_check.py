"""Kiểm dấu vận tốc khi C1 gần ngưỡng nhiễu, không điều khiển bo."""
from dataclasses import dataclass, replace
from math import inf, isfinite, radians
from autopark.domain.types import Pose

WAIT, RESUME, STOP = "WAIT", "RESUME", "STOP"


@dataclass(frozen=True)
class RawC1:
    stamp: float
    pose: Pose
    speed: float


def neutral_scan_deadline(stamp, pose_limit, previous_expiry, *, local_pi):
    """Dành thêm một vòng C1 cho gói trung tính duy nhất khi Pi đang khớp.

    Không dùng hạn này cho lệnh kéo. Hạn đang có trên bo luôn chặn trên.
    """
    return min(previous_expiry, stamp + pose_limit + (.180 if local_pi else .080))


@dataclass(frozen=True)
class BrakeSettle:
    """Quan sát khi bo đã nhả ga gần cuối chặng. Không có nhánh cấp ga."""
    origin: RawC1
    last: RawC1
    until: float

    def observe(self, sample, gyro, now):
        # C1 cần một cửa sổ 400 ms để xác nhận đứng yên. Giới hạn riêng
        # cả dịch chuyển tích lũy và từng khoảng, không trượt hạn theo mẫu.
        if (not isfinite(now) or now >= self.until or not 0. <= now - sample.stamp <= .250
                or not isfinite(sample.speed) or abs(sample.speed) > .060):
            return None
        if sample.stamp == self.last.stamp:
            return self if sample == self.last else None
        dt = sample.stamp - self.last.stamp
        if gyro is None or not isfinite(gyro) or not .075 <= dt <= .150:
            return None
        yaw = self.last.pose.heading_error_to(sample.pose)
        if not (self.origin.pose.distance_to(sample.pose) <= .010
                and self.last.pose.distance_to(sample.pose) <= min(.006, .060 * dt)
                and abs(self.origin.pose.heading_error_to(sample.pose)) <= radians(1.)
                and abs(gyro) <= radians(1.) and abs(yaw-gyro) <= radians(1.)):
            return None
        return replace(self, last=sample)


@dataclass(frozen=True)
class DirectionCheck:
    # FsdVehicleLink tạo một lần mỗi chặng, gọi khi ngược dấu hoặc đang WAIT.
    direction: int
    pair: tuple[RawC1, RawC1] | None = None
    started: float = -inf
    until: float = inf
    last_now: float = -inf
    closed: bool = False

    # a, b là hai vòng C1 gốc liên tiếp, giữ nguyên cặp khi đọc lặp.
    # gyro_rad lấy từ GyroMotion.angle(a.stamp, b.stamp) của BNO085 thật.
    # action, check = check.step(...) với deadline là hạn tuyệt đối hiện có.
    # WAIT gửi ga 0, STOP chốt dừng, RESUME chỉ xét bám qua các chốt cũ.
    def step(self, a, b, *, now, deadline, phase, moved, stationary,
             target_mps, imu_ok, gyro_rad):
        done = replace(self, closed=True)
        stop = STOP, done
        d = self.direction
        if (self.closed or phase != "TRACK" or moved is not True or (self.pair is None and stationary is not False)
                or imu_ok is not True or type(d) is not int or d not in (-1, 1)
                or not all(isinstance(c, RawC1) and isinstance(c.pose, Pose) for c in (a, b))):
            return stop
        values = (now, deadline, target_mps, gyro_rad, a.stamp, b.stamp, a.speed, b.speed,
                  a.pose.x, a.pose.y, a.pose.yaw, b.pose.x, b.pose.y, b.pose.yaw)
        if not all(type(v) in (int, float) and isfinite(v) for v in values):
            return stop
        dt = b.stamp - a.stamp
        until = min(deadline, self.until, now + .220)
        if (not .075 <= dt <= .150 or not b.stamp <= now < until or now < self.last_now
                or now-b.stamp > .250
                or d * target_mps <= 0 or max(abs(a.speed), abs(b.speed)) >= .24
                or not isfinite(b.pose.yaw - a.pose.yaw)):
            return stop
        dx, dy = a.pose.to_body(b.pose.x, b.pose.y)
        yaw = a.pose.heading_error_to(b.pose)
        along = d * dx
        # Một sai lệch lớn giữa góc từ gyro và C1 luôn dẫn tới dừng.
        if (abs(dy) > .004 or a.pose.distance_to(b.pose) >= .24 * dt
                or max(abs(yaw), abs(gyro_rad)) > radians(3) or abs(yaw - gyro_rad) > radians(1)):
            return stop
        if self.pair is None:
            if (not -.020 <= d * b.speed < -.010 or d * a.speed < -.010
                    or along < -.020 * dt or now - b.stamp > .120):
                return stop
            return WAIT, replace(self, pair=(a, b), started=now, until=until, last_now=now)
        if (a, b) == self.pair:
            return WAIT, replace(self, until=until, last_now=now)
        if (a != self.pair[1] or now-b.stamp > .120 or d*b.speed < -.010
                or along < -.020*dt):
            return stop
        # Vòng đầu có thể còn chứa dư âm của bộ lọc. Chờ ở ga 0,
        # tuyệt đối không dùng riêng gyro để kết luận chiều tịnh tiến.
        if (b.stamp > self.started and d*b.speed > .010 and along >= .002
                and abs(dy) <= .35*along):
            return RESUME, done
        return WAIT, replace(self, pair=(a, b), until=until, last_now=now)
