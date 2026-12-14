"""Bám quỹ đạo FSD bằng vị trí C1 và ga trực tiếp của bo 1.13."""

from dataclasses import replace
import math

from autopark.application.fsd_localization import FsdPoseSource
from autopark.application.vehicle_link import DriveMode, LinkParams, VehicleLink, VehicleLinkError
from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.transport.loopback import FirmwareSerialLoopback
from autopark.transport.protocol import State
from autopark.safety.c1_guard import Body, blocked_by_c1
from autopark.transport.vehicle_io import send_manual_fraction


class FsdVehicleLink(VehicleLink):
    """Giữ trình tự START, C1, hạn lệnh, STOP/DISARM của VehicleLink.

    Chỉ thay nguồn tốc độ và cách chuyển yêu cầu của bộ bám sang lệnh bo.
    Không biến mức ga đặt hay góc servo đặt thành phép đo từ bánh xe.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Thử bù ga ở từng đoạn trên cổng nối tiếp giả có mô hình lực cản.
        self._segment_launch = self.virtual_board and isinstance(
            getattr(self.io, "transport", None), FirmwareSerialLoopback)
        self.throttle = LidarThrottle(launch_cap=LidarThrottle.LAUNCH_MAX,
                                      segment_launch=self._segment_launch)
        self._command_expires_at = None
        self._body = None
        self._straight_forward = False
        self.reverse_trial = False
        self.on_trial_end = None
        self._speed_sample_t = None

    def prepare_trajectory(self, trajectory):
        """Không suy chiều tiến/lùi từ đích: lấy chiều thực của đoạn đầu."""
        if not trajectory.points or trajectory.points[0].direction not in (-1, 1):
            raise VehicleLinkError("Thiếu chiều chạy của đoạn đầu")
        self._straight_forward = all(pt.direction == 1 and abs(pt.steer) < 1e-5
                                     for pt in trajectory.points)
        if self.reverse_trial:
            from autopark.application.straight_trial import straight_trial_matches
            if not straight_trial_matches(trajectory.points[0].pose, trajectory, True):
                raise VehicleLinkError("Bài lùi yêu cầu một đoạn thẳng 50 cm")
            # Bù từ 48% đến trần bám 52% theo mẫu C1 mới, chỉ cho bài lùi thẳng.
            self.throttle = LidarThrottle(segment_launch=True)

    @property
    def stop_distance_m(self):
        return self.throttle.stop_band

    def _profile_problems(self, hello):
        if not hello.manual_drive or hello.firmware_version != "1.13" or not math.isclose(hello.limits.max_speed_mps, 0.250):
            return ["Bám đường C1 cần bo ga trực tiếp 1.13, dải ga 250‰"]
        return []

    def _measured_speed(self, tel, sample=None):
        # Giữ đúng thời điểm mẫu đã cấp tốc độ cho bộ bám. Đọc lại latest()
        # khi gửi lệnh có thể lấy nhầm vòng kế tiếp đang đến từ luồng Pi.
        self._speed_sample_t = None
        if not self._pose_fresh(sample):
            return None
        v = sample.longitudinal_mps
        if v is None or not math.isfinite(v):
            return None
        self._speed_sample_t = sample.t
        return v

    def _start_motion(self, samples, sample, problems):
        if any(t.state != State.DISARMED or t.speed_ref_mps != 0 or t.effort != 0 for t in samples):
            problems.append("Bo phải DISARMED, ga trung tính")
        if any(t.steer_rad is None or not math.isfinite(t.steer_rad) for t in samples):
            problems.append("Thiếu phản hồi góc đặt servo")
        if any(t.imu is None or not math.isfinite(t.imu.gyro_z_rad_s) for t in samples):
            problems.append("Thiếu số đo BNO085 trước khi chạy")
        v = self._measured_speed(samples[-1], sample)
        return abs(v) if v is not None else math.nan

    def _pose_problems(self, sample, scenario, cfg):
        problems = super()._pose_problems(sample, scenario, cfg)
        if self._measured_speed(None, sample) != 0.0:
            problems.append("Chưa có chuỗi vị trí C1 đứng yên tại điểm xuất phát")
        return problems

    def _open_run(self, scenario, cfg, dt):
        if self.params.command_validity_s is None or not 0 < self.params.command_validity_s <= 0.25:
            raise VehicleLinkError("Thiếu hạn lệnh ga trực tiếp")
        if self.mode != DriveMode.VEHICLE_IO or not isinstance(self.pose_source, FsdPoseSource):
            raise VehicleLinkError("Thiếu nguồn định vị cục bộ FSD")
        self._body = Body.from_vehicle(cfg)
        if self.hardware_actuators and (not self.sensor_readiness_required or not self.borrowed):
            raise VehicleLinkError("Xe thật cần kết nối chung, kiểm định vị và IMU")
        if self.pose_source.estimator.hint != scenario.start:
            raise VehicleLinkError("Điểm xuất phát không thuộc bản đồ C1 đã chốt")
        if self.io.hello is None:
            raise VehicleLinkError("Chưa xác định phiên bản firmware")
        profile = self._profile_problems(self.io.hello)
        if profile:
            raise VehicleLinkError(profile[0])
        self.throttle.reset()
        self._speed_sample_t = None
        self._command_expires_at = None
        return super()._open_run(scenario, cfg, dt)

    def telemetry_fresh(self):
        # Không kết luận đã dừng từ vận tốc giữ lại lúc mất định vị.
        if not super().telemetry_fresh():
            return False
        try:
            return self._measured_speed(None, self.pose_source.latest()) == 0.0
        except Exception:
            return False

    def command(self, t, out, observed):
        scan = self.pose_source.last_scan
        # Khi có thể bù ga khởi hành, kiểm vùng dừng tới ngưỡng quá tốc.
        # Kiểm trước khi gửi lệnh, kể cả khi bộ bám mới yêu cầu bò chậm.
        sweep = out
        if ((self._segment_launch and out.target_speed != 0) or (self.reverse_trial and out.target_speed < 0)
                or (self._straight_forward and out.target_speed > 0)):
            reserve = (self.throttle.overspeed if self._segment_launch or self.throttle.launch_available
                       else self.throttle.speed_cap)
            sweep = replace(out, target_speed=math.copysign(max(abs(out.target_speed), reserve), out.target_speed))
        if scan is None or blocked_by_c1(
            scan, self.pose_source.config.mount, self._body, sweep, observed,
            latency_s=self.params.pose_age_limit_s, decel_mps2=self.throttle.coast_decel,
        ):
            self._halted = True
            return self._link_event(t, "C1_OBSTACLE", "C1: thiếu vòng quét hoặc có vật cản trên đường")
        return super().command(t, out, observed)

    def _send_target(self, t, out, observed):
        now = self.io.now()
        if self._command_expires_at is not None and now >= self._command_expires_at:
            raise ControlStop("C1_COMMAND_GAP", "Nhịp điều khiển C1 bị gián đoạn")
        if abs(out.lateral_error) > 0.06 or abs(out.heading_error) > math.radians(18):
            raise ControlStop("C1_OFF_PATH", "Xe lệch đường, cần lập lại đường")
        aligned = abs(out.target_steer - observed.steer) <= math.radians(3)
        straight = self._straight_forward and max(abs(out.target_steer), abs(observed.steer)) <= math.radians(3)
        reverse_start = (self.reverse_trial and out.target_speed < 0
                         and max(abs(out.target_steer), abs(observed.steer)) <= math.radians(3))
        launch = out.phase == "TRACK" and (straight or reverse_start or self._segment_launch and aligned)
        fraction = self.throttle.update(
            out.target_speed, observed.speed, out.distance_to_end, now,
            stationary=observed.speed == 0.0,
            launch_sample_t=self._speed_sample_t if launch else None,
        )
        note = f"C1 · ga {fraction:+.1%}"
        if self.throttle.launch_extra > 0:
            note += f" · khởi hành +{self.throttle.launch_extra * 100:.1f} điểm %"
        validity = self.params.command_validity_s
        if abs(fraction) > self.throttle.throttle_cap or (self.reverse_trial and self.throttle.launch_extra > 0):
            # Nếu mất liên lạc, bo chỉ giữ lệnh vượt mức bám trong tối đa 5 nhịp 50 Hz.
            validity = min(validity, .10)
        seq = send_manual_fraction(self.io, fraction, out.target_steer, validity_s=validity)
        self._command_expires_at = now + validity
        return seq, note

    def _on_telemetry(self, frames):
        before = len(self.telemetry_rows)
        super()._on_telemetry(frames)
        for row in self.telemetry_rows[before:]:
            row["speed_ref_mps"] = ""   # trường cũ trên dây là mức ga, không phải m/s

    def end_run(self, t, outcome, reason):
        active = self._running
        super().end_run(t, outcome, reason)
        if active and self.on_trial_end is not None:
            callback, self.on_trial_end = self.on_trial_end, None
            result = dict(self.result, disarm_ack=self._end_disarmed)
            callback(result, tuple(self.command_rows), tuple(self.event_rows))

    def close(self):
        try:
            if self._running and self.on_trial_end is not None:
                t = self.command_rows[-1]["t_session"] if self.command_rows else 0.
                self.end_run(t, "CLOSED", "Đóng ứng dụng trong lượt thử")
        finally:
            super().close()

    def describe(self):
        return {**super().describe(), "motion_source": "c1_local_map", "actuation": "manual_fraction"}


def borrow_fsd_link(connection, owner, source: FsdPoseSource) -> FsdVehicleLink:
    """Mượn đúng một lần; trả lại kể cả khi dựng liên kết lỗi."""
    if source is None or not source.available:
        raise VehicleLinkError(source.reason if source is not None else "Chờ định vị trên bản đồ C1")
    io = connection.acquire_autopark(owner)
    try:
        observer = connection.shared_sensor_monitor
        params = replace(LinkParams.for_pi(source.config.max_pose_age_s), predict_with_gyro=False,
                         max_pose_age_s=source.config.max_pose_age_s)
        return FsdVehicleLink.shared(
            DriveMode.VEHICLE_IO, io, lambda: connection.release_autopark(owner),
            pose_source=source, params=params,
            telemetry_observer=observer.ingest if observer is not None else None)
    except Exception:
        connection.release_autopark(owner)
        raise
