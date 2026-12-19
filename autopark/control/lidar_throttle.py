"""Điều tốc dọc của FSD. Không phân loại ô đỗ, không đọc cổng xe."""
from copy import copy
from dataclasses import dataclass, replace
from math import isfinite, radians

from autopark.control import ControlStop, drive_math
from autopark.control.drive_profile import DriveProfile
from autopark.domain.types import Pose


@dataclass(frozen=True)
class _Sample:
    """Một tư thế C1 gốc, trước ngoại suy vị trí và trước khi phát ga."""
    stamp: float
    pose: Pose
    speed: float
    demand: float
    steer: float
    base: float = 0.


def _unit(value):
    return max(0., min(1., value))


class LidarThrottle:
    """Tính mức ga có dấu theo phần của dải ga tay, từ -1 đến 1."""

    # Chỉ cấu hình cũ còn dò từng nấc khi khởi hành.
    # Đơn vị là phần dải ga trực tiếp của bo, không phải tốc độ.
    LAUNCH_STEP = .02
    LAUNCH_MAX_EXTRA = .12
    LAUNCH_MAX = .60
    # Dải ga trực tiếp 250‰. Khởi hành 225‰, bám đường tối đa 200‰.
    # Trần ga nền thấp hơn để không giữ ga cao khi thiếu mẫu xác nhận.
    FORWARD_START = REVERSE_START = .90
    REVERSE_LOAD_MAX = REVERSE_START
    TRACKING_CAP = .80
    # Mức bù cản lăn thẳng của hai chiều, theo phần dải ga tay.
    FORWARD_ROLL_BIAS = 0.
    REVERSE_ROLL_BIAS = .05
    CURVE_CAP = FORWARD_CURVE_CAP = TRACKING_CAP
    LOAD_MIN_STEER = radians(10)
    FORWARD_MIN_STEER = LOAD_MIN_STEER
    CURVE_ENTRY_AGE_S = .120
    BOOST_VALIDITY_S = .10
    # Các mốc hình học phục vụ bộ lập đường, không dùng phân loại ga.
    CURVE_MIN_STEER = radians(15)
    CURVE_FULL_STEER = radians(21)
    ROLL_FADE_MPS = .025
    # Hai vòng C1 để tăng hết phần bù khi thiếu lực liên tục.
    LOAD_RISE_S = .20
    LAUNCH_SAMPLE_INTERVAL_S = .075
    LAUNCH_MAX_AGE_S = .25
    LAUNCH_SAMPLE_GAP_S = .15

    def __init__(self, *, speed_cap: float = 0.12, feedforward: float = 0.45,
                 throttle_cap: float = 0.52, kp: float = 1.0, launch_cap: float | None = None,
                 segment_launch: bool = False, stop_band: float = 0.025, coast_decel: float = 0.25,
                 delay_s: float = 0.20, dwell_s: float = 0.20,
                 timeout_s: float = 1.0, motion_eps: float = 0.01,
                 progress_eps: float = 0.005, overspeed: float = 0.24,
                 forward_handoff: bool = False, reverse_trial: bool = False,
                 adaptive_parking: bool = False):
        values = (speed_cap, feedforward, throttle_cap, kp, stop_band, coast_decel, delay_s,
                  dwell_s, timeout_s, motion_eps, progress_eps, overspeed)
        if (not all(isfinite(v) and v > 0 for v in values)
                or not feedforward <= throttle_cap <= 1 or not motion_eps < speed_cap < overspeed):
            raise ValueError("Tham số điều khiển ga không hợp lệ")
        # Trần riêng phải được bật rõ ràng. Không tự nâng trần của cấu hình khác.
        if adaptive_parking and (not segment_launch or throttle_cap > .52):
            raise ValueError("Ga thích nghi cần chặng xác định và trần bám tối đa 52%")
        self.adaptive_parking = adaptive_parking
        ceiling = (self.FORWARD_START if adaptive_parking else
                   .70 if reverse_trial else self.LAUNCH_MAX)
        if launch_cap is not None and (not isfinite(launch_cap) or not throttle_cap <= launch_cap <= ceiling):
            raise ValueError("Giới hạn ga khởi hành không hợp lệ")
        if reverse_trial and (forward_handoff or not segment_launch):
            raise ValueError("Bài lùi cần bù theo chặng và chỉ cho phép chuyển ga lùi")
        self.segment_launch = segment_launch
        self.forward_handoff = forward_handoff
        self.reverse_trial = reverse_trial
        self.launch_cap = throttle_cap if launch_cap is None else launch_cap
        self.speed_cap, self.feedforward, self.throttle_cap = speed_cap, feedforward, throttle_cap
        self.kp, self.stop_band, self.coast_decel = kp, stop_band, coast_decel
        self.delay_s, self.dwell_s, self.timeout_s = delay_s, dwell_s, timeout_s
        self.motion_eps, self.progress_eps, self.overspeed = motion_eps, progress_eps, overspeed
        self.reset()

    @classmethod
    def parking(cls, directions: tuple[int, ...], *, reverse_trial: bool = False):
        """Dùng chung các mức đã đo trên sàn, chọn lại trần theo chiều mỗi chặng."""
        if not directions or any(d not in (-1, 1) for d in directions):
            raise ValueError("Thiếu chiều chặng đỗ")
        if reverse_trial and directions != (-1,):
            raise ValueError("Bài lùi thẳng chỉ có một chặng lùi")
        return cls(segment_launch=True, adaptive_parking=True, reverse_trial=reverse_trial,
                   forward_handoff=1 in directions,
                   launch_cap=cls.FORWARD_START if 1 in directions else cls.REVERSE_LOAD_MAX)

    @property
    def leg_cap(self) -> float:
        """Giới hạn riêng theo chiều, kể cả khi đổi chiều trên cùng đường."""
        if self._direction < 0:
            return min(self.REVERSE_LOAD_MAX, self.launch_cap)
        forward = self.FORWARD_START if self.adaptive_parking else self.LAUNCH_MAX
        return min(forward, self.launch_cap)

    def reset(self) -> None:
        self._direction = 0
        self._pi_stamp = None
        self.rolling_map = None
        self.hold_hint = self.coast_m = None
        self._moved = self._latched = False
        self._last_t = self._neutral_since = None
        self._neutral_confirmed_at = None
        self._reverse_wait_at = None
        self._motion_at = self._progress_at = None
        self._reverse_coast_since = None
        self._progress_from = 0.0
        self._stall_window = None
        self._leg_moved = False
        self._wait_since = self._wait_after = None
        self._reset_launch()

    def tracking_only(self, target, measured, remaining, previous, requested):
        """Giảm về ga nền, không tích phân, không lấy đà lại khi chờ C1."""
        if (not self.adaptive_parking or self.reverse_trial or self.launch_available
                or self._latched or self.launch_extra or self._wait_after is not None
                or not self._leg_moved or previous is None
                or not all(map(isfinite, (target, measured, remaining, previous, requested)))
                or min(target*previous, target*measured, target*requested) <= 0.
                or not self.motion_eps < abs(measured) < min(abs(target), self.speed_cap)
                or remaining <= self.launch_stop_reserve_m):
            return None
        safe, demand, base = drive_math.throttle(
            remaining, self.stop_band, self.coast_decel, self.delay_s,
            target, self.speed_cap, self.feedforward, self.kp, abs(measured))
        if not abs(measured) < demand < safe:
            return None
        level = min(base, self.throttle_cap, abs(previous), abs(requested))
        return level if target > 0 else -level

    def checkpoint(self):
        """Các mẫu bất biến, một bản sao nông đủ để hủy quyết định chưa gửi."""
        return copy(self)

    def _reset_launch(self):
        self.last_boost = None
        self._rolling_anchor = self._sample = None
        self._roll_pair = self._launch_floor = None
        self._handoff = False
        self._progress_stamp = self._coast_since = self._coast_zero = self._coast_obs = None
        self._coast_ready = False
        self._last_slow = self._recovery_stamp = None
        self._recovered = False
        self.recovery_extra = 0.
        self._stall_pair = None
        self._launch_at = self._launch_last_sample = None
        self._resume_after = self._resume_first = None
        self._wait_roll = None
        self._wait_level = 0.
        self._last_pose_for_launch = self._launch_remaining = None
        self._arrival = None
        self._launch_done = False
        self._launch_level = self.launch_extra = 0.
        self.launch_exit = None
        self.curve_mode = "base"
        self._clear_load()

    def _clear_load(self):
        self._older = self._sample = None
        self._approach = 1.
        self._load_level = self.turn_extra = self._measured_load = 0.
        self.curve_raw_mps = self.profile_level = None

    @property
    def approach_weight(self):
        return self._approach

    @property
    def leg_moved(self):
        return self._leg_moved

    @property
    def braking_since(self):
        """Thời điểm bắt đầu thả trôi, chỉ dùng để giữ trung tính khi dừng."""
        return self._coast_since

    @property
    def launch_available(self):
        return not self._launch_done

    def _end_launch(self, reason=None):
        if reason and self._launch_at is not None and not self._launch_done:
            self.launch_exit = self.curve_mode = reason
        if reason != "launch_progress":
            self._wait_roll = None
        self._launch_done = True
        self._resume_after = self._resume_first = None
        self.launch_extra = 0.

    # Thông tin hình học cho bộ lập đường và giao diện, không cấp quyền tăng ga.
    @staticmethod
    def wide_nominal(steer):
        return radians(10) - 1e-9 <= abs(steer) <= radians(11) + 1e-9

    @staticmethod
    def rolling_bend(steer):
        return abs(steer) >= .0005

    @staticmethod
    def matched_steer(nominal, command, board):
        """Góc bo và góc đặt phải cùng phía cua. Độ lớn dùng để tính tải là góc nhỏ hơn."""
        if (not all(map(isfinite, (nominal, command, board))) or abs(command-board) >= radians(3.)
                or nominal * board <= 0. or command * board <= 0.):
            return 0.
        return min((command, board), key=abs)

    @classmethod
    def reverse_curve_legs(cls, path):
        return frozenset(p.segment for p in path.points if p.direction < 0 and cls.rolling_bend(p.steer))

    @classmethod
    def forward_curve_legs(cls, path):
        return frozenset(p.segment for p in path.points if p.direction > 0 and cls.rolling_bend(p.steer))

    def may_restart_launch(self, target_mps: float) -> bool:
        """Dự phòng quãng dừng trước lệnh đầu tiên của chặng đổi chiều."""
        return self.segment_launch and self._leg_moved and target_mps * self._direction < 0

    def boost_guard_s(self, latency_s, validity_s):
        """Thời gian còn phải dự phòng quãng trôi sau lệnh có bù tải."""
        return validity_s + latency_s + self.overspeed / self.coast_decel

    @property
    def launch_stop_reserve_m(self) -> float:
        """Quãng còn lại cần để bù khởi hành và vẫn chừa chỗ dừng."""
        return (self.stop_band + self.overspeed * max(self.delay_s, self.LAUNCH_MAX_AGE_S)
                + self.overspeed**2 / (2 * self.coast_decel))

    def _rolling_reserve(self, peak):
        # Ngân sách giữ ga bám gồm tuổi mẫu, hạn gói và quãng trôi.
        # Hành lang vật cản vẫn dùng ngưỡng quá tốc, kể cả sau khi nhả.
        v = max(self.speed_cap, peak)
        horizon = max(self.delay_s, self.LAUNCH_MAX_AGE_S) + self.BOOST_VALIDITY_S
        return self.stop_band + v*horizon + v*v/(2*self.coast_decel)

    @property
    def rolling_stop_reserve_m(self):
        return self._rolling_reserve(self.speed_cap)

    def rolling_room(self, left, speed, raw, predicted, demand):
        """Hệ số bù của xe đang lăn. Để dư một biên vận tốc trước khi hãm."""
        if not all(v is not None and isfinite(v) for v in (left, speed, raw, predicted, demand)):
            return 0.
        peak = max(speed, raw, predicted)
        if (min(speed, raw) <= self.motion_eps or predicted <= 0.
                or peak >= min(demand, self.speed_cap)):
            return 0.
        reserve = self._rolling_reserve(peak + self.ROLL_FADE_MPS)
        x = _unit((left - reserve) / (self.speed_cap * self.LOAD_RISE_S))
        return x*x*(3. - 2.*x)

    def pause_launch(self, now):
        """Liên kết vừa gửi ga 0 do C1 trễ. Không cấp lại thời gian lấy đà."""
        self._last_slow = self._stall_pair = self._recovery_stamp = None
        self._launch_floor = self._roll_pair = None
        self._handoff = False
        self.recovery_extra = self.launch_extra = 0.
        self.last_boost = None
        self._clear_load()
        if self.adaptive_parking:
            # WAIT lặp chỉ dời mốc nhận mẫu, không gia hạn watchdog của chặng.
            if self._wait_after is None:
                self._wait_since = now
            self._wait_after = now
            self._wait_level = 0.
            self._stall_window = None
            self._wait_roll = (now if self._leg_moved and not self.launch_available
                               and not self._latched and self._direction
                               and self._neutral_since is None and self._coast_since is None
                               and self._reverse_wait_at is None and self._reverse_coast_since is None
                               else None)
        if (self.adaptive_parking and self.launch_available
                and not self._leg_moved and self._launch_at is not None):
            self._resume_after = now
            self._resume_first = None
            self.launch_extra = 0.
            self._launch_level = min(self._launch_level, self.throttle_cap)

    def _still_pair(self, previous, stamp, pose, left):
        """Hai vận tốc bằng 0 còn phải khớp độ dời C1 và tiến độ gốc."""
        dt = stamp - previous[0]
        limit = min(self.progress_eps/2, self.motion_eps*dt)
        return (self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S
                and previous[1].distance_to(pose) <= limit
                and abs(previous[2]-left) <= limit
                and abs(previous[1].heading_error_to(pose)) <= radians(1.))

    def _recover_launch(self, t, stamp, stopped, remaining, pose, left):
        """Sau khoảng trống, đòi hai vòng đứng yên độc lập từ sau lệnh trung tính."""
        if (not stopped or self._recovered or pose is None or not all(map(isfinite, (pose.x, pose.y, pose.yaw)))
                or stamp is None or not isfinite(stamp) or not 0. <= t-stamp <= self.LAUNCH_MAX_AGE_S
                or min(remaining, left) <= self.launch_stop_reserve_m or t-self._launch_at >= self.timeout_s
                or self._leg_moved or (self._last_pose_for_launch is not None and stamp < self._last_pose_for_launch)):
            self._end_launch("launch_recovery_rejected")
            return
        self.curve_mode = "launch_recovering"
        self._last_pose_for_launch = stamp
        if stamp <= self._resume_after or t-stamp > self.CURVE_ENTRY_AGE_S:
            return
        if self._resume_first is None or stamp-self._resume_first[0] > self.LAUNCH_SAMPLE_GAP_S:
            self._resume_first = stamp, pose, left
            return
        if stamp == self._resume_first[0]:
            return
        if not self._still_pair(self._resume_first, stamp, pose, left):
            self._end_launch("launch_recovery_rejected")
            return
        self._recovered = True
        self._launch_last_sample = self._resume_first[0]
        self._resume_after = self._resume_first = None

    def _launch(self, t: float, sample_t: float | None, stopped: bool,
                remaining_m: float, effort: float) -> None:
        """Chỉ hỗ trợ lần xuất phát đầu. Nhịp bám 50 Hz có thể đọc lại một mẫu C1 nhiều lần."""
        if self._launch_done:
            return
        # Cần đủ đường cho cả độ trễ và quãng trôi ở ngưỡng dừng quá tốc.
        reserve = self.launch_stop_reserve_m
        controlled = self.adaptive_parking or self.reverse_trial
        max_age = self.LAUNCH_SAMPLE_GAP_S if controlled else self.LAUNCH_MAX_AGE_S
        if not stopped:
            self._end_launch("launch_not_still")
            return
        if sample_t is None or not isfinite(sample_t):
            self._end_launch("launch_no_sample")
            return
        if not 0 <= t - sample_t <= max_age:
            self._end_launch("launch_sample_age")
            return
        if remaining_m <= reserve or (effort >= self.throttle_cap and not self.segment_launch):
            self._end_launch("launch_brake" if remaining_m <= reserve else "launch_cap")
            return
        if (self.segment_launch or self.forward_handoff) and self._last_pose_for_launch is not None:
            # C1 chạy 10 Hz. Mẫu đảo thời gian hoặc hụt một vòng đóng hỗ trợ.
            gap = sample_t - self._last_pose_for_launch
            if gap < 0 or gap > self.LAUNCH_SAMPLE_GAP_S:
                self._end_launch("launch_sample_gap")
                return
        self._last_pose_for_launch = sample_t
        if self.adaptive_parking:
            if self._launch_at is None:
                self._launch_at = t
            elif t-self._launch_at >= self.timeout_s:
                self._end_launch("launch_timeout")
                return
            elif sample_t-self._launch_last_sample > self.LAUNCH_MAX_AGE_S:
                self._end_launch("launch_sample_gap")
                return
            elif sample_t-self._launch_last_sample < self.LAUNCH_SAMPLE_INTERVAL_S:
                return
            # Một mức cho mỗi chiều. Đọc lại mẫu không cấp thêm một nấc.
            self._launch_last_sample = sample_t
            base = min(effort, self.throttle_cap)
            start = self.FORWARD_START if self._direction > 0 else self.REVERSE_START
            self._launch_level = min(self.leg_cap, start)
            self.launch_extra = max(0., self._launch_level - base)
            return
        if self._launch_at is None:
            self._launch_at = t
            self._launch_last_sample = t
            if controlled:
                # Tiến từ 52%, lùi từ 60%. Firmware 1.13 tự giới hạn dốc ga.
                initial = self.LAUNCH_MAX if self._direction < 0 else self.throttle_cap
                self._launch_level = min(self.leg_cap, initial, effort + self.LAUNCH_MAX_EXTRA)
                self.launch_extra = max(0., self._launch_level - min(effort, self.throttle_cap))
            return
        # Không dùng số đo trước lệnh, nhiễu nhỏ giữa hai đồng hồ, hay
        # một khoảng mất dữ liệu để tăng nhiều nấc cùng lúc.
        dt = sample_t - self._launch_last_sample
        if t - self._launch_at >= self.timeout_s or dt > self.LAUNCH_MAX_AGE_S:
            self._end_launch("launch_timeout" if t - self._launch_at >= self.timeout_s else "launch_sample_gap")
        elif dt >= self.LAUNCH_SAMPLE_INTERVAL_S:
            self._launch_last_sample = sample_t
            if controlled:
                # Một nấc mỗi vòng mới, không cộng dồn khi C1 đến trễ.
                self._launch_level = min(self.leg_cap, self._launch_level + self.LAUNCH_STEP)
                self.launch_extra = max(0., self._launch_level - min(effort, self.throttle_cap))
                return
            self.launch_extra = min(self.launch_extra + self.LAUNCH_STEP,
                                    self.LAUNCH_MAX_EXTRA, self.launch_cap - min(effort, self.throttle_cap))

    def _confirm_roll(self, stamp, now, left, along, pose, steer, target):
        """Đòi hai vòng độc lập. Bước 5 mm đơn lẻ chỉ khóa việc tăng nấc."""
        if self._leg_moved or self._direction == 0:
            return
        if (stamp is None or not 0. <= now-stamp < self.LAUNCH_SAMPLE_GAP_S
                or not isfinite(left) or left < 0.):
            return
        previous = self._roll_pair
        if previous and stamp <= previous[0]:
            return
        self._roll_pair = stamp, left, along, pose, steer
        if not previous:
            return
        dt = stamp-previous[0]
        if not self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S:
            return
        gain = previous[1]-left
        if (min(previous[2],along) > self.motion_eps and self.motion_eps*dt < gain < self.overspeed*dt):
            self._moved = self._leg_moved = True
            self._handoff = False
            # Khi mới thoát lấy đà, tốc độ thô đã thấp hơn tốc độ
            # lọc trên cung nhẹ. Chỉ ghi nhận, không cấp ga từ cặp này.
            if (pose is not None and previous[3] is not None and 0. < target
                    and radians(5.) < abs(steer) < self.LOAD_MIN_STEER
                    and previous[4]*steer > 0. and abs(previous[4]-steer) <= radians(1.)
                    and max(along,previous[2]) + self.ROLL_FADE_MPS < target
                    and gain/dt < min(along,previous[2]) and left > self.launch_stop_reserve_m):
                dx,dy=previous[3].to_body(pose.x,pose.y)
                if self._direction*dx > self.motion_eps*dt and abs(dy) <= .0015:
                    self._last_slow = _Sample(stamp,pose,along,target,steer)

    def _recover_roll(self, stamp, pose, direction, t, remaining_m, turn_steer, confirmed_clear, left):
        """Một nhịp bù có hạn trong cùng chặng, khi bo vẫn đang kéo và chưa STOP."""
        old = self._last_slow
        after_wait = self._wait_roll is not None
        if (not confirmed_clear or self._recovered or pose is None
                or not self._leg_moved or self.launch_available or self._latched
                or not self.adaptive_parking or self.reverse_trial
                or self._reverse_wait_at is not None or self._reverse_coast_since is not None
                or self._direction != direction or self._rolling_anchor is None
                or self._launch_remaining is None or self._launch_remaining-max(remaining_m,left) < 2*self.progress_eps
                or min(remaining_m,left) <= self.launch_stop_reserve_m or stamp != self._pi_stamp
                or not 0. <= t-stamp <= self.CURVE_ENTRY_AGE_S
                or t-min(self._motion_at, self._progress_at) >= self.timeout_s
                or (after_wait and (stamp <= self._wait_roll or t-self._wait_roll >= self.timeout_s
                                    or abs(turn_steer) <= radians(5.)))
                or (not after_wait and (old is None or not 0. < stamp-old.stamp < self.timeout_s
                                        or turn_steer*old.steer <= 0.
                                        or old.pose.distance_to(pose) > self.progress_eps
                                        or abs(old.pose.heading_error_to(pose)) > radians(1.)))):
            self._stall_pair = None
            return False
        prev = self._stall_pair
        self._stall_pair = stamp, pose, left, turn_steer
        if prev is None or stamp <= prev[0]:
            return False
        dt = stamp - prev[0]
        if (not self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S
                or prev[1].distance_to(pose) > self.progress_eps/2
                or abs(prev[2]-left) > self.progress_eps/2
                or prev[3]*turn_steer <= 0. or abs(prev[3]-turn_steer) > radians(1.)
                or direction*prev[1].to_body(pose.x, pose.y)[0] < -self.motion_eps*dt
                or abs(prev[1].heading_error_to(pose)) > radians(1.)
                or (after_wait and (stamp-self._wait_roll < self.LOAD_RISE_S
                                    or prev[0] <= self._wait_roll
                                    or not self._still_pair(prev, stamp, pose, left)))):
            return False
        self._recovery_stamp = stamp
        return True

    def _coasting(self, now, stamp, pose, left, speed, demand, neutral):
        """Sau hãm cần hai vòng sau khi bo xác nhận ga 0 để cho phép bám lại."""
        if not neutral:
            self._coast_zero = self._coast_obs = None
            self._coast_ready = False
            return True
        if self._coast_zero is None:
            self._coast_zero = now
        if (stamp is None or pose is None or not self._coast_zero < stamp <= now
                or now-stamp > self.CURVE_ENTRY_AGE_S):
            return True
        previous = self._coast_obs
        if previous is not None and stamp == previous[0]:
            return not self._coast_ready
        self._coast_ready = False
        self._coast_obs = stamp, pose, left, speed
        if previous is None:
            return True
        old_stamp, old_pose, old_left, old_speed = previous
        dt = stamp-old_stamp
        if not self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S:
            return True
        dx, dy = old_pose.to_body(pose.x,pose.y)
        distance = self._direction*dx
        if (min(old_speed,speed) > self.motion_eps and distance >= .002
                and abs(dy) <= .35*distance and old_left-left >= .002
                and max(speed,distance/dt) < demand and left > self.rolling_stop_reserve_m):
            self._coast_ready = True
            return False
        return True

    def update(self, target_mps: float, measured_mps: float, remaining_m: float,
               t: float, *, stationary: bool, launch_sample_t: float | None = None,
               neutral_feedback: bool = False, speed_sample_t: float | None = None,
               turn_steer: float = 0., profile: DriveProfile | None = None,
               raw_pose: Pose | None = None, scan_pending: bool = False,
               predicted_mps: float | None = None, confirmed_clear: bool = False,
               progress_m: float | None = None, applied_fraction: float | None = None) -> float:
        """Cùng luật cho mọi chặng. Giá trị trả về là ga nền có dấu, gồm cả lấy đà."""
        self.recovery_extra = 0.
        self.hold_hint = self.coast_m = None
        last_stamp = self._pi_stamp
        self.turn_extra = 0.
        self.profile_level = self.curve_raw_mps = None
        self.curve_mode = "base"
        if not isfinite(turn_steer):
            raise ValueError("Góc lái không hữu hạn")
        if (speed_sample_t is not None and isfinite(speed_sample_t)
                and speed_sample_t <= t and (last_stamp is None or speed_sample_t > last_stamp)):
            self._pi_stamp = speed_sample_t
        if not all(map(isfinite, (target_mps, measured_mps, remaining_m, t))):
            raise ValueError("Dữ liệu ga không hữu hạn")
        if self._last_t is not None and t < self._last_t:
            raise ValueError("Thời gian quay ngược")
        self._last_t = t
        if abs(measured_mps) > self.overspeed:
            self._end_launch()
            raise ControlStop("C1_OVERSPEED", "Vượt tốc")
        direction = (target_mps > 0) - (target_mps < 0)
        if self.reverse_trial and direction > 0:
            self._end_launch()
            raise ControlStop("C1_TRIAL_DIRECTION", "Bài lùi thẳng không được phát ga tiến")
        reversing = bool(direction and self._direction and direction != self._direction)
        flow = measured_mps * (self._direction or direction)
        if flow < -self.motion_eps:
            # Ở điểm đổi chiều, một vòng C1 lệch vài mm có thể cho tốc độ trái dấu.
            # Chỉ chờ xác nhận khi cả lệnh lẫn phản hồi bo đều trung tính.
            if self._reverse_coast_since is None:
                self._reverse_coast_since = t
            elapsed = t - self._reverse_coast_since
            significant = abs(flow) * max(elapsed, self.LAUNCH_SAMPLE_INTERVAL_S) >= self.progress_eps
            holding_zero = not direction or reversing
            if not holding_zero or not neutral_feedback or elapsed >= self.dwell_s + self.LAUNCH_MAX_AGE_S or significant:
                self._end_launch()
                raise ControlStop("C1_WRONG_DIRECTION", "Xe chuyển động ngược chiều")
        else:
            self._reverse_coast_since = None
        stalled, self._stall_window = self._stall_window, None
        stopped = stationary and abs(measured_mps) <= self.motion_eps
        if self._direction and flow > self.motion_eps and (not self.adaptive_parking or self.reverse_trial):
            self._moved = self._leg_moved = True
        if remaining_m <= self.stop_band and (self.reverse_trial or self._moved or direction):
            self._latched = True

        # Bài lùi chỉ có một chặng. Nhiễu quanh đích không được mở lại ga.
        if not self.reverse_trial and stopped and (not direction or remaining_m > self.stop_band + self.progress_eps):
            self._latched = self._moved = False

        if not neutral_feedback:
            self._neutral_confirmed_at = None
        elif self._neutral_confirmed_at is None:
            self._neutral_confirmed_at = t
        ready = (stopped and self._neutral_since is not None
                 and t - self._neutral_since >= self.dwell_s)
        # Sau PRESET_STEER, vòng đo dùng để giữ ga 0 không cấp ga nền
        # trước lần khởi hành. Đợi đúng vòng mới với phản hồi lái đã khớp.
        if (self.adaptive_parking and not self.reverse_trial and not self._direction
                and direction and stopped and neutral_feedback and last_stamp is not None
                and speed_sample_t == last_stamp and self._wait_after is None):
            return 0.
        if reversing and self.segment_launch:
            # Đợi mẫu C1 mới sau cả xác nhận ga 0 và yêu cầu đổi chiều.
            # Mẫu đứng yên lúc đang chỉnh lái chưa chứng minh xe đã hết trôi.
            if self._reverse_wait_at is None:
                self._reverse_wait_at = t
            ready = (ready and self._neutral_confirmed_at is not None and speed_sample_t is not None
                     and max(self._neutral_confirmed_at, self._reverse_wait_at) < speed_sample_t <= t
                     # Nếu vừa đủ thời gian trả số giữa hai vòng C1,
                     # giữ ga 0 đến vòng mới để chặng sau nhận đúng
                     # nấc khởi hành ngay từ lệnh kéo đầu tiên.
                     and (not self.adaptive_parking or
                          (speed_sample_t != last_stamp
                           and speed_sample_t == launch_sample_t == self._pi_stamp
                           and t-speed_sample_t <= self.CURVE_ENTRY_AGE_S))
                     and (self._wait_after is None or
                          (speed_sample_t > self._wait_after
                           and t-speed_sample_t <= self.CURVE_ENTRY_AGE_S))
                     and t - speed_sample_t <= self.LAUNCH_MAX_AGE_S)
            if not ready and t - self._reverse_wait_at >= self.timeout_s:
                raise ControlStop("C1_REVERSE_WAIT", "Chưa xác nhận được ga 0 và xe đứng yên để đổi chiều")
        else:
            self._reverse_wait_at = None
        if not direction or self._latched or (reversing and not ready):
            self._last_slow = self._stall_pair = self._recovery_stamp = None
            self._roll_pair = self._launch_floor = None
            self._handoff = False
            if self._direction or direction:
                self._end_launch("launch_neutral")
            if not stopped:
                self._neutral_since = None
            elif self._neutral_since is None:
                self._neutral_since = t
            # Bài thẳng không đổi chiều. Một lệnh 0 tạm thời không được
            # cấp thêm một giây khởi hành nếu xe vẫn chưa dịch chuyển.
            if not (self.adaptive_parking or self.reverse_trial):
                self._motion_at = self._progress_at = None
            self._clear_load()
            return 0.0

        if reversing:
            if self.adaptive_parking and not self._leg_moved:
                raise ControlStop("C1_TRIAL_DIRECTION", "Chưa xác nhận chuyển động ở chặng trước")
            if self.may_restart_launch(target_mps):
                self._reset_launch()
                self._motion_at = self._progress_at = None
            self._leg_moved = self._moved = False
        self._direction = direction
        self._neutral_since = None
        self._neutral_confirmed_at = self._reverse_wait_at = None
        # Pi cung cấp độ dài chiếu từ mẫu C1 gốc. Ghi nhận đúng một lần
        # cho mỗi dấu giờ. Nhịp chờ hoặc nhịp vẽ không gia hạn watchdog.
        progress_left = remaining_m if progress_m is None else progress_m
        if progress_m is not None and (not isfinite(progress_m) or progress_m < 0.
                or speed_sample_t is None or speed_sample_t != self._pi_stamp
                or not 0. <= t-speed_sample_t <= self.LAUNCH_MAX_AGE_S):
            raise ControlStop("STALE_POSE", "Mẫu đo tiến độ không hợp lệ")
        if self._wait_after is not None:
            # Mẫu tới sau WAIT có thể đã được quét trước lệnh ga 0.
            # Không dùng mẫu đó để cấp ga hoặc làm mới đồng hồ tiến độ.
            if t-self._wait_since >= self.timeout_s:
                self._end_launch()
                raise ControlStop("C1_NO_PROGRESS", "Hết thời gian chờ vòng C1 mới sau WAIT")
            if (self._motion_at is not None
                    and t-min(self._motion_at, self._progress_at) >= self.timeout_s):
                self._end_launch()
                raise ControlStop("C1_NO_PROGRESS", "Xe mất đà trước khi chờ C1")
            # Khi vẫn lăn đúng chiều, mẫu hợp lệ cho ga nền không cần đủ
            # tuổi để bù. Phần vượt trần bám vẫn đi qua packet và wire_ttl.
            rolling = self._leg_moved and direction*measured_mps > self.motion_eps
            limit = self.LAUNCH_MAX_AGE_S if rolling else self.CURVE_ENTRY_AGE_S
            if (speed_sample_t is None or speed_sample_t == last_stamp or speed_sample_t != self._pi_stamp
                    or speed_sample_t != launch_sample_t or speed_sample_t <= self._wait_after
                    or not 0. <= t-speed_sample_t <= limit):
                self.curve_mode = "wait_fresh"
                return 0.
            self._wait_since = self._wait_after = None
            if rolling:
                self._wait_level = self.throttle_cap
        if self.adaptive_parking and not self.reverse_trial:
            self._confirm_roll(speed_sample_t, t, progress_left, direction*measured_mps,
                               raw_pose, turn_steer, min(abs(target_mps),self.speed_cap))
        fresh = speed_sample_t is None or self._progress_stamp is None or speed_sample_t > self._progress_stamp
        if self.adaptive_parking and self._motion_at is not None:
            # Mẫu đến sau hạn không được cứu watchdog đã hết thời gian.
            fresh = (speed_sample_t is not None and speed_sample_t == self._pi_stamp
                     and speed_sample_t != last_stamp and 0. <= t-speed_sample_t <= self.LAUNCH_MAX_AGE_S
                     and t-min(self._motion_at, self._progress_at) < self.timeout_s)
        if fresh:
            self._progress_stamp = speed_sample_t
            if self._motion_at is None or direction * measured_mps > self.motion_eps:
                self._motion_at = t
            if self._progress_at is None or self._progress_from - progress_left >= self.progress_eps:
                self._progress_at, self._progress_from = t, progress_left
        # Bộ lọc vận tốc còn lưu đà cũ ở đầu chặng. Phải thấy
        # độ dời trên chính chặng này trước khi cho phép dừng sớm.
        if (self._rolling_anchor is None and raw_pose is not None and self.adaptive_parking
                and speed_sample_t is not None and speed_sample_t == self._pi_stamp
                and 0 <= t-speed_sample_t < self.LAUNCH_SAMPLE_GAP_S
                and all(map(isfinite, (raw_pose.x,raw_pose.y,raw_pose.yaw)))):
            self._rolling_anchor = raw_pose
        # Không dùng lần hụt đà cũ sau khi đã tăng tốc hoặc rời cung.
        if measured_mps != 0.:
            self._stall_pair = None
            if (measured_mps*direction <= 0. or abs(measured_mps) >= self.speed_cap
                    or not turn_steer):
                self._last_slow = None
        # Khi đã lăn rồi khựng, C1 cần một cửa sổ để xác nhận đứng
        # yên. Không giữ ga thêm trọn một giây sau khi xác nhận này
        # lặp lại qua nhiều vòng mới. Không áp dụng lúc vừa khởi hành,
        # trả số, đang bò, đang hãm hoặc thiếu mẫu. Dấu và quá tốc đã
        # được kiểm trước đó. Hạn một giây vẫn là giới hạn ngoài.
        if (self.adaptive_parking and not self.reverse_trial and self._leg_moved
                and not reversing and stopped and measured_mps == 0. and not neutral_feedback
                and raw_pose is not None and self._rolling_anchor is not None
                and all(map(isfinite, (raw_pose.x,raw_pose.y,raw_pose.yaw)))
                and self._rolling_anchor.distance_to(raw_pose) >= 2*self.progress_eps
                and not self.launch_available
                and remaining_m > self.launch_stop_reserve_m
                and speed_sample_t is not None and speed_sample_t == self._pi_stamp
                and 0 <= t-speed_sample_t <= self.LAUNCH_MAX_AGE_S
                and (t-speed_sample_t < self.LAUNCH_SAMPLE_GAP_S
                     or (stalled is not None and stalled[1] == speed_sample_t == last_stamp))):
            # Đọc lại một vòng đã chấp nhận không xóa cặp đang đợi, không
            # tăng số lần quan sát và không gia hạn quyền bù của vòng đó.
            # Đo cả độ dời gốc. Tốc độ bằng 0 riêng lẻ không đủ để
            # rút ngắn thời gian chờ khi không có tư thế đối chiếu.
            first, last, count, anchor = stalled or (speed_sample_t, speed_sample_t, 1, raw_pose)
            if (not 0 <= speed_sample_t-last <= self.LAUNCH_SAMPLE_GAP_S
                    or first < max(self._motion_at, self._progress_at)
                    or anchor.distance_to(raw_pose) >= self.progress_eps
                    or abs(anchor.heading_error_to(raw_pose)) > radians(1.)):
                first, count, anchor = speed_sample_t, 1, raw_pose
            elif speed_sample_t > last:
                count += 1
            self._stall_window = first, speed_sample_t, count, anchor
            if count >= 3 and speed_sample_t-first >= self.dwell_s-1e-9:
                self._end_launch()
                raise ControlStop("C1_NO_PROGRESS", "Xe không tiến gần đích, C1 xác nhận đứng yên nhiều vòng giữa chặng")
        if t - min(self._motion_at, self._progress_at) >= self.timeout_s:
            self._end_launch()
            if t - self._progress_at >= self.timeout_s:
                gained = 1000 * (self._progress_from - progress_left)
                reason = (f"Xe không tiến gần đích đủ {self.progress_eps * 1000:g} mm "
                          f"trong {self.timeout_s:g} s (C1 đo {gained:.1f} mm)")
            else:
                reason = f"Xe không tiến gần đích ổn định (C1 chưa xác nhận lăn đúng chiều trong {self.timeout_s:g} s)"
            raise ControlStop("C1_NO_PROGRESS", reason)

        # Dự chừa quãng đường trôi trong thời gian trễ và khi giảm tốc.
        along = direction * measured_mps
        safe_speed, demand, effort = drive_math.throttle(
            remaining_m, self.stop_band, self.coast_decel, self.delay_s,
            target_mps, self.speed_cap, self.feedforward, self.kp, along)

        # Kiểm hãm trước mọi đường trả ga. Dù mất góc khớp hoặc thiếu tư
        # thế thô vẫn không được dùng ga nền khi đã cần thả trôi.
        predicted = along
        if (predicted_mps is not None and isfinite(predicted_mps) and self._leg_moved
                and measured_mps*predicted_mps > 0. and abs(predicted_mps-measured_mps) <= .015001
                and speed_sample_t is not None and 0. <= t-speed_sample_t <= self.CURVE_ENTRY_AGE_S):
            predicted = direction * predicted_mps
        brake = max(along, predicted) >= safe_speed or demand <= self.motion_eps
        if brake and self._coast_since is None and progress_m is not None and self._leg_moved:
            self._coast_since = t
            self._coast_zero = self._coast_obs = None
            self._coast_ready = False
        coast = self._coast_since is not None and self._coasting(
            t, speed_sample_t, raw_pose, progress_left, along, demand, neutral_feedback)
        if brake or coast:
            self._end_launch("launch_brake")
            self._last_slow = self._stall_pair = self._recovery_stamp = None
            self._clear_load()
            self.curve_mode = "brake" if brake else "coast"
            return 0.
        self._coast_since = self._coast_obs = self._coast_zero = None
        self._coast_ready = False
        if self.rolling_map is not None and along > self.motion_eps and self._leg_moved:
            self.coast_m = self.rolling_map.coast_distance(direction, along, turn_steer, applied_fraction)

        if self._wait_roll is not None and t-self._wait_roll >= self.timeout_s:
            self._wait_roll = self._stall_pair = None
        if (self._stall_window is not None and self._stall_window[2] >= 1
                and confirmed_clear and raw_pose is not None and demand > self.motion_eps
                and (self._wait_roll is None or abs(turn_steer) > radians(5.))
                and speed_sample_t == launch_sample_t and stopped and not neutral_feedback):
            if last_stamp != speed_sample_t:
                # Cửa sổ đứng yên mới phải có cặp xác nhận riêng.
                if self._stall_window[2] == 1:
                    self._stall_pair = None
                self._recover_roll(speed_sample_t, raw_pose, direction, t, remaining_m,
                                   turn_steer, confirmed_clear, progress_left)
            if (self._recovery_stamp == speed_sample_t and self._stall_pair
                    and raw_pose == self._stall_pair[1]
                    and turn_steer*self._stall_pair[3] > 0.
                    and abs(turn_steer-self._stall_pair[3]) <= radians(1.)
                    and min(remaining_m,progress_left) > self.launch_stop_reserve_m
                    and 0. <= t-speed_sample_t <= self.CURVE_ENTRY_AGE_S):
                base = min(self.throttle_cap, effort)
                # Chỉ một lần bù trong chặng sau hai vòng xác nhận và
                # phản hồi bo. Không quay lại mức khởi hành 90%.
                cap = min(self.leg_cap, self.TRACKING_CAP)
                self.recovery_extra = max(0., cap-base)
                self.curve_mode = "recovery"
                self._clear_load()
                return direction*base
            if self._recovery_stamp == speed_sample_t:
                self._recovery_stamp = None
        else:
            self._stall_pair = self._recovery_stamp = None
        if self._launch_remaining is None:
            self._launch_remaining = progress_left
        progress = self._launch_remaining - progress_left
        if abs(progress) >= self.progress_eps or along > self.motion_eps:
            # Mẫu sau WAIT báo xe còn đứng nhưng tiến độ nhảy. Không
            # dùng nó để kết thúc lấy đà rồi rơi thẳng xuống ga nền.
            if self._resume_after is not None and stopped:
                self._end_launch("launch_recovery_rejected")
                return 0.
            if self.launch_available and self.adaptive_parking and not self.reverse_trial:
                self._handoff = not self._leg_moved and progress >= 0.
            # Ngừng tăng nấc ngay khi có dấu hiệu lăn. Trong lúc chờ
            # xác nhận không tiếp tục đẩy bằng ga lấy đà.
            self._end_launch("launch_progress")
        tracking = max(0., min(self.throttle_cap, effort))
        # Liên kết dùng bo giả đời cũ không có phần điều tiết theo
        # bảng đo ở cuối hàm. Hạ nhu cầu trước khi chốt nấc nếu xe
        # đang lăn nhanh hơn tốc độ tiếp cận ở cuối chặng.
        if (self.segment_launch and not self.adaptive_parking and not self.reverse_trial
                and self._leg_moved and not self.launch_available
                and remaining_m < self.launch_stop_reserve_m):
            tracking = self._approach_level(tracking, remaining_m, along, demand, applied_fraction, speed_sample_t)
        # Khi C1 đã xác nhận còn lăn sau WAIT, xe trở về luật bám thường.
        # Servo chưa theo kịp lệnh mới chỉ chặn phần bù. Không khởi động
        # lại dốc ga từ 0 vì đọc lại chính mẫu vừa xác nhận chuyển động.
        if self._wait_roll is not None and self._wait_level < self.throttle_cap:
            if (speed_sample_t is None or speed_sample_t != self._pi_stamp
                    or speed_sample_t != launch_sample_t
                    or not self._wait_roll < speed_sample_t <= t
                    or t-speed_sample_t > self.LAUNCH_MAX_AGE_S):
                self._wait_level = 0.
                return 0.
            # Không cộng dồn thời gian mất mẫu hoặc tăng theo nhịp đọc lại.
            if speed_sample_t != last_stamp:
                start = self._wait_roll if last_stamp is None else max(self._wait_roll, last_stamp)
                dt = min(speed_sample_t-start, self.LAUNCH_SAMPLE_GAP_S)
                self._wait_level = min(self.throttle_cap, self._wait_level + self.throttle_cap*dt/self.LOAD_RISE_S)
            if self._wait_level < self.throttle_cap:
                self._wait_level = min(self._wait_level, tracking)
                return direction*self._wait_level
        if (self._handoff and not self._leg_moved and raw_pose is not None
                and direction < 0 and along >= 0. and not neutral_feedback
                and min(progress_left,remaining_m) > self.launch_stop_reserve_m
                and speed_sample_t is not None and speed_sample_t == launch_sample_t
                and 0. <= t-speed_sample_t < self.LAUNCH_SAMPLE_GAP_S
                and along < demand and self._launch_at is not None
                and t-self._launch_at < self.timeout_s):
            self.curve_mode = "roll_confirm"
            return direction*min(self.throttle_cap,max(tracking,self._launch_level))

        waiting = (self.segment_launch and self._launch_at is None and not self._leg_moved
                   and abs(measured_mps) <= self.motion_eps and (not stopped or launch_sample_t is None))
        # Tuổi mẫu quyết định quyền BÙ ở nhịp này. Chỉ khoảng cách
        # giữa hai vòng độc lập mới chứng minh C1 đã bỏ mất vòng.
        # Đợi vòng kế ở ga nền, giữ mốc của lần lấy đà cũ.
        last_launch = self._last_pose_for_launch
        continuous = (launch_sample_t is not None and
                      (last_launch is None or 0. <= launch_sample_t-last_launch <= self.LAUNCH_SAMPLE_GAP_S))
        # Phân biệt vòng đến trễ với mất hẳn một vòng. Một mẫu tới trễ
        # không được tiêu nấc lấy đà rồi chặn luôn các vòng còn lại.
        pending = (scan_pending and self.adaptive_parking and continuous
                   and self.launch_available and not self._leg_moved and stopped and measured_mps == 0.
                   and launch_sample_t == speed_sample_t
                   and self.CURVE_ENTRY_AGE_S < t-launch_sample_t <= self.LAUNCH_MAX_AGE_S
                   and (self._launch_at is None or launch_sample_t != last_launch
                        or t-launch_sample_t >= self.LAUNCH_SAMPLE_GAP_S)
                   and remaining_m > self.launch_stop_reserve_m)
        if (pending and self._launch_at is not None and self._resume_after is None
                and launch_sample_t != last_launch and t-launch_sample_t >= self.LAUNCH_SAMPLE_GAP_S):
            # Đã có ga nhưng vòng mới không đủ tươi. Chỉ phục hồi từ
            # hai phép đo sau mốc này, không đặt lại đồng hồ một giây.
            self.pause_launch(t)
            return 0.
        if self._resume_after is not None:
            # Đây vẫn là lần khởi hành đầu, hành lang lấy đà đã kiểm tại
            # liên kết. confirmed_clear dành riêng cho bù kẹt khi bo đang kéo,
            # không thể dùng cho hai mẫu ga 0 sau khi đợi vòng quét.
            if not neutral_feedback:
                self._resume_first = None
                return 0.
            self._recover_launch(t, launch_sample_t,
                                 stopped and measured_mps == 0.
                                 and speed_sample_t == launch_sample_t == self._pi_stamp,
                                 remaining_m, raw_pose, progress_left)
            if self._resume_after is not None or not self.launch_available:
                return 0.
        if pending:
            self._last_pose_for_launch = launch_sample_t
            self.launch_extra = 0.
            self.curve_mode = "launch_pending"
        elif not waiting:
            self._launch(t, launch_sample_t, (direction > 0 or self.segment_launch) and stopped and measured_mps == 0.0,
                         remaining_m, effort)
        fraction = min(self.leg_cap, tracking + self.launch_extra)
        if (self.adaptive_parking or self.reverse_trial) and self.launch_extra > 0:
            # Đổi tốc độ đặt giữa hai vòng C1 không thể tự đẩy mức ga cao hơn.
            fraction = min(fraction, self._launch_level)
            if self.adaptive_parking:
                self._launch_level = fraction
            self.launch_extra = max(0., fraction - tracking)

        # Tách hoàn toàn lấy đà khỏi bám tốc. Sau khi đã lăn, không được
        # quay về lấy đà cho đến khi đổi chiều và xác nhận trung tính.
        if (not self.adaptive_parking or not self._leg_moved or self.launch_available
                or stationary or neutral_feedback or not self.motion_eps < along
                or launch_sample_t is None or launch_sample_t != speed_sample_t
                or speed_sample_t != self._pi_stamp or raw_pose is None
                or not all(map(isfinite, (raw_pose.x, raw_pose.y, raw_pose.yaw)))
                or not 0. <= t-speed_sample_t <= self.LAUNCH_MAX_AGE_S):
            # Khi góc yêu cầu đổi giữa hai lần đọc cùng vòng, bỏ ngay
            # phần bù cua. Trong lúc bo trả lái chỉ giữ ga nền đã duyệt,
            # không tăng hoặc kéo dài phần bù và không đi qua vùng hãm.
            prior = self._sample
            if (prior is not None and self.last_boost and self.last_boost[:2] == (speed_sample_t, "curve")
                    and speed_sample_t == prior.stamp and not stationary and not neutral_feedback
                    and self.motion_eps < along == prior.speed < demand and demand >= prior.demand
                    and remaining_m > self.launch_stop_reserve_m
                    and 0. <= t-speed_sample_t < self.LAUNCH_SAMPLE_GAP_S):
                fraction = min(self.throttle_cap, abs(self.last_boost[2]), max(fraction, prior.base))
            self._clear_load()
            if self.launch_exit and not self._leg_moved:
                self.curve_mode = self.launch_exit
            return direction * fraction

        sample = _Sample(speed_sample_t, raw_pose, along, demand, turn_steer)
        level = self._regulate(sample, safe_speed, remaining_m, t, tracking, profile, predicted)
        # Cung và đường thẳng cùng dùng quãng còn lại từ C1 gốc và bộ bám.
        # Lệnh dừng, hãm và kiểm tra hướng ở trên luôn ưu tiên.
        if progress_m is not None and not self.reverse_trial:
            left = max(remaining_m, progress_left)
            if turn_steer or self._arrival is not None:
                level = self._approach_level(level, left, along, demand, applied_fraction,
                                             speed_sample_t)
            elif left < self.launch_stop_reserve_m and along > demand > self.motion_eps:
                # Đoạn thẳng không chịu tải cua. Giữ điều tốc tỷ lệ để
                # không bò cả đoạn cuối ở nấc thấp nhất.
                level *= max(.5, 1. - .7 * (1. - demand / along))
        return direction * level

    def _approach_level(self, level, left, along, demand, applied, stamp):
        """Hạ từng nấc theo phản hồi bo và tốc độ dọc, một lần cho mỗi vòng C1."""
        if (self.reverse_trial or not self._leg_moved or self.launch_available
                or left >= self.launch_stop_reserve_m or stamp is None
                or level <= 0. or applied is None or not isfinite(applied) or applied <= 0.):
            return level
        prev = self._arrival
        if prev is not None and stamp == prev[0]:
            return min(level, prev[1])
        if prev is None or stamp - prev[0] > self.LAUNCH_SAMPLE_GAP_S:
            if along <= demand + self.motion_eps:
                return level
            cap, changed = min(applied, self.throttle_cap), stamp - self.LOAD_RISE_S
        else:
            cap, changed = prev[1:]
        # Hạ nấc trước khi chạm biên hãm cứng. Cần chờ phản ứng
        # truyền động và thêm một quan sát C1 sau khi thay đổi ga.
        horizon = self.delay_s + self.LOAD_RISE_S + self.LAUNCH_MAX_AGE_S
        brake_ahead = self.stop_band + along*horizon + along**2 / (2*self.coast_decel)
        step = drive_math.THROTTLE_STEP_PERCENT / 100.
        if stamp - changed >= self.LOAD_RISE_S - 1e-9:
            if along > demand + self.motion_eps or left <= brake_ahead:
                # Khi đã dư tốc không ép ga tối thiểu theo bảng tải.
                # Mức giữ lăn đã đo có thể lớn hơn nhu cầu ở điểm đổi chiều.
                cap = max(step, round(min(cap, applied) - step, 6))
                changed = stamp
            elif (along < demand - self.ROLL_FADE_MPS
                  and left > self.rolling_stop_reserve_m + self.speed_cap*self.LAUNCH_MAX_AGE_S
                  and along > self.motion_eps):
                cap = min(level, cap + step)
                changed = stamp
        self._arrival = stamp, cap, changed
        return min(level, cap)

    def _rolling_speed(self, sample, old, older):
        # Kiểm từng khoảng độc lập theo chiều chuyển động của chặng.
        def interval(a, b):
            if a is None or b is None or a.pose is None or b.pose is None:
                return None
            if not all(isfinite(v) for s in (a, b) for v in (
                    s.stamp, s.pose.x, s.pose.y, s.pose.yaw, s.speed, s.steer)):
                return None
            dt = b.stamp - a.stamp
            if not self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S:
                return None
            dx, dy = a.pose.to_body(b.pose.x, b.pose.y)
            dx *= self._direction
            raw = dx / dt
            if (not self.motion_eps < raw < self.overspeed
                    or abs(dy) > max(.35 * dx, .0015 if dx < .002 else 0.)
                    or a.pose.distance_to(b.pose) >= self.overspeed * dt):
                return None
            return dx, dt, raw

        current = interval(old, sample)
        if current is None:
            return None
        dx, dt, raw = current
        # Giữ nguyên đường đo thông thường từ 2 mm.
        if dx >= .002:
            return raw

        previous = interval(older, old)
        if previous is None:
            return None
        prev_dx, prev_dt, prev_raw = previous
        _, span_y = older.pose.to_body(sample.pose.x, sample.pose.y)
        if prev_dx + dx < .003 or abs(span_y) > .35*(prev_dx+dx):
            return None

        # Cả hai vòng phải cùng hướng cua và không tăng tốc vượt vùng nhiễu.
        for a, b in ((older, old), (old, sample)):
            if (a.steer * b.steer <= 0. or abs(b.steer-a.steer) > radians(3)
                    or not self.rolling_bend(a.steer) or not self.rolling_bend(b.steer)
                    or abs(a.pose.heading_error_to(b.pose)) > radians(3)
                    or min(a.speed, b.speed) <= self.motion_eps):
                return None
        if raw > prev_raw + self.motion_eps or sample.speed > old.speed + self.motion_eps:
            return None
        # Chỉ gộp sau khi từng khoảng đã xác nhận lăn đúng chiều.
        return max(raw, (prev_dx + dx) / (prev_dt + dt))

    def _approach_weight(self, sample, old, older, predicted, left, age):
        """Nhả tải trước khi phải về 0 nếu hai vòng C1 cho thấy xe đang tăng tốc."""
        if (old is None or sample.steer*old.steer < 0.
                or sample.speed < self.speed_cap/2 or sample.speed <= old.speed
                or not 0. <= age < self.LAUNCH_SAMPLE_GAP_S):
            return 1.
        raw = self._rolling_speed(sample, old, older)
        if raw is None or raw <= sample.speed:
            return 1.
        # 10:22, vận tốc lọc còn 8,2 cm/s khi độ dời gốc đã đạt
        # 11,2 cm/s. Chừa thêm một lần tăng đã đo, không tích phân IMU.
        growth = min(self.ROLL_FADE_MPS, sample.speed-old.speed)
        peak = min(self.overspeed, max(raw, predicted) + growth)
        brake = self.stop_band + peak*self.delay_s + peak*peak/(2*self.coast_decel)
        window = peak*(self.LOAD_RISE_S + self.LAUNCH_MAX_AGE_S)
        # Dự báo một chu kỳ quét. Số đo quãng trôi chỉ có thể làm
        # nhả bù sớm hơn. Không giảm dự phòng của giới hạn hãm cứng.
        if self.coast_m is not None:
            brake = max(brake, self.stop_band + self.coast_m)
        lead = min(self.LAUNCH_SAMPLE_GAP_S, sample.stamp-old.stamp)
        return _unit((left - brake - peak*lead)/window)

    def _regulate(self, sample, safe_speed, left, now, tracking, profile, predicted):
        """Tách ga lăn cơ sở và phần vượt trần bám cần kiểm thêm hành lang."""
        old = self._sample
        same = old is not None and old.stamp == sample.stamp
        age = now - sample.stamp
        speed, demand = sample.speed, sample.demand
        # Chỉ dùng góc đã khớp với bo. Sai số tốc độ có dấu theo chặng.
        # Không giảm ga đột ngột vì đổi nhãn cung hoặc vừa đi qua 10 độ.
        x = _unit(abs(sample.steer) / self.CURVE_FULL_STEER)
        turn = x*x*(3.-2.*x)
        headroom = _unit((safe_speed-max(speed, predicted)) / self.ROLL_FADE_MPS)
        error = demand - speed
        # Tắt dần bù cản khi dư tốc, không tích phân khi xe đang kẹt.
        fade = min(headroom, _unit(1. + error / self.ROLL_FADE_MPS))
        drag = self.REVERSE_ROLL_BIAS if self._direction < 0 else self.FORWARD_ROLL_BIAS
        bias = drag + turn * max(0., self.throttle_cap - self.feedforward - drag)
        # BNO085 chỉ hiệu chỉnh nhỏ khi C1 xác nhận đang lăn. Không cấp
        # thêm quyền bù dựa riêng vào gia tốc, không đổi vận tốc đo.
        correction = self.kp * (speed-predicted)
        if same or speed >= demand:
            correction = min(0., correction)
        # Khi bò lùi, bù phần ga cơ sở mất do giới hạn tốc độ tiếp
        # cận. Chỉ bù lúc còn thiếu tốc và còn dư quãng hãm, tối đa 52%.
        if (self._direction < 0 and not self.reverse_trial and old is not None
                and sample.steer*old.steer > 0. and max(speed, predicted) < demand
                and 0. <= sample.stamp-old.stamp <= self.LAUNCH_SAMPLE_GAP_S
                and age < self.LAUNCH_SAMPLE_GAP_S and safe_speed < self.speed_cap):
            deficit = _unit((demand-max(speed,predicted))/self.ROLL_FADE_MPS)
            bias += self.REVERSE_ROLL_BIAS*turn*deficit
        if (self.rolling_map is not None and profile is None and age <= self.CURVE_ENTRY_AGE_S
                and self.motion_eps < speed < demand and predicted < demand
                and left > self.rolling_stop_reserve_m):
            self.hold_hint = self.rolling_map.lookup(self._direction, speed, sample.steer)
            if self.hold_hint is not None:
                # Chỉ bù phần thiếu so với số đo trong cùng vùng tải.
                # Điểm học không cấp quyền vượt trần hoặc giữ ga khi hãm.
                bias += min(.02, max(0., self.hold_hint - tracking - bias))
        base = max(0., min(self.throttle_cap, tracking + fade*bias + correction*turn))
        # Khi chỉ dư tốc thoáng qua, nhả phần ga nền theo thời gian C1
        # thay vì nhảy từ 52% về 41%. Không giữ bù vượt trần hoặc trì hoãn hãm.
        if (old is not None and sample.steer * old.steer > 0. and demand >= old.demand
                and left > self.rolling_stop_reserve_m and age < self.LAUNCH_SAMPLE_GAP_S
                and 0. <= sample.stamp-old.stamp <= self.LAUNCH_SAMPLE_GAP_S
                and speed < self.speed_cap + self.ROLL_FADE_MPS):
            release = (self.throttle_cap-self.feedforward) / self.LOAD_RISE_S
            base = max(base, old.base - release * (sample.stamp-old.stamp))
        # Giảm trước phần bù, rồi tới ga nền. Nhánh này chỉ có
        # quyền hạ ga khi xe đang tăng tốc. Phép kiểm hãm vẫn ở đầu.
        weight = (self._approach_weight(sample, old, self._older, predicted, left, age)
                  if not same else self._approach)
        if self.coast_m is not None and not same:
            # Nếu có mẫu cùng chiều, tải và góc, dành thời gian nhả
            # riêng theo quãng trôi đã đo. Không ngoại suy lên ga cao.
            weight = min(weight, _unit((left-self.stop_band-self.coast_m) /
                                      (max(speed,predicted)*self.LOAD_RISE_S)))
        self._approach = weight
        base = min(base, self.feedforward + weight*(self.throttle_cap-self.feedforward))
        straight = old is not None and sample.steer == old.steer == 0.
        # Đường tốc độ đi xuống liên tục khi gần đích. Một thay đổi
        # rất nhỏ của tốc độ đặt không phải là lệnh ngắt ga khi cả
        # vận tốc đo lẫn dự báo vẫn thấp hơn đích một khoảng rõ rệt.
        reducing = old is not None and demand < old.demand
        if (reducing and left > self.launch_stop_reserve_m and weight == 1.
                and old.demand-demand <= .1*self.motion_eps
                and max(old.speed,speed,predicted) < demand-self.ROLL_FADE_MPS):
            reducing = False
        if same:
            # Cùng vòng không tăng ga nền theo thay đổi góc hoặc đích tốc độ.
            base = min(base, old.base)
            if base < old.base:
                self._sample = replace(old, base=base)
            # Một vòng chỉ được tính một lần, kể cả khi mục tiêu được
            # cập nhật ở 50 Hz. Không khôi phục mức đã nhả trên vòng đó.
            if (sample.pose != old.pose or speed != old.speed or reducing
                    or (not straight and sample.steer * old.steer <= 0.)
                    or abs(sample.steer-old.steer) > radians(3)
                    or age >= self.LAUNCH_SAMPLE_GAP_S
                    or left <= self._rolling_reserve(max(speed, predicted) + self.ROLL_FADE_MPS)
                    or predicted >= demand):
                self._load_level = 0.
            self.turn_extra = max(0., self._load_level-base)
            self.curve_mode = "hold" if self.turn_extra else "tracking"
            if age >= self.LAUNCH_SAMPLE_GAP_S:
                self.curve_mode = "curve_sample_age"
            return base

        # Ước lượng tải chỉ được cập nhật bởi hai vòng độc lập. Hạn
        # của gói cũ không được biến thành trần của vòng mới.
        prior_level = self._measured_load
        self._measured_load = 0.
        older, self._older = self._older, old
        self._sample = replace(sample, base=base)
        self._load_level = 0.
        self.curve_mode = "tracking"
        if old is not None and (speed > old.speed or sample.steer*old.steer <= 0.
                or not self.LAUNCH_SAMPLE_INTERVAL_S <= sample.stamp-old.stamp <= self.LAUNCH_SAMPLE_GAP_S):
            self._last_slow = None
        if old is None or age > self.CURVE_ENTRY_AGE_S:
            return base
        dt = sample.stamp - old.stamp
        if not self.LAUNCH_SAMPLE_INTERVAL_S <= dt <= self.LAUNCH_SAMPLE_GAP_S:
            return base
        raw = self._rolling_speed(sample, old, older)
        if raw is None:
            return base
        self.curve_raw_mps = raw
        # Cung nhẹ cũng có thể bị hụt đà. Chỉ ghi nhận nếu góc
        # ổn định và hai phép đo cùng xác nhận chậm lại.
        wide_loss = (radians(5.) < abs(sample.steer) < self.LOAD_MIN_STEER
                     and abs(sample.steer-old.steer) <= radians(1.)
                     and min(speed,raw) > self.motion_eps and raw < old.speed)
        if ((abs(sample.steer) >= self.LOAD_MIN_STEER or wide_loss) and sample.steer*old.steer > 0.
                and max(raw, speed) < demand - self.ROLL_FADE_MPS
                and speed <= old.speed and left > self.launch_stop_reserve_m):
            self._last_slow = sample
        else:
            self._last_slow = None
        bend = self.rolling_bend(sample.steer) and sample.steer*old.steer > 0.
        if (not max(raw, speed) < demand or reducing
                or (demand < old.demand and raw >= demand-self.ROLL_FADE_MPS)
                or not (straight or bend) or self.reverse_trial
                or left <= self.rolling_stop_reserve_m
                or self._launch_remaining-left < self.progress_eps):
            return base

        # Độ dời nhanh và tốc độ lọc phải cùng xác nhận hụt tốc.
        # Còn ít khoảng hãm hoặc xe lấy lại đà thì tự nhả phần bù.
        deficit = demand - max(raw, speed)
        loss = min(deficit, max(0., speed - raw) * .5)
        if predicted >= demand:
            return base
        need = _unit((deficit + loss + .5*(speed-predicted)) / self.ROLL_FADE_MPS)
        room = self.rolling_room(left, speed, raw, predicted, demand)
        cap = self.FORWARD_CURVE_CAP if self._direction > 0 else self.CURVE_CAP
        # Bảng hiệu chuẩn chỉ cung cấp mốc đo lực. Không chọn luật theo thế đỗ.
        if profile is not None:
            self.profile_level = profile.lookup(self._direction, demand, sample.steer)
            if self.profile_level is not None:
                cap = min(cap, max(self.throttle_cap, self.profile_level + self.kp * deficit))
        extra = max(0., min(cap, self.leg_cap) - self.throttle_cap)
        # Chiều lùi cần nhiều lực hơn. Khi cả hai vòng đều thiếu tốc
        # trên cùng cung thì giữ phần bù đã học, không tăng từ mẫu lặp.
        # Cản lăn có thể tăng cả trên đường thẳng. Cho phép bù tới 80%
        # khi cả hai vòng đều thiếu tốc và còn đủ đường hãm. Không tăng
        # ga chỉ vì đang lấy đà, đọc lại một vòng hoặc sắp tới điểm dừng.
        sustained = (left > self.launch_stop_reserve_m
                     and self.motion_eps < old.speed < old.demand
                     and max(raw, speed, predicted) <= old.speed + self.motion_eps)
        if straight and not sustained:
            return base
        load = max(turn, _unit((old.demand-old.speed)/self.ROLL_FADE_MPS) if sustained else 0.)
        if self._direction < 0 and speed < old.speed and raw < old.speed:
            load += (1. - load) * turn * need
        # Thu phần vượt trần bám trước khi bắt đầu trả ga nền.
        if weight < 1.:
            return base
        if self.hold_hint is not None and extra > 0.:
            # Nội suy từ mức giữ lăn đã quan sát tới mức yêu cầu khi
            # hụt tốc. Tránh bước tăng lớn ngay khi chỉ thiếu vài mm/s.
            floor = _unit((self.hold_hint-self.throttle_cap)/extra)
            load = min(max(load, floor), floor + _unit(deficit/extra))
        wanted = extra * load * need * min(room, headroom)
        # Lần đầu vào cung không nhảy thẳng lên trần. Mức bù bị cắt
        # ngay nếu mất điều kiện. Không tích lũy qua vòng bị bỏ.
        rise = extra * dt / self.LOAD_RISE_S
        self.turn_extra = min(wanted, max(0., prior_level-base) + rise)
        self._load_level = base + self.turn_extra
        self._measured_load = 0.
        if self.turn_extra:
            self.curve_mode = "feedback"
        return base

    def rolling_level(self, tracking, previous, *, same):
        """Ghép phần bù sau khi liên kết xác nhận đủ vùng dừng."""
        level = abs(tracking) + self.turn_extra
        if same:
            if not previous and self.turn_extra:
                self.curve_mode = "old_scan"
            level = min(level, abs(previous) if previous and previous*tracking > 0 else 0.)
        level = max(abs(tracking), level)
        self.turn_extra = level - abs(tracking)
        if not same or self.turn_extra:
            self._load_level = level if self.turn_extra else 0.
        return self._direction * level

    def packet(self, tracking, proposed, stamp, sent, *, same, deadline):
        """Chốt cả lấy đà lẫn bù cua theo một hạn tuyệt đối của mẫu gốc.

        Trả về ga nền, lệnh, hạn tương đối và loại lệnh cho cả I/O và đối chiếu.
        Giữ độ chính xác trước khi chốt hạn và chọn nấc tại biên gửi.
        """
        launch = self.launch_extra > 0.
        if launch:
            base = max(0., abs(tracking)-self.launch_extra)
            # Giữ ga nền đã duyệt tới khi đủ mẫu mới thay vì tự rơi
            # xuống 48% trong các lần đọc lại của cùng vòng C1.
            if (same and self._launch_floor is not None and self._launch_floor[0] == stamp
                    and self._direction < 0 and self.launch_available and stamp is not None
                    and 0. <= sent-stamp < self.LAUNCH_SAMPLE_GAP_S):
                base = min(abs(tracking), self.throttle_cap, self._launch_floor[1])
            # Nếu đang lấy đà, không rơi dưới trần ga bám chỉ vì phần
            # vượt trần vừa hết hạn. Không tăng trên mẫu chưa được duyệt.
            if (same and self.last_boost and self.last_boost[:2] == (stamp, "launch")
                    and sent-stamp < self.LAUNCH_SAMPLE_GAP_S):
                base = min(self.throttle_cap, abs(tracking), abs(self.last_boost[2]))
            tracking = base if tracking > 0. else -base
        mode = "launch" if launch else "curve"
        if self.recovery_extra > 0. and not launch and self._recovery_stamp == stamp:
            proposed = tracking + self._direction*self.recovery_extra
            mode = "recovery"
        if (stamp is None or not tracking*proposed > 0. or abs(proposed) <= abs(tracking)
                or not 0. <= sent-stamp < self.LAUNCH_SAMPLE_GAP_S):
            return tracking, tracking, None, "base"
        age = sent-stamp
        # Thời gian nhả phụ thuộc tải, không tạo trần thứ hai
        # tại lúc đóng gói. Trần và hành lang phải đạt từ bước điều tốc.
        fade_time = self.BOOST_VALIDITY_S - .040
        if mode == "curve":
            limit = self.CURVE_CAP if self._direction < 0 else self.FORWARD_CURVE_CAP
            sample = self._sample
            if (not sample or sample.stamp != stamp or self._approach < 1.
                    or not self.motion_eps < sample.speed < sample.demand
                    or proposed*self._direction <= 0.):
                return tracking, tracking, None, "base"
            deficit = sample.demand - sample.speed
            if not same:
                if self.curve_raw_mps is None or self.curve_raw_mps >= sample.demand:
                    return tracking, tracking, None, "base"
                deficit = min(deficit, sample.demand - self.curve_raw_mps)
            proposed = self._direction * min(abs(proposed), limit, self.leg_cap)
            # Giữ thời gian nhả tối thiểu cho hai nhịp liên tiếp.
            # Quá sát hạn thì giảm ngay từ gói đầu, không đợi cắt đột ngột.
            fade_time += .020*(1. - _unit(deficit/self.ROLL_FADE_MPS))
        room = _unit((self.LAUNCH_SAMPLE_GAP_S-age) / fade_time)
        if not same and age <= self.CURVE_ENTRY_AGE_S:
            level = tracking + (proposed-tracking)*room
            return tracking, level, self.BOOST_VALIDITY_S, mode
        prior = self.last_boost
        if not same or not prior or prior[:2] != (stamp, mode) or deadline is None:
            return tracking, tracking, None, "base"
        _, _, previous, peak = prior
        ms = int((deadline-sent)*1000)
        if previous*proposed <= 0. or ms <= 40:
            return tracking, tracking, None, "base"
        # Không đợi tới sát hạn rồi cắt toàn bộ phần bù. Mức giảm tính
        # từ biên độ đầu vòng, độc lập số lần bộ điều khiển đọc lại.
        ttl = min(self.BOOST_VALIDITY_S, ms/1000.)
        # Trải đều phần nhả trên cả khoảng có thể giữ, thay vì dồn
        # vào hai nhịp cuối khi thời gian xử lý một vòng dao động.
        fade = _unit((ttl-.040)/fade_time)
        if mode == "launch" and self.adaptive_parking and self.launch_available:
            # Giữ biên độ đã cấp trong hạn cũ, chỉ được giảm theo yêu cầu
            # mới. wire_ttl vẫn trừ thời gian gửi và trả về nền khi sát hạn.
            fade = room = 1.
        if mode == "curve":
            # Chia phần còn lại theo số nhịp 20 ms còn có thể gửi.
            # Gần hạn chỉ còn một lần nhả trước khi phải về ga nền.
            fade = min(fade, .5 + .5*_unit((ttl-.080)/.020))
        # Trừ theo biên độ đầu vòng, không nhân thêm vào mức đã giảm
        # ở nhịp trước. Không tăng lệnh khi đọc lại cùng một vòng C1.
        level = min(abs(previous), abs(proposed), abs(tracking)+peak*min(fade,room))
        if level <= abs(tracking):
            return tracking, tracking, None, "base"
        return tracking, level if proposed > 0. else -level, ttl, mode

    def wire_ttl(self, stamp, decided, write_at, ttl, *, same):
        """Trừ thời gian kiểm cuối và dự phòng đóng khung, không cấp lại hạn."""
        if ttl is None or stamp is None or not 0. <= decided-stamp <= write_at-stamp:
            return None
        # Trên Pi mất tới 5,65 ms khi đóng khung và ghi gói bù.
        # Trừ dự phòng ở gói phát lại để hạn gốc không trượt theo I/O.
        left_ms = int(1000.*(decided+ttl-write_at)) - (6 if same else 1)
        max_age = self.LAUNCH_SAMPLE_GAP_S if same else self.CURVE_ENTRY_AGE_S
        if left_ms <= 40 or write_at-stamp >= max_age:
            return None
        return left_ms/1000.

    def commit_packet(self, stamp, base, level, mode):
        """Chỉ gọi sau khi ghi thành công. Một vòng đã nhả hết không bù lại."""
        # Chỉ tiêu lần bù khi gói vượt nền thật sự tới cổng. Việc làm
        # tròn, mất hạn hoặc hủy gói chưa phải là một lần bù thành công.
        if mode == "recovery" and abs(level) > abs(base):
            self._recovered = True
        elif stamp is not None and self._recovery_stamp == stamp:
            self._recovery_stamp = self._stall_pair = None
        if mode == "launch":
            self._launch_floor = stamp, min(abs(level), self.throttle_cap)
        elif self._launch_floor and self._launch_floor[0] == stamp:
            self._launch_floor = stamp, min(self._launch_floor[1], abs(level))
        else:
            self._launch_floor = None
        if mode == "base":
            self.last_boost = None
            return
        peak = abs(level-base)
        if self.last_boost and self.last_boost[:2] == (stamp, mode):
            peak = self.last_boost[3]
        if mode == "curve" and (not self.last_boost or self.last_boost[0] != stamp):
            self._measured_load = abs(level)
        self.last_boost = stamp, mode, level, peak
