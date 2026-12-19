"""Bám quỹ đạo FSD bằng vị trí C1 và ga trực tiếp của bo 1.13."""

from collections import deque
from contextlib import nullcontext
from dataclasses import replace
import math
import time

from autopark.application.fsd_localization import FsdPoseSource
from autopark.application.straight_trial import straight_trial_matches
from autopark.application.vehicle_link import (
    DriveMode, LinkParams, POSE_OK, VehicleLink, VehicleLinkError, WaitingForPose,
)
from autopark.control import ControlStop
from autopark.control.drive_math import THROTTLE_STEP_PERCENT, throttle_step
from autopark.control.direction_check import (
    BrakeSettle, DirectionCheck, RawC1, WAIT, STOP, neutral_scan_deadline,
)
from autopark.control.imu_motion import GyroMotion, LongitudinalMotion, advance_with_gyro, decel_speed
from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.parking_progress import raw_remaining
from autopark.transport.loopback import FirmwareSerialLoopback
from autopark.transport.protocol import Fault, State
from autopark.transport.ssh_serial import SshSerialPort
from autopark.safety.c1_guard import Body, check_c1_corridor
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.vehicle_io import VehicleIOError, send_manual_fraction


class FsdVehicleLink(VehicleLink):
    """Giữ trình tự START, C1, hạn lệnh, STOP/DISARM của VehicleLink.

    Chỉ thay nguồn tốc độ và cách chuyển yêu cầu của bộ bám sang lệnh bo.
    Không biến mức ga đặt hay góc servo đặt thành phép đo từ bánh xe.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Thử bù ga ở từng đoạn trên cổng nối tiếp giả có mô hình lực cản.
        self._loopback_legs = False
        self._segment_launch = self.virtual_board and isinstance(
            getattr(self.io, "transport", None), FirmwareSerialLoopback)
        self.throttle = LidarThrottle(launch_cap=LidarThrottle.LAUNCH_MAX,
                                      segment_launch=self._segment_launch)
        self._command_expires_at = None
        self._last_wire = 0.
        self._first_track_at = None
        self._running_seen = False
        self._curve_wait_ms = 0.
        self._recovery_clear = False
        self._boost_guard_until = -math.inf
        self._body = None
        self._straight_forward = False
        self.reverse_trial = False
        self._curve_legs = frozenset()
        self._forward_curve_legs = frozenset()
        self._curve_sample = None
        self._curve_fraction = None
        self._curve_blocked = False
        self._control_trace = []
        self._publication_delays = []
        self._terminal_gap_ms = None
        self._parking_path = None
        self._leg_directions = ()
        self._active_leg = -1
        self._neutral_seqs = deque(maxlen=16)
        self._finish_requested_at = None
        self._raw_observation = self._previous_c1 = None
        self._projection_guard = 0.
        self._direction_check = self._direction_last = None
        self._brake_settle = None
        self.parking_demo = False
        self.drive_profile = self.rolling_map = None
        self.reverse_gains = None
        self.forward_gains = None
        self.calibrating = False
        self._demo_assist = False
        self.on_trial_end = None
        self._control_cancel = None
        self._speed_sample_t = self._waiting_stamp = self._yielded_stamp = None
        self._last_sweep = None
        self._cusp_stop = None
        self.steering_deadband = (0., 0.)
        self.gyro_motion = GyroMotion()
        self.longitudinal = LongitudinalMotion()
        self.accel_updates = 0
        self.imu_pose_updates = self.ekf_pose_updates = 0

    # Chủ phiên trên Pi đặt cờ này sau khi chiếm cổng USB độc quyền.
    local_pi = False
    start_permitted = None

    @property
    def needs_control_loop(self):
        """Cổng Pi thật dùng đồng hồ độc lập với nhịp Qt."""
        return self.realtime and (self.local_pi or isinstance(getattr(self.io, "transport", None), SshSerialPort))

    def prepare_trajectory(self, trajectory):
        """Không suy chiều tiến/lùi từ đích: lấy chiều thực của đoạn đầu."""
        self._parking_path = None
        self._leg_directions = ()
        self._active_leg = -1
        self._curve_legs = frozenset()
        self._forward_curve_legs = frozenset()
        self._demo_assist = False
        if not trajectory.points or trajectory.points[0].direction not in (-1, 1):
            raise VehicleLinkError("Thiếu chiều chạy của đoạn đầu")
        self.steering_deadband = (.003, math.radians(.7)) if trajectory.n_cusps == 0 else (0., 0.)
        self._straight_forward = all(pt.direction == 1 and abs(pt.steer) < 1e-5
                                     for pt in trajectory.points)
        if self.reverse_trial and (self.parking_demo or not straight_trial_matches(
                trajectory.points[0].pose, trajectory, True)):
            raise VehicleLinkError("Bài lùi yêu cầu một đoạn thẳng 50 cm")
        self._demo_assist = self.parking_demo and not self.reverse_trial and 0 < trajectory.length
        # Bo mô phỏng nhiều chặng cũng có C1, ga thực trên bo giả và
        # quỹ đạo đầy đủ. Dùng cùng phép đo tiến độ sau khi hãm.
        self._loopback_legs = self._segment_launch and len(trajectory.segments) > 1
        if self._loopback_legs:
            self._parking_path = trajectory
        if self._demo_assist or self.reverse_trial or self.hardware_actuators:
            self._leg_directions = self._directions(trajectory)
            self.throttle = LidarThrottle.parking(self._leg_directions, reverse_trial=self.reverse_trial)
            if not self.reverse_trial:
                self._curve_legs = self.throttle.reverse_curve_legs(trajectory)
                self._forward_curve_legs = self.throttle.forward_curve_legs(trajectory)
            self._parking_path = trajectory
            self.calibrating = getattr(trajectory, "source_id", None) == "drive_calibration"
        else:
            forward_trial = self._straight_forward and straight_trial_matches(
                trajectory.points[0].pose, trajectory, False)
            self.throttle = LidarThrottle(launch_cap=LidarThrottle.LAUNCH_MAX,
                                          segment_launch=self._segment_launch,
                                          forward_handoff=forward_trial)

    @staticmethod
    def _directions(trajectory):
        """Một chặng liên tục chỉ có một chiều. Không tin dấu từ đích kéo tay."""
        points = trajectory.points
        first = 0
        directions = []
        for segment, (a, b) in enumerate(trajectory.segments):
            if a != first or not 0 <= a < b < len(points):
                raise VehicleLinkError("Ranh giới chặng không hợp lệ")
            direction = points[a].direction
            if (direction not in (-1, 1) or directions and directions[-1] == direction
                    or any(pt.direction != direction or pt.segment != segment for pt in points[a:b+1])):
                raise VehicleLinkError("Chiều chạy không khớp chặng")
            directions.append(direction)
            first = b + 1
        if not directions or first != len(points):
            raise VehicleLinkError("Thiếu chặng chạy")
        return tuple(directions)

    @property
    def demo_assist_active(self):
        return self._demo_assist

    hold_final_stop = True

    @property
    def reverse_load_reserve_m(self):
        return self.throttle.launch_stop_reserve_m

    @property
    def stop_distance_m(self):
        return self.throttle.stop_band

    def _profile_problems(self, hello):
        if not hello.manual_drive or hello.firmware_version != "1.13" or not math.isclose(hello.limits.max_speed_mps, 0.250):
            return ["Bám đường C1 cần bo ga trực tiếp 1.13, dải ga 250‰"]
        return []

    def _pose(self, use, t):
        sample, now, row = super()._pose(use, t)
        # estimate() có thể đọc vòng mới giữa hai nhịp. Chỉ observe() được
        # gắn dấu thời gian cho quyết định ga của chính nhịp điều khiển đó.
        if use == "observe":
            valid = (sample is not None and sample.status == POSE_OK
                     and sample.longitudinal_mps is not None and math.isfinite(sample.longitudinal_mps))
            self._speed_sample_t = sample.t if valid else None
            if not valid or sample.simulated:
                self._previous_c1 = None
            elif self._raw_observation is not None and sample.t > self._raw_observation.t:
                self._previous_c1 = self._raw_observation
            self._projection_guard = 0.
            self._raw_observation = sample if valid else None
            if valid and self.local_pi and not sample.simulated:
                self.longitudinal.observe(sample.t, sample.longitudinal_mps, sample.pose)
            else:
                self.longitudinal.reset_motion()
        return sample, now, row

    def _measured_speed(self, tel, sample=None):
        if not self._pose_fresh(sample):
            return None
        v = sample.longitudinal_mps
        if v is None or not math.isfinite(v):
            return None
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
        if self.throttle.adaptive_parking or self.reverse_trial:
            path = self._parking_path
            if (path is None or not path.valid or path.points[0].pose.distance_to(scenario.start) > 1e-6
                    or abs(path.points[0].pose.heading_error_to(scenario.start)) > 1e-6
                    or self._directions(path) != self._leg_directions
                    or self.throttle.reverse_trial != self.reverse_trial
                    or self.reverse_trial and (self.parking_demo or not straight_trial_matches(scenario.start, path, True))):
                raise VehicleLinkError("Quỹ đạo không khớp điểm xuất phát C1 hoặc chiều chạy")
            self._active_leg = -1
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
        self.throttle.rolling_map = self.rolling_map if self.local_pi and not self.calibrating else None
        self._curve_sample = self._curve_fraction = None
        self._curve_blocked = False
        self._control_trace.clear()
        self._publication_delays.clear()
        self._terminal_gap_ms = None
        self._neutral_seqs.clear()
        self._finish_requested_at = None
        self._raw_observation = self._previous_c1 = None
        self._projection_guard = 0.
        self._direction_check = self._direction_last = None
        self._brake_settle = None
        self._speed_sample_t = self._waiting_stamp = self._yielded_stamp = None
        self._last_sweep = None
        self._cusp_stop = None
        self._command_expires_at = None
        self._last_wire = 0.
        self._first_track_at = None
        self._running_seen = False
        self._boost_guard_until = -math.inf
        self.imu_pose_updates = self.ekf_pose_updates = 0
        self.accel_updates = 0
        self.longitudinal.reset_motion()
        world = super()._open_run(scenario, cfg, dt)
        self.gyro_motion.reset()
        if self.params.predict_pose and self.params.predict_with_gyro:
            self.pose_source.gyro_angle = self.gyro_motion.angle
        return world

    def coast_confirmed(self, segment):
        """Chỉ xét đoạn trùng sau khi chặng này đã lăn, nhả ga và dừng hẳn."""
        raw = self._raw_observation
        braking = self.throttle.braking_since
        return (((self.local_pi and self.throttle.adaptive_parking) or self._loopback_legs)
                and not self.calibrating
                and segment == self._active_leg and self.throttle.leg_moved
                and braking is not None and self._pose_fault is None and self._waiting_stamp is None
                and raw is not None and not raw.simulated and raw.status == POSE_OK
                and raw.t == self._speed_sample_t and raw.t > braking and raw.longitudinal_mps == 0.
                and 0. <= self.io.now()-raw.t <= self.params.pose_age_limit_s
                and self._confirmed_neutral())

    def turn_measurement(self, observed):
        sample = self._raw_observation
        if (not self.params.predict_with_gyro or sample is None or sample.status != POSE_OK
                or sample.t != self._speed_sample_t or self._waiting_stamp is not None
                or not 0 <= self.io.now() - sample.t <= self.params.pose_age_limit_s):
            return None
        return sample.t, sample.pose, sample.longitudinal_mps, observed.steer, self.gyro_motion.angle

    def _project_pose(self, sample, speed, steer, age, tel):
        # Giữ nguyên dấu giờ C1. Gia tốc chỉ chỉnh độ dời ngắn hạn khi
        # hướng lắp đã được xác nhận trên chính chặng đang chạy.
        predicted = self.longitudinal.predict(sample.t, speed, sample.t + age)
        if predicted is not None:
            speed = .5*(speed+predicted)
        original = speed
        if self.local_pi and sample is self._raw_observation and not sample.simulated:
            speed = decel_speed(self._previous_c1, sample, original, age)
            # Giữ biên dự phòng của bước dự báo cũ khi kiểm hãm và bù tải.
            self._projection_guard = abs(original-speed)*age
        if self.params.predict_with_gyro and tel.imu is not None and abs(original) > .02:
            turns = self.gyro_motion.turns(sample.t, sample.t + age)
            if turns is not None:
                origin = self.pose_source.prediction_origin(sample)
                if origin is not sample.pose:
                    self.ekf_pose_updates += 1
                pose = advance_with_gyro(origin, speed, turns)
                self.imu_pose_updates += 1
                mean_steer = math.atan(self._wheelbase * sum(delta for _, delta in turns) / (original * age))
                return pose, mean_steer
        return integrate_bicycle(sample.pose, speed, steer, age, self._wheelbase), steer

    def telemetry_fresh(self):
        # Không kết luận đã dừng từ vận tốc giữ lại lúc mất định vị.
        if not super().telemetry_fresh():
            return False
        if self._finish_requested_at is not None and not self._halted and not self._confirmed_neutral():
            return False
        try:
            # Kiểm trạng thái không thay mẫu vận tốc đã chọn cho lệnh tiếp theo.
            sample = self.pose_source.latest()
            return self._pose_fresh(sample) and sample.longitudinal_mps == 0.0
        except Exception:
            return False

    def _confirmed_neutral(self, tel=None):
        # ESP32 có thể còn báo ga 0 của nhịp trước khi lệnh kéo mới tới bo.
        if tel is None:
            tel = self.io.latest()
        return bool(tel and tel.stamp.valid and tel.last_cmd_seq in self._neutral_seqs
                    and 0 <= self.io.now() - tel.stamp.t <= self.params.max_state_age_s
                    and tel.speed_ref_mps == 0 and tel.effort == 0)

    def _await_first_running(self, deadline):
        """Chỉ thu phản hồi đầu chặng, không phát lại ga hay gia hạn gói."""
        if self._first_track_at is None or self._running_seen:
            return
        # 08:34:27, hai khung ARMED vẫn mang số lệnh cũ khi C1 đang
        # khớp. Đợi trong ngân sách sẵn có, tối đa hai chu kỳ phản hồi.
        tel = self.io.latest()
        period = self.io.hello.telemetry_period_s
        end = min(deadline, self._first_track_at + min(.050, 2*period))
        wall_end = time.monotonic() + max(0., end-self.io.now())
        while (tel is not None and tel.state == State.ARMED and not self._running_seen
               and tel.last_cmd_seq not in self._run_cmd_seqs and tel.effort == tel.speed_ref_mps == 0.
               and tel.stamp.valid and tel.fault == Fault.NONE and tel.link_ok and not tel.estop_input
               and tel.imu is not None and math.isfinite(tel.imu.gyro_z_rad_s)
               and tel.steer_rad is not None and math.isfinite(tel.steer_rad)
               and 0 <= self.io.now()-tel.stamp.t <= self.params.max_state_age_s):
            left = min(end-self.io.now(), wall_end-time.monotonic())
            if left <= 0.:
                break
            time.sleep(min(.001, left))
            self.refresh()
            if self._pending or self._halted or not self._running:
                raise ControlStop("C1_WAIT_EVENT", "Bo có sự kiện khi chờ xác nhận chạy")
            tel = self.io.latest()
        if tel is not None and tel.state == State.RUNNING and tel.last_cmd_seq not in self._run_cmd_seqs:
            raise ControlStop("STALE_TELEMETRY", "Phản hồi chạy không khớp lệnh của lượt này")

    def _wait_curve_publication(self):
        """Chỉ chờ vòng C1 đang khớp, không phát lại hay gia hạn lệnh cũ."""
        self._curve_wait_ms = 0.
        stamp, expiry = self._speed_sample_t, self._command_expires_at
        starting = self.throttle.launch_available and self.throttle.launch_extra > 0
        compensating = self._curve_fraction is not None
        if (not self._running or self._halted or self._pending or self.observe_only
                or self._pose_fault is not None or self._waiting_stamp is not None
                or not self.throttle.adaptive_parking or self.reverse_trial
                or self._last_sweep is None
                or stamp is None or stamp != self._curve_sample or expiry is None):
            return
        # 10:07, mức giữ lăn giảm 5 điểm khi vòng kế đang khớp dù
        # bánh vẫn bẻ. Giữ nguyên quỹ đạo và hạn lệnh trong lúc chờ.
        # Không cần chờ trên đường thẳng, khi đã dừng hoặc gần điểm hãm.
        rolling = False
        if not compensating and not starting:
            sweep, vehicle = self._last_sweep
            rolling = self._curve_window(sweep, vehicle)
            if not rolling:
                return
        now, limit = self.io.now(), self.params.pose_age_limit_s
        gap = self.throttle.LAUNCH_SAMPLE_GAP_S
        entry = self.throttle.CURVE_ENTRY_AGE_S
        # 09:01:09, mẫu vượt mốc 120 ms ngay trong lúc tính lệnh.
        # Đón vòng đang khớp trước mốc này, thay vì đợi đến sát 150 ms.
        # Khi chạy thật, chừa cả hai nhịp 50 Hz cho kiểm và gửi.
        # Lượt 11:08:24, riêng một nhịp chờ và kiểm đã vượt 100 ms.
        age = now - stamp
        if not entry - .005 <= age < limit:
            return
        wait_budget = .055 if starting else (.020 if age < gap - .010 else .010)
        dispatch_reserve = .040 if self.needs_control_loop else .020
        if self.needs_control_loop:
            if not starting and age >= gap:
                return
            # Chỉ nhường một phần nhỏ của chu kỳ 20 ms cho vòng kế.
            # Chờ bo chuyển ARMED sang RUNNING có hạn riêng bên dưới.
            wait_budget = min(wait_budget, .005)
        deadline = min(now + wait_budget, expiry - dispatch_reserve, stamp + limit)
        if deadline <= now:
            return
        active = self.pose_source.active_successor(stamp, entry, gap)
        if active is None:
            return
        done, candidate = active
        if starting:
            # Lệnh 3016 đã gửi được 11 ms nhưng phản hồi 20 ms vẫn
            # thuộc lượt trước. Không dùng hạn chờ khớp C1 cho phản hồi bo.
            self._await_first_running(min(expiry-dispatch_reserve, stamp+limit, candidate+entry))
        self._check_wait_corridor()
        left = min(deadline, candidate + entry) - self.io.now()
        if left > 0:
            # Khi C1 khớp mất 60–85 ms, thoát ngay sau lần chờ
            # đầu tạo nhịp ga thấp giữa hai vòng dù gói cũ còn hạn.
            # Chỉ chờ cùng sự kiện, đọc lại bo và hành lang mỗi lát.
            # Không được chờ qua hạn gói, tuổi tư thế hay vùng hãm.
            split = (not starting and (self._curve_fraction is not None or rolling)
                     and self._last_sweep[0].distance_to_end > self.throttle.launch_stop_reserve_m)
            # Nếu vòng C1 còn đang khớp, trở về nhịp điều khiển bình
            # thường trên mẫu còn hạn thay vì đợi tới sát hạn lệnh.
            budget_s = .005 if self.needs_control_loop else .055
            end = min(expiry-dispatch_reserve, stamp+limit, candidate+entry, now+budget_s)
            self._check_pi_permission()
            published = done.wait(max(0., min(left, end-self.io.now())))
            self._check_pi_permission()
            if starting or wait_budget > .010 or split:
                self.refresh()
                if self._pending or self._halted:
                    raise ControlStop("C1_WAIT_EVENT", "Bo có sự kiện khi chờ vòng C1")
                self._check_wait_corridor()
            else:
                self._waiting_feedback()
            for _ in range(5):
                if published or not split:
                    break
                active = self.pose_source.active_successor(stamp, entry, gap)
                if active is None or active[0] is not done:
                    break
                budget = min(.010, end-self.io.now())
                if budget <= 0.:
                    break
                published = done.wait(budget)
                self._check_pi_permission()
                self.refresh()
                if self._pending or self._halted:
                    raise ControlStop("C1_WAIT_EVENT", "Bo có sự kiện khi đợi kết quả khớp C1")
                self._check_wait_corridor()
            self._curve_wait_ms = (self.io.now()-now)*1000
            if self.io.now() >= expiry:
                raise ControlStop("C1_COMMAND_GAP", "Hết hạn lệnh khi chờ công bố C1")

    @property
    def waiting_for_pose(self):
        return self._waiting_stamp is not None and self._running and not self._halted

    def wait_timings(self):
        """Chỉ thống kê sau khi đã dừng. Không tính thời gian DISARM vào độ trễ gửi."""
        delays = sorted(self._publication_delays)
        return dict(c1_wait_samples=len(delays), terminal_gap_ms=self._terminal_gap_ms,
                    publish_to_observe_ms_max=max(delays, default=None),
                    publish_to_observe_ms_p95=delays[(95*len(delays)-1)//100] if delays else None)

    def observe(self, t):
        try:
            self._wait_curve_publication()
        except (ControlStop, VehicleIOError, ValueError) as exc:
            self._halted = True
            return None, self._link_event(t, getattr(exc, "code", "SEND_FAILED"), str(exc))
        observed, problem = super().observe(t)
        # Worker có thể vừa công bố trong lúc đọc. Trước khi tính lái
        # được phép đọc lại một lần duy nhất, kèm mọi kiểm tra ban đầu.
        if (self.local_pi and problem is not None and problem.code == "STALE_POSE"
                and self._new_pose_available(self._speed_sample_t)):
            observed, problem = super().observe(t)
        if self.local_pi and self.waiting_for_pose and problem is None:
            pair = getattr(self.pose_source, "published_sample", None)
            if pair and pair[0] == self._speed_sample_t and pair[0] > self._waiting_stamp:
                self._publication_delays.append(round((self.io.now()-pair[1])*1000., 3))
        if problem is not None and problem.code == "STALE_POSE":
            try:
                self._wait_for_scan(t)
            except (ControlStop, VehicleIOError, ValueError) as exc:
                self._halted = True
                return None, self._link_event(t, getattr(exc, "code", "SEND_FAILED"), str(exc))
        return observed, problem

    def _waiting_feedback(self):
        tel = self.io.latest()
        if (tel is None or not tel.stamp.valid or tel.fault != Fault.NONE
                or not tel.link_ok or tel.estop_input):
            raise ControlStop("STALE_TELEMETRY", "Phản hồi bo không hợp lệ khi chờ C1")
        if tel.state != State.RUNNING:
            raise ControlStop("STALE_TELEMETRY", f"Chờ C1 nhưng bo báo {tel.state.name}, cần RUNNING")
        if tel.steer_rad is None or not math.isfinite(tel.steer_rad):
            raise ControlStop("STALE_TELEMETRY", "Thiếu phản hồi góc lái khi chờ C1")
        if tel.imu is None or not math.isfinite(tel.imu.gyro_z_rad_s):
            raise ControlStop("STALE_TELEMETRY", "Thiếu dữ liệu con quay khi chờ C1")
        if not 0 <= self.io.now() - tel.stamp.t <= self.params.max_state_age_s:
            raise ControlStop("STALE_TELEMETRY", "Phản hồi bo hết hạn khi chờ C1")
        return tel

    def _check_wait_corridor(self, previous=None):
        # Chỉ dùng hành lang trước để kiểm tra vật cản trên vòng thô mới.
        sweep, vehicle = self._last_sweep if previous is None else previous
        tel = self._waiting_feedback()
        issue = check_c1_corridor(
            self.pose_source.last_scan, self.pose_source.config.mount, self._body,
            sweep, replace(vehicle, steer=tel.steer_rad), latency_s=self.params.pose_age_limit_s,
            decel_mps2=self.throttle.coast_decel)
        if issue is not None:
            raise ControlStop(issue.code, issue.message)
        return tel

    def fresh_pose_due(self, period):
        """Gói giữ bù sắp hết hạn. Chỉ đón nhịp sớm nếu C1 đã công bố vòng mới."""
        expiry, stamp = self._command_expires_at, self._speed_sample_t
        if (not self.local_pi or stamp is None or expiry is None or self._waiting_stamp is not None
                or not self._running or self._halted or self._pending or self._last_sweep is None):
            return False
        now = self.io.now()
        # Đón đúng vòng vừa công bố trước khi phải trả ga về nền hoặc
        # chạm hạn tư thế. Không khởi động thêm nhịp cho cùng dấu giờ.
        age = now-stamp
        near_pose = age >= self.params.pose_age_limit_s - period
        near_boost = self.throttle.last_boost and age >= self.throttle.CURVE_ENTRY_AGE_S - period
        if now >= expiry or not (near_pose or near_boost or expiry-now <= 2*period):
            return False
        sample = self.pose_source.latest()
        limit = self.params.pose_age_limit_s if near_pose else self.throttle.CURVE_ENTRY_AGE_S
        return bool(sample is not None and sample.status == POSE_OK and not sample.simulated
                    and sample.t > stamp and 0. <= self.io.now()-sample.t <= limit)

    def _retry_pi_observation(self, t, stamp, out, observed, fraction):
        """Hủy phép tính bù vừa quá hạn trên Pi. Không gửi hay gia hạn lệnh."""
        previous = self._curve_fraction
        expiry = self._command_expires_at
        if (not self.local_pi or not self._running or self._halted or self._pending
                or self._waiting_stamp is not None or self._pose_fault is not None
                or previous is None or previous*fraction <= 0. or expiry is None
                or not self.start_permitted or not self.start_permitted()
                or self._last_sweep is None or self._last_sweep[0].segment != out.segment
                or out.distance_to_end <= self.throttle.rolling_stop_reserve_m
                or abs(observed.speed) <= self.throttle.motion_eps
                or out.target_speed*observed.speed <= 0.):
            return
        entry = self.throttle.CURVE_ENTRY_AGE_S
        gap = self.throttle.LAUNCH_SAMPLE_GAP_S
        now = self.io.now()
        deadline = min(expiry-.020, stamp+self.params.pose_age_limit_s, now+.020)
        active = None
        if now + .040 < expiry:
            active = self.pose_source.active_successor(stamp, entry, gap)
            if active is not None:
                deadline = min(deadline, expiry-.040, active[1]+entry)
        if self.io.now() >= deadline:
            return
        if active is not None:
            self._check_wait_corridor()
            done, _ = active
            left = deadline - self.io.now()
            if left <= 0.:
                return
            done.wait(min(left, .010))
        sample = self.pose_source.latest()
        if (sample is None or sample.status != POSE_OK or sample.simulated
                or sample.longitudinal_mps is None or not math.isfinite(sample.longitudinal_mps)
                or sample.longitudinal_mps*out.target_speed <= 0.
                or abs(sample.longitudinal_mps) > self.throttle.overspeed
                or not 0 < sample.t-stamp <= gap):
            return
        self._check_wait_corridor()
        now = self.io.now()
        if (now >= deadline or not 0 <= now-sample.t <= entry or not self.start_permitted()):
            return
        self._waiting_stamp = stamp
        self.suggestion = None
        self.command_rows.append(self._command_row(
            t, "C1_RESAMPLE", False, None, 0., observed.steer, out, observed,
            "Đã bỏ lệnh bù, tính lại trên vòng C1 vừa công bố"))
        raise WaitingForPose

    def _check_pi_permission(self):
        if self.local_pi and (self.start_permitted is None or not self.start_permitted()
                              or (self._control_cancel is not None and self._control_cancel.is_set())):
            raise ControlStop("FSD_UI_TIMEOUT", "Pi đã nhận DỪNG hoặc mất liên lạc")

    def _scan_wait_deadline(self, stamp):
        return neutral_scan_deadline(stamp, self.params.pose_age_limit_s,
                                     self._command_expires_at, local_pi=self.local_pi)

    def _check_cusp_wait(self, stamp):
        """Kiểm lại điểm đổi chiều trên vòng thô mới, không phát lệnh."""
        stop, vehicle, seq, deadline = self._cusp_stop
        raw = self._raw_observation
        if (stamp != self._curve_sample or self._waiting_stamp not in (None, stamp)
                or stop.segment != self._active_leg or self._pose_fault is not None
                or raw is None or raw.status != POSE_OK or raw.simulated
                or raw.t != self._speed_sample_t or raw.longitudinal_mps is None
                or not 0. <= raw.longitudinal_mps * self._leg_directions[stop.segment] <= self.throttle.speed_cap):
            raise ControlStop("STALE_POSE", "Chưa xác nhận được đà trôi tại điểm dừng")
        self._check_pi_permission()
        # Giữ chiều chặng cũ chỉ để kiểm vùng trôi, cả khi vận tốc đã về 0.
        # Mức dự phòng bù vẫn áp dụng cho đến hết cửa sổ hãm.
        cap = self.throttle.overspeed if self.io.now() <= self._boost_guard_until else self.throttle.speed_cap
        sweep = replace(stop, target_speed=self._leg_directions[stop.segment] * cap)
        tel = self._check_wait_corridor((sweep, vehicle))
        self._check_pi_permission()
        if (not tel.link_ok or tel.estop_input or tel.last_cmd_seq != seq
                or not self._confirmed_neutral(tel)):
            raise ControlStop("STALE_TELEMETRY", "Mất xác nhận ga 0 tại điểm đổi chiều")
        now = self.io.now()
        if now >= self._command_expires_at:
            raise ControlStop("C1_COMMAND_GAP", "Hết hạn lệnh khi chờ C1")
        if (not now < deadline or (raw.t != stamp and not 0 <= now-raw.t <= self.params.pose_age_limit_s)):
            raise ControlStop("STALE_POSE", "Đã hết khoảng chờ C1 tại điểm đổi chiều")

    def _new_pose_available(self, stamp):
        if stamp is None or self._pose_fault is not None:
            return False
        sample = self.pose_source.latest()
        return (sample is not None and sample.t > stamp and not sample.simulated
                and sample.status == POSE_OK and sample.longitudinal_mps is not None
                and math.isfinite(sample.longitudinal_mps)
                and 0. <= self.io.now()-sample.t <= self.params.pose_age_limit_s)

    def _wait_for_scan(self, t):
        """Bỏ quyết định từ mẫu vừa hết hạn. Chỉ được gửi một gói ga 0."""
        stamp, expiry = self._speed_sample_t, self._command_expires_at
        limit = self.params.pose_age_limit_s
        if (not self._running or self._halted or self._pending or self.observe_only
                or self._pose_fault is not None or (self._last_sweep is None and self._cusp_stop is None)
                or expiry is None or stamp is None or stamp != self._curve_sample
                or not self.io.now() - stamp > limit
                or not self.pose_source.has_successor(stamp, limit)):
            raise ControlStop("STALE_POSE", "Mẫu C1 cũ hoặc thiếu, không có vòng mới đang xử lý")
        if self._cusp_stop is not None:
            self._check_cusp_wait(stamp)
            self._waiting_stamp = stamp
            self.suggestion = None
            raise WaitingForPose
        tel = self._check_wait_corridor()
        self._check_pi_permission()
        now = self.io.now()
        if not tel.link_ok or tel.estop_input or not 0 <= now - tel.stamp.t <= self.params.max_state_age_s:
            raise ControlStop("STALE_TELEMETRY", "Phản hồi bo hết hạn khi chờ C1")
        if now >= expiry:
            raise ControlStop("C1_COMMAND_GAP", "Hết hạn lệnh khi chờ C1")
        if self._waiting_stamp is not None:
            if stamp != self._waiting_stamp:
                raise ControlStop("STALE_POSE", "Vòng C1 kế tiếp cũng đã hết hạn")
            raise WaitingForPose
        ms = math.floor((self._scan_wait_deadline(stamp) - now) * 1000)
        if ms < 1:
            raise ControlStop("STALE_POSE", "Đã hết khoảng chờ C1")
        # Phân biệt vòng đang khớp với vòng đã khớp xong. Khi đã có
        # vòng mới, bỏ quyết định cũ và để Session tính lại. Không kéo
        # dài hạn lệnh cũ, không chờ khi tín hiệu dừng hoặc hạn quá sát.
        if self.local_pi and ms > 20 and self._new_pose_available(stamp):
            tel = self._check_wait_corridor()
            self._check_pi_permission()
            if not tel.link_ok or tel.estop_input:
                raise ControlStop("STALE_TELEMETRY", "Mất phản hồi khi nhận vòng mới")
            if self.io.now()+.020 < self._scan_wait_deadline(stamp):
                self._waiting_stamp = stamp
                self.suggestion = None
                raise WaitingForPose
        now = self.io.now()
        ms = math.floor(min(self.params.command_validity_s, self._scan_wait_deadline(stamp) - now) * 1000)
        if ms < 1:
            raise ControlStop("STALE_POSE", "Đã hết khoảng chờ C1")
        self._check_pi_permission()
        seq = send_manual_fraction(self.io, 0., tel.steer_rad, validity_s=ms / 1000.)
        self._last_wire = 0.
        if self.local_pi:
            self.throttle.pause_launch(self.io.now())
            self.longitudinal.reset_motion()
        if self.on_trial_end is not None:
            self._control_trace.append(dict(seq=seq, t_io=now, sample_t_io=stamp,
                                            sample_age_ms=(now - stamp) * 1000, tracking=0., fraction=0.,
                                            validity_ms=ms, send_t_io=now, sent_t_io=self.io.now(),
                                            rolling_correction=0., curve="off",
                                            curve_direction=0, kind="C1_WAIT"))
        self._waiting_stamp = stamp
        self._curve_fraction = None
        self._command_expires_at = now + ms / 1000.
        self._neutral_seqs.append(seq)
        self._run_cmd_seqs.add(seq)
        self.suggestion = None
        self.command_rows.append(self._command_row(
            t, "C1_WAIT", True, seq, 0., tel.steer_rad, None, None, "Chờ vòng mới, yêu cầu ga 0"))
        raise WaitingForPose

    def _turn_steer(self, out, observed):
        """Góc đặt đã khớp với phản hồi bo. Không suy tải từ tên bộ nối hay kiểu đỗ."""
        path = self._parking_path
        idx = getattr(out, "index", None)
        if (self.reverse_trial or self._straight_forward or path is None or out.phase != "TRACK"
                or not isinstance(idx, int) or not 0 <= idx < len(path.points)):
            return 0.
        pt = path.points[idx]
        if pt.segment != out.segment or pt.direction * out.target_speed <= 0.:
            return 0.
        return self.throttle.matched_steer(pt.steer, out.target_steer, observed.steer)

    def _curve_window(self, out, observed):
        """Dùng chung điều kiện khi kiểm vùng dừng và khi cấp quyền bù."""
        return (out.distance_to_end > self.throttle.rolling_stop_reserve_m
                and out.target_speed * observed.speed > 0.
                and self.throttle.motion_eps < abs(observed.speed)
                < min(abs(out.target_speed), self.throttle.speed_cap)
                and (self.throttle.rolling_bend(self._turn_steer(out, observed))
                     or (self.throttle.adaptive_parking and not self.reverse_trial
                         and max(abs(out.target_steer), abs(observed.steer)) <= math.radians(3.))))

    def command(self, t, out, observed):
        scan = self.pose_source.last_scan
        # Khi có thể bù ga khởi hành, kiểm vùng dừng tới ngưỡng quá tốc.
        # Kiểm trước khi gửi lệnh, kể cả khi bộ bám mới yêu cầu bò chậm.
        sweep = out
        self._recovery_clear = False
        each_segment = self._segment_launch or self.throttle.adaptive_parking
        consider_recovery = (self.local_pi and self.throttle.adaptive_parking
                             and observed.speed == 0. and out.phase == "TRACK"
                             and out.target_speed != 0. and self._active_leg == out.segment
                             and out.distance_to_end > self.throttle.launch_stop_reserve_m
                             and self._turn_steer(out, observed) != 0.)
        if ((each_segment and out.target_speed != 0)
                or (self.reverse_trial and out.target_speed < 0)
                or (self._straight_forward and out.target_speed > 0)):
            # Sau khi hết bù, vẫn giữ vùng dự phòng đến hết hạn gói, tuổi phản hồi
            # và quãng thời gian trôi. Khi bám bình thường luôn xét cả tốc độ C1 đo.
            # Kiểm dự phòng trước khi tính ga, kể cả lệnh giữ bù cuối vòng.
            curve_window = self._curve_window(out, observed)
            # Ga nền 52% có thể lên 60% sau khi chốt nấc. Kiểm vùng
            # dừng cho nấc cao trước khi tính ga, kể cả lúc đã hết bù.
            stepped_base = throttle_step(self.throttle.throttle_cap) > self.throttle.throttle_cap
            launch_window = (stepped_base or curve_window or consider_recovery or self._segment_launch or self.throttle.launch_available
                             or self.throttle.may_restart_launch(out.target_speed)
                             or self.io.now() <= self._boost_guard_until)
            reserve = self.throttle.overspeed if launch_window else self.throttle.speed_cap
            sweep = replace(out, target_speed=math.copysign(max(abs(out.target_speed), reserve), out.target_speed))
        neutral = self._confirmed_neutral()
        issue = check_c1_corridor(
            scan, self.pose_source.config.mount, self._body, sweep, observed,
            latency_s=self.params.pose_age_limit_s, decel_mps2=self.throttle.coast_decel, neutral_feedback=neutral,
        )
        if issue is not None:
            self._halted = True
            return self._link_event(t, issue.code, issue.message)
        if consider_recovery and not neutral:
            tel = self.io.latest()
            self._recovery_clear = bool(
                tel and tel.state == State.RUNNING and not tel.fault and tel.link_ok and not tel.estop_input
                and tel.stamp.valid and 0 <= self.io.now()-tel.stamp.t <= self.params.max_state_age_s
                and tel.last_cmd_seq in self._run_cmd_seqs and tel.effort*out.target_speed > 0.
                and abs(sweep.target_speed) >= self.throttle.overspeed)
        problem = super().command(t, out, observed)
        if problem is None:
            self._last_sweep = (sweep, observed) if out.target_speed and out.phase == "TRACK" else None
        return problem

    def _yield_to_next_scan(self, t, stamp, out, observed):
        """Nhường nhịp cho vòng kế đang khớp. Không phát, không gia hạn gói đang chạy."""
        previous = self._last_sweep
        expiry = self._command_expires_at
        ctl = self.throttle
        if (not self.local_pi or not self._running or self._pending or self._halted
                or self._waiting_stamp is not None or self._pose_fault is not None or self.observe_only
                or previous is None or expiry is None or previous[0].segment != out.segment
                or previous[0].target_speed * out.target_speed <= 0.
                or out.distance_to_end <= ctl.launch_stop_reserve_m
                or out.target_speed * observed.speed < 0 or abs(observed.speed) >= ctl.speed_cap
                or abs(out.target_steer - observed.steer) > math.radians(3)):
            return
        # Một lần mỗi vòng, chừa hai nhịp để kiểm và gửi lệnh.
        if self._yielded_stamp == stamp:
            return
        now = self.io.now()
        if not (now + .040 < expiry and 0 <= now - stamp <= self.params.pose_age_limit_s):
            return
        active = self.pose_source.active_successor(stamp, ctl.CURVE_ENTRY_AGE_S, ctl.LAUNCH_SAMPLE_GAP_S)
        if active is None:
            return
        self._check_wait_corridor()
        self._check_pi_permission()
        now = self.io.now()
        if now + .040 >= expiry or now - stamp > self.params.pose_age_limit_s:
            return
        self._yielded_stamp = stamp
        self.suggestion = None
        self.command_rows.append(self._command_row(
            t, "C1_RESAMPLE", False, None, 0., observed.steer, out, observed,
            "Nhường một nhịp cho vòng C1 đang khớp, không phát lại ga"))
        raise WaitingForPose

    def _check_send_time(self, t, stamp, fraction, saved_throttle):
        """Kiểm hạn trên mẫu đã chọn. Chỉ _wait_for_scan được gửi ga 0 khi chờ."""
        now = self.io.now()
        if self._command_expires_at is not None and now >= self._command_expires_at:
            raise ControlStop("C1_COMMAND_GAP", "Hết hạn lệnh trước khi gửi ga")
        if fraction:
            if stamp is None or stamp != self._speed_sample_t or not 0 <= now - stamp:
                raise ControlStop("STALE_POSE", "Dấu thời gian C1 không hợp lệ")
            if not now - stamp <= self.params.pose_age_limit_s:
                if saved_throttle is not None:
                    # Bỏ cả trạng thái bù và khởi hành của quyết định chưa gửi.
                    self.throttle = saved_throttle
                    self._check_pi_permission()
                    self._wait_for_scan(t)
                raise ControlStop("STALE_POSE", "Mẫu C1 hết hạn khi tính ga")
        return now

    def _wait_for_direction(self, out, observed, now):
        """Chỉ xác minh nhiễu nhỏ trong cùng chặng. Luôn về 0 trong lúc chờ."""
        raw = self._raw_observation
        check = self._direction_check
        settle = self._brake_settle
        # Vòng đứng yên đã được DirectionCheck đối chiếu với IMU ở
        # nhịp TRACK. Nếu tracker vừa chuyển sang dừng, đừng đòi xe
        # tiến tiếp theo chiều cũ chỉ để kết thúc trạng thái chờ.
        if (check is not None and check.pair is not None and not check.closed
                and settle is None and self.local_pi and self.throttle.adaptive_parking
                and not self.reverse_trial and not self.calibrating
                and out.phase == "STOP_AT_CUSP" and not out.done
                and 0 <= self._active_leg < len(self._leg_directions)-1
                and out.segment in (self._active_leg, self._active_leg+1)
                and check.direction == self._leg_directions[self._active_leg]
                and out.target_speed == observed.speed == 0.
                and self._waiting_stamp is None and self._pose_fault is None
                and raw is not None and raw.status == POSE_OK and not raw.simulated
                and raw.t == self._speed_sample_t and raw.longitudinal_mps == 0.
                and RawC1(raw.t, raw.pose, raw.longitudinal_mps) == check.pair[1]
                and check.last_now <= now < check.until
                and 0. <= now-raw.t <= self.params.pose_age_limit_s
                and self._confirmed_neutral()):
            self._direction_check = check = None
        if settle is not None and not out.target_speed and observed.speed == 0.:
            # Tracker tiếp nhận tư thế dừng, tự kiểm cả hướng và vị trí nút.
            self._brake_settle = settle = None
        if (not self.local_pi or not self.throttle.adaptive_parking or self.reverse_trial
                or out.phase != "TRACK" or out.segment != self._active_leg
                or not out.target_speed or self._waiting_stamp is not None
                or raw is None or raw.status != POSE_OK or raw.simulated
                or raw.t != self._speed_sample_t or raw.longitudinal_mps != observed.speed):
            self._direction_last = None
            if check is not None or settle is not None:
                raise ControlStop("C1_WRONG_DIRECTION", "Thiếu dữ liệu khi kiểm chiều xe")
            return False
        direction = 1 if out.target_speed > 0 else -1
        current = RawC1(raw.t, raw.pose, observed.speed)
        previous = self._direction_last
        brake_at = self.throttle.braking_since
        if (settle is None and check is None and previous is not None
                and brake_at is not None and brake_at <= previous.stamp
                and self.throttle.leg_moved and self._confirmed_neutral()
                and direction * observed.speed < -self.throttle.motion_eps
                and out.distance_to_end <= self.throttle.rolling_stop_reserve_m):
            settle = BrakeSettle(previous, previous, now + .650)
        if settle is not None:
            # Chỉ quan sát thêm khi chính bo đã báo 0. Không coi số đo
            # trái dấu là quãng đường đã đi, không khởi hành lại tại đây.
            if not self._confirmed_neutral() or self._leg_directions[out.segment] != direction:
                raise ControlStop("C1_WRONG_DIRECTION", "Mất xác nhận trung tính khi chờ xe dừng")
            gyro = self.gyro_motion.angle(settle.last.stamp, current.stamp) if current.stamp > settle.last.stamp else None
            updated = settle.observe(current, gyro, now)
            if updated is None:
                raise ControlStop("C1_WRONG_DIRECTION", "Chưa xác nhận được xe đứng yên sau khi nhả ga")
            self._brake_settle = updated
            if observed.speed == 0.:
                raise ControlStop("C1_NO_PROGRESS", "Xe dừng trước điểm chuyển chặng, cần tính lại đường")
            return True
        if check is None:
            if previous is None or current.stamp > previous.stamp:
                self._direction_last = current
            if direction*observed.speed >= -self.throttle.motion_eps:
                return False
            if previous is None or not self.throttle.leg_moved:
                raise ControlStop("C1_WRONG_DIRECTION", "Xe chưa xác nhận đúng chiều")
            check = DirectionCheck(direction)
        else:
            previous = check.pair[0] if current.stamp == check.pair[1].stamp else check.pair[1]
        gyro = self.gyro_motion.angle(previous.stamp, current.stamp)
        action, state = check.step(
            previous, current, now=now, deadline=self._command_expires_at,
            phase=out.phase, moved=self.throttle.leg_moved, stationary=observed.speed == 0.,
            target_mps=out.target_speed, imu_ok=gyro is not None, gyro_rad=gyro)
        if action == STOP:
            if gyro is None or not math.isfinite(gyro):
                raise ControlStop("C1_WRONG_DIRECTION", "Thiếu mẫu con quay để đối chiếu chiều xe")
            raise ControlStop("C1_WRONG_DIRECTION", "Chuyển động đo được chưa khớp chiều đang yêu cầu")
        if action == WAIT:
            self._direction_check = state
            self.throttle.pause_launch(now)
            self.longitudinal.reset_motion()
            return True
        if not self._confirmed_neutral():
            raise ControlStop("C1_WRONG_DIRECTION", "Chưa nhận ga 0 khi kiểm chiều")
        self._direction_last, self._direction_check = current, None
        return False

    def _send_target(self, t, out, observed):
        now = self.io.now()
        if self._command_expires_at is not None and now >= self._command_expires_at:
            if self._control_trace:
                self._terminal_gap_ms = round(1000.*(now-self._control_trace[-1]["sent_t_io"]), 3)
            raise ControlStop("C1_COMMAND_GAP", "Nhịp điều khiển C1 bị gián đoạn")
        if abs(out.lateral_error) > 0.06 or abs(out.heading_error) > math.radians(18):
            raise ControlStop("C1_OFF_PATH", "Xe lệch đường, cần lập lại đường")
        # C1 có thể báo đứng yên khi bo vẫn đang hạ ga. Đợi phản hồi
        # đúng lệnh ga 0 trước khi Session chốt đích. STOP luôn ưu tiên.
        if out.done or self._finish_requested_at is not None:
            if not out.done or out.target_speed != 0:
                raise ControlStop("C1_TRIAL_PHASE", "Không nhận lệnh chạy sau khi chốt đích")
            if self._finish_requested_at is None:
                self._finish_requested_at = now
            if now - self._finish_requested_at >= self.params.stop_confirm_timeout_s:
                raise ControlStop("STOP_NOT_CONFIRMED", "Chưa xác nhận đứng yên và ga 0 tại đích")
        adaptive = self.throttle.adaptive_parking
        if adaptive and out.target_speed != 0:
            if out.phase != "TRACK" or out.done:
                raise ControlStop("C1_TRIAL_PHASE", "Chỉ phát ga trong lúc bám đường")
            if (not max(0, self._active_leg) <= out.segment <= self._active_leg + 1
                    or out.segment >= len(self._leg_directions)
                    or out.target_speed * self._leg_directions[out.segment] <= 0):
                raise ControlStop("C1_TRIAL_DIRECTION", "Chiều lệnh không khớp chặng đã chọn")
        stamp = self._speed_sample_t
        if self._waiting_stamp is not None:
            if (stamp is None or not stamp > self._waiting_stamp
                    or not self.pose_source.has_successor(self._waiting_stamp, self.params.pose_age_limit_s)):
                raise ControlStop("STALE_POSE", "Chưa có mẫu C1 mới hợp lệ")
            if self._cusp_stop is not None:
                self._check_cusp_wait(self._waiting_stamp)
            else:
                self._waiting_feedback()
        if out.target_speed:
            if stamp is None or not 0 <= now - stamp:
                raise ControlStop("STALE_POSE", "Dấu thời gian C1 không hợp lệ")
            if now - stamp > self.params.pose_age_limit_s:
                self._wait_for_scan(t)
        aligned = abs(out.target_steer - observed.steer) <= math.radians(3)
        straight = self._straight_forward or self.reverse_trial
        if straight:
            aligned = aligned and max(abs(out.target_steer), abs(observed.steer)) <= math.radians(3)
        launch = out.phase == "TRACK" and aligned and (straight or adaptive or self._segment_launch)
        turn_steer = self._turn_steer(out, observed) if launch and adaptive else 0.
        raw = self._raw_observation
        raw_pose = None
        if (launch and raw is not None and raw.status == POSE_OK and raw.t == stamp
                and raw.longitudinal_mps == observed.speed and self._waiting_stamp is None
                and (turn_steer or max(abs(observed.steer), abs(out.target_steer)) <= math.radians(3.))):
            raw_pose = raw.pose
        # Chỉ vòng đã dùng cho lệnh trước mới được chuyển sang chờ.
        # Giữ trạng thái bộ ga trước update nếu hạn gói còn vượt hạn mẫu.
        same = stamp is not None and stamp == self._curve_sample
        if (same and adaptive and launch and out.target_speed and not self.reverse_trial
                and self.throttle.launch_available and self.throttle.launch_extra > 0.
                and observed.speed == 0.
                and self.throttle.LAUNCH_SAMPLE_GAP_S <= now - stamp
                and self._last_sweep is not None
                and abs(self._last_sweep[0].target_steer - out.target_steer) < math.radians(1)):
            # C1 10 Hz, điều khiển 50 Hz. Không kết thúc hẳn lần lấy đà
            # chỉ vì đọc lặp một vòng trong lúc vòng tiếp theo đang khớp.
            self._yield_to_next_scan(t, stamp, out, observed)
        saved_throttle = None
        if (same and out.target_speed and self._last_sweep is not None
                and self._waiting_stamp is None and self._command_expires_at is not None
                and (self.local_pi or self._command_expires_at > stamp + self.params.pose_age_limit_s)):
            saved_throttle = self.throttle.checkpoint()
        # C1 có thể vừa công bố giữa observe và command. Không căn cứ vào
        # việc worker bận/rảnh để xóa trạng thái lấy đà. Vẫn chỉ về ga nền
        # trên mẫu quá tuổi bù, vòng mới phải qua kiểm khoảng cách thời gian.
        scan_pending = (self.local_pi and stamp is not None and adaptive and launch
                        and not self.reverse_trial and observed.speed == 0.
                        and self.throttle.CURVE_ENTRY_AGE_S < now-stamp <= self.params.pose_age_limit_s)
        prediction = None
        if out.target_speed == 0. or out.phase != "TRACK":
            self.longitudinal.reset_motion()
        elif (self.local_pi and raw_pose is not None and observed.speed*out.target_speed > 0
              and self._waiting_stamp is None):
            prediction = self.longitudinal.predict(stamp, observed.speed, now)
        # Đo tiến độ bằng tư thế thô kể cả lúc góc bo đang đuổi
        # theo lệnh. Không dùng tư thế đã dời tới thời điểm phát ga.
        progress = None
        if ((self.local_pi and adaptive) or self._loopback_legs) and out.phase == "TRACK" and out.target_speed:
            if (not raw or raw.status != POSE_OK or raw.simulated or raw.t != stamp
                    or raw.longitudinal_mps != observed.speed):
                raise ControlStop("STALE_POSE", "Không có tư thế gốc để đo tiến độ")
            path = self._parking_path
            end = path.segments[out.segment][1]
            progress = raw_remaining(path.points, out.index, out.segment, path.points[end].s, raw.pose)
            if progress is None:
                raise ControlStop("C1_OFF_PATH", "Không chiếu được C1 lên chặng hiện tại")
        tel = self.io.latest()
        applied = (abs(4.*tel.effort) if tel and tel.stamp.valid and not tel.fault
                   and tel.effort*out.target_speed > 0 and tel.last_cmd_seq in self._run_cmd_seqs
                   and 0. <= now-tel.stamp.t <= self.params.max_state_age_s else None)
        direction_wait = self._wait_for_direction(out, observed, now)
        fraction = 0. if direction_wait else self.throttle.update(
            out.target_speed, observed.speed, max(0.,out.distance_to_end-self._projection_guard), now, scan_pending=scan_pending,
            predicted_mps=prediction, confirmed_clear=self._recovery_clear,
            progress_m=progress, applied_fraction=applied,
            turn_steer=turn_steer,
            profile=None if self.calibrating else self.drive_profile, raw_pose=raw_pose,
            stationary=observed.speed == 0.0,
            speed_sample_t=self._speed_sample_t,
            launch_sample_t=self._speed_sample_t if launch else None,
            neutral_feedback=self._confirmed_neutral(),
        )
        tracking = fraction
        age = now - stamp if stamp is not None else None
        # Giữ đúng mẫu tốc độ lúc observe. Không dùng vòng C1 vừa tới để làm
        # trẻ lệnh cũ. Nhảy/mất vòng phải có cặp mẫu liên tiếp mới được bù lại.
        curve_blocked = self._curve_blocked
        if stamp is not None and not same:
            if self._curve_sample is not None and stamp < self._curve_sample:
                raise ControlStop("STALE_POSE", "Dấu thời gian C1 đi lùi")
            curve_blocked = (self._curve_sample is not None
                             and stamp - self._curve_sample > self.throttle.LAUNCH_SAMPLE_GAP_S)
        curve = (adaptive and launch and not direction_wait and not self.reverse_trial and not curve_blocked
                 and self._curve_window(out, observed))
        if curve:
            fraction = self.throttle.rolling_level(tracking, self._curve_fraction, same=same)
        # Không tính tuổi từ lúc nhận kết quả khớp. Chỉ dùng dấu thời gian
        # của vòng đã cấp cho cả điều tốc và đánh lái.
        send_now = self._check_send_time(t, stamp, fraction, saved_throttle)
        validity = self.params.command_validity_s
        if fraction != tracking:
            if same and age < self.throttle.LAUNCH_SAMPLE_GAP_S <= send_now-stamp:
                try:
                    self._retry_pi_observation(t, stamp, out, observed, fraction)
                except WaitingForPose:
                    if saved_throttle is not None:
                        self.throttle = saved_throttle
                    raise
            send_now = self._check_send_time(t, stamp, fraction, saved_throttle)
        # Chốt hạn sau khi đã có khóa gửi. Nếu phải chờ heartbeat, tuổi
        # mẫu và phần thời gian còn lại đều tính theo đồng hồ sau khi chờ.
        with self.io.command_window() if self.local_pi else nullcontext():
            self._check_pi_permission()
            send_now = self._check_send_time(t, stamp, fraction, saved_throttle)
            base, fraction, boost_ttl, mode = self.throttle.packet(
                tracking, fraction, stamp, send_now, same=same, deadline=self._command_expires_at)
            boosted = boost_ttl is not None
            if boosted:
                validity = min(validity, boost_ttl)
            holding = boosted and same
            tracking = fraction if mode != "curve" else base
            if abs(fraction) > self.throttle.throttle_cap and not boosted:
                raise ControlStop("C1_TRIAL_PHASE", "Lệnh vượt trần bám thiếu hạn bù")
            self._check_pi_permission()
            write_at = self._check_send_time(t, stamp, fraction, saved_throttle)
            decided = send_now
            if boosted:
                ttl = self.throttle.wire_ttl(stamp, decided, write_at, validity, same=same)
                if ttl is None:
                    fraction = tracking = base
                    validity, mode = self.params.command_validity_s, "base"
                    boosted = holding = False
                else:
                    validity = ttl
            # Chỉ chọn nấc sau mọi nhánh hạ ga và kiểm hạn. Ghi lại đúng
            # mức phát, không giữ phần bù lẻ cho lần đọc lại cùng vòng.
            base = throttle_step(base)
            fraction = throttle_step(fraction)
            tracking = throttle_step(tracking)
            if fraction == base:
                mode = "base"
            # Một lệnh nền được làm tròn lên vẫn phải có hạn ngắn.
            # Không được dùng nấc khởi hành để bám đường hoặc bù cua.
            if abs(fraction) > self.throttle.throttle_cap and not boosted:
                budget = min(validity, self.throttle.BOOST_VALIDITY_S)
                if same:
                    budget = (0. if self._command_expires_at is None else
                              min(budget, self._command_expires_at - decided))
                ttl = self.throttle.wire_ttl(stamp, decided, write_at, budget, same=same)
                if ttl is None or (same and (self._last_wire*fraction <= 0.
                                             or abs(fraction) > abs(self._last_wire))):
                    # Hết quyền bù trên mẫu này. Nấc nền cao nhất còn
                    # nằm trong trần cũ là 50%, không cấp lại hạn 60%.
                    fraction = tracking = base = math.copysign(.50, fraction)
                    mode = "base"
                else:
                    validity = ttl
                    boosted = True
            if abs(fraction) > self.throttle.TRACKING_CAP and (
                    mode != "launch" or not boosted or self.throttle.leg_moved
                    or observed.speed != 0. or not launch):
                raise ControlStop("C1_TRIAL_PHASE", "Ga trên 80% chỉ dùng khi khởi hành từ đứng yên")
            if abs(fraction) > self.throttle.leg_cap or fraction*out.target_speed < 0.:
                raise ControlStop("C1_TRIAL_PHASE", "Ga vượt trần hoặc sai chiều chạy")
            send_now = write_at
            seq = send_manual_fraction(self.io, fraction, out.target_steer, validity_s=validity)
            self._last_wire = fraction
            sent_at = self.io.now()
        self.throttle.commit_packet(stamp, base, fraction, mode)
        if prediction is not None:
            self.accel_updates += 1
        note = f"C1 · ga {fraction:+.0%}"
        if self._brake_settle is not None:
            note += " · chờ xe đứng yên sau khi nhả ga"
        elif direction_wait:
            note += " · chờ xác nhận chiều"
        elif self.throttle.curve_mode == "wait_fresh":
            note += " · chờ vòng đo sau khi ngắt ga"
        elif mode == "recovery":
            note += " · bù hụt đà"
        elif mode == "launch":
            note += " · khởi hành"
        elif fraction != tracking:
            note += " · giữ trong hạn cũ" if holding else " · bù tải theo tốc độ"
        elif mode == "base" and abs(fraction) > self.throttle.throttle_cap:
            note += " · ga bám theo nấc"
        # FsdVehicleLink chỉ chốt vòng tính ga sau khi I/O thành công.
        if stamp is not None and not same:
            self._curve_sample = stamp
            self._curve_blocked = curve_blocked
        if self._first_track_at is None:
            self._first_track_at = send_now
        if (adaptive or self._loopback_legs) and fraction:
            self._active_leg = out.segment
        self._waiting_stamp = None
        self._curve_fraction = fraction if fraction != tracking else None
        if self.on_trial_end is not None:
            self._control_trace.append(dict(seq=seq, t_io=now, sample_t_io=stamp,
                                            sample_age_ms=age*1000 if age is not None else None,
                                            segment=out.segment, phase=out.phase,
                                            curve_wait_ms=self._curve_wait_ms,
                                            tracking=tracking, fraction=fraction, validity_ms=round(validity*1000),
                                            packet_t_io=decided, send_t_io=send_now, sent_t_io=sent_at,
                                            throttle_mode=mode, baseline=base, recovery_clear=self._recovery_clear, imu_speed_mps=prediction,
                                            approach_weight=self.throttle.approach_weight,
                                            raw_remaining_m=progress, applied_fraction=applied,
                                            post_brake_hold=self.throttle.curve_mode=="coast",
                                            confirmed_rolling=self.throttle.leg_moved,
                                            projection_guard_m=self._projection_guard,
                                            hold_hint=self.throttle.hold_hint, coast_m=self.throttle.coast_m,
                                            direction_wait=direction_wait, axis_votes=self.longitudinal.votes,
                                            launch_extra=abs(fraction-base) if mode == "launch" else 0.,
                                            turn_steer_rad=turn_steer,
                                            curve_mode=self.throttle.curve_mode,
                                            curve_raw_mps=self.throttle.curve_raw_mps,
                                            curve_eligible=curve, repeated_scan=same,
                                            turn_extra=abs(fraction-tracking),
                                            profile_level=self.throttle.profile_level,
                                            curve_direction=(1 if fraction > 0 else -1) if tracking != fraction else 0,
                                            curve="hold" if holding else "apply" if tracking != fraction else "off"))
        if fraction == 0:
            self._neutral_seqs.append(seq)
        else:
            self._neutral_seqs.clear()
        if boosted:
            duration = self.throttle.boost_guard_s(self.params.pose_age_limit_s, validity)
            self._boost_guard_until = max(self._boost_guard_until, send_now + duration)
        # validity đã trừ thời gian tính khi giữ bù. Không trừ lần hai.
        self._command_expires_at = send_now + validity
        # Bo có thể đã nhả ga trong lúc xe còn trôi. Chỉ giữ thông tin
        # để kiểm đường ở ga 0, không dùng làm bằng chứng xe đứng yên.
        self._cusp_stop = None
        if (out.phase == "STOP_AT_CUSP" and not out.done and self._finish_requested_at is None
                and self.local_pi and out.target_speed == fraction == 0.
                and 0 <= out.segment == self._active_leg < len(self._leg_directions)
                and raw is not None and raw.status == POSE_OK and not raw.simulated
                and raw.t == stamp and raw.longitudinal_mps == observed.speed
                and 0. <= observed.speed*self._leg_directions[out.segment] <= self.throttle.speed_cap
                and 0 <= send_now - stamp <= self.params.pose_age_limit_s):
            self._cusp_stop = (out, observed, seq, self._scan_wait_deadline(stamp))
        return seq, note

    def _on_telemetry(self, frames):
        if self._running and not self._running_seen:
            self._running_seen = any(t.state == State.RUNNING and t.last_cmd_seq in self._run_cmd_seqs
                                     for t in frames)
        if self.params.predict_with_gyro:
            for tel in frames:
                if tel.stamp.t >= self._io_t0:
                    rate = tel.imu.gyro_z_rad_s if tel.stamp.valid and tel.imu is not None else None
                    self.gyro_motion.add(tel.stamp.t, tel.device_time_ms, rate)
                if self.local_pi:
                    self.longitudinal.telemetry(tel)
        before = len(self.telemetry_rows)
        super()._on_telemetry(frames)
        for row in self.telemetry_rows[before:]:
            row["speed_ref_mps"] = ""   # trường cũ trên dây là mức ga, không phải m/s

    def end_run(self, t, outcome, reason):
        active = self._running
        super().end_run(t, outcome, reason)
        if active:
            self.pose_source.gyro_angle = None
        if active and self.on_trial_end is not None:
            callback, self.on_trial_end = self.on_trial_end, None
            transport = getattr(self.io, "transport", None)
            evidence = self.io.disarm_report() if hasattr(self.io, "disarm_report") else {}
            ack_ok = self._end_disarmed and (not evidence or (
                evidence.get("ack") and evidence.get("ack_state") == State.DISARMED))
            # Sau khi nhả ga mới chụp quỹ đạo thực sự được giao cho bộ bám.
            # Giữ cả hai phía điểm đổi chiều, không nối tắt giữa các chặng.
            path = self._parking_path
            reference = [dict(x_m=float(pt.pose.x), y_m=float(pt.pose.y),
                              yaw_rad=float(pt.pose.yaw), s_m=float(pt.s), segment=pt.segment,
                              direction=pt.direction, steer_rad=float(pt.steer))
                         for pt in path.points] if path is not None else []
            from autopark.control.drive_math import BACKEND
            result = dict(self.result, disarm_ack=bool(ack_ok), disarm_evidence=evidence,
                          drive_backend=BACKEND, reverse_gains=self.reverse_gains, forward_gains=self.forward_gains,
                          throttle_policy="c1_imu_v6_4_90_80", throttle_step_percent=THROTTLE_STEP_PERCENT,
                          forward_start=self.throttle.FORWARD_START, reverse_start=self.throttle.REVERSE_START,
                          accel_updates=self.accel_updates, accel_axis=self.longitudinal.axis,
                          accel_sign=self.longitudinal.sign, accel_bias=self.longitudinal.bias,
                          accel_noise=self.longitudinal.noise,
                          reference_path=reference,
                          calibration_course=self.calibrating,
                          wheelbase_m=self._body.wheelbase,
                          steering_gain=getattr(self.drive_profile, "steering_gain", None)
                          if not self.calibrating else None,
                          profile_loaded=self.drive_profile is not None and not self.calibrating,
                          transport=type(transport).__name__ if transport is not None else None,
                          reverse_trial=self.reverse_trial, launch_cap=self.throttle.launch_cap,
                          tracking_cap=min(self.throttle.TRACKING_CAP,self.throttle.launch_cap),
                          base_cap=throttle_step(self.throttle.throttle_cap), adaptive_parking=self.throttle.adaptive_parking,
                          leg_directions=self._leg_directions,
                          curve_legs=sorted(self._curve_legs), control_trace=list(self._control_trace),
                          forward_curve_legs=sorted(self._forward_curve_legs),
                          forward_curve_cap=self.throttle.FORWARD_CURVE_CAP if self._forward_curve_legs else None,
                          reverse_corner_reserve_m=getattr(self._parking_path, "reverse_corner_reserve_m", 0.),
                          curve_cap=throttle_step(self.throttle.CURVE_CAP) if self._curve_legs else None,
                          esp32_via_pi=self.local_pi or isinstance(transport, SshSerialPort),
                          control_host="pi" if self.local_pi else "desktop",
                          firmware=self.io.hello.firmware_version if self.io.hello is not None else None,
                          # Đối chiếu ga thực xuất trên bo với vị trí C1 bằng cùng đồng hồ I/O.
                          motor_feedback=[{key: row[key] for key in (
                              "t_io", "device_time_ms", "effort", "last_cmd_seq", "state", "fault",
                              "steer_rad", "gyro_z_rad_s", "accel_x_mps2", "accel_y_mps2")}
                              for row in self.telemetry_rows if row["t_io"] >= self._io_t0],
                          localization=self.pose_source.log_rows(), imu_pose_updates=self.imu_pose_updates,
                          ekf_pose_updates=self.ekf_pose_updates)
            if evidence:
                # Không gán trạng thái RUNNING cũ cho thời điểm sau DISARM.
                result["last_telemetry_state"] = result["board_state"]
                result["board_state"] = evidence.get("board_state", "DISARMED" if ack_ok else None)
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
        params = replace(LinkParams.for_pi(source.config.max_pose_age_s),
                         max_pose_age_s=source.config.max_pose_age_s)
        return FsdVehicleLink.shared(
            DriveMode.VEHICLE_IO, io, lambda: connection.release_autopark(owner),
            pose_source=source, params=params,
            telemetry_observer=observer.ingest if observer is not None else None)
    except Exception:
        connection.release_autopark(owner)
        raise
