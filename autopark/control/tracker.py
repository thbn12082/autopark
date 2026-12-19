"""Bám quỹ đạo: feedforward góc lái từ quỹ đạo + phản hồi sai số ngang và sai số hướng.

Luật lái (tâm trục sau là điểm tham chiếu, dùng cho cả tiến và lùi):

    δ = δ_ff + dir·k_θ·e_θ − atan(k_y·e_y / (|v| + v_ε))

- δ_ff: góc lái danh nghĩa của quỹ đạo tại điểm gần nhất (độ cong của cung Hybrid A*
  hoặc Reeds–Shepp). Không có số hạng này, Pure Pursuit thuần cắt cua trên cung bán
  kính nhỏ và tích lũy sai số hướng.
- e_θ = hướng quỹ đạo − hướng xe; e_y = độ lệch ngang của xe trong hệ điểm quỹ đạo
  (dương = xe ở bên trái quỹ đạo).
- Khi lùi (dir = −1) số hạng hướng đổi dấu vì đánh lái trái làm hướng xe giảm;
  số hạng ngang giữ nguyên dấu vì lùi với bánh lái phải vẫn đưa đuôi xe sang phải.

Tốc độ theo hồ sơ của quỹ đạo, giới hạn thêm bởi quãng còn lại tới cuối đoạn; dừng
hẳn ở điểm đổi chiều rồi mới sang đoạn kế. Bộ này chỉ dùng trạng thái được cấp vào
`update()`: trong phiên mô phỏng là mẫu của `SimFeedback` (mặc định lý tưởng, có thể thêm trễ, nhiễu, mất mẫu), qua
VehicleIO là trạng thái đo (telemetry + nguồn tư thế; hiện chỉ có `SimTruthPose`), trong `rollout` là trạng thái thật
của xe mô phỏng.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from autopark.control import drive_math
from autopark.control.parking_progress import can_join_next_leg, on_return_straight
from autopark.control.steering_response import MeasuredTurn, SteeringResponse, wide_reverse_limit
from autopark.domain.types import Pose, VehicleConfig, VehicleState, clamp, wrap_angle
from autopark.planning.trajectory import Trajectory


@dataclass
class TrackerParams:
    k_heading: float = 1.5
    k_lateral: float = 1.2
    v_eps: float = 0.08
    creep_speed: float = 0.03
    stop_distance: float = 0.01
    stop_speed: float = 0.005
    search_window: int = 40
    lookahead: float = 0.15          # chỉ để hiển thị điểm phía trước
    ff_preview_time: float = 0.3     # s: lấy góc lái danh nghĩa ở điểm xe sẽ tới sau khoảng này, bù trễ đổi lái
    preset_steer: bool = True        # đứng yên chỉnh lái ở đầu đoạn (cần phần cứng cho phép đánh lái tại chỗ)
    preset_tolerance: float = math.radians(3.0)
    # Software bounds, not a claim that physical localization is calibrated.
    cusp_xy_tolerance: float = 0.03
    cusp_yaw_tolerance: float = math.radians(5.0)
    braking_latency_s: float = 0.0  # Allowance for command/actuator delay; not physical calibration.
    lateral_deadband_m: float = 0.0
    heading_deadband_rad: float = 0.0
    hold_final_stop: bool = False  # Giữ ga 0 khi tư thế dự báo được thay bằng mẫu đứng yên.

    # Bằng 0 khi nguồn điều khiển không dùng bù tải lùi của FSD.
    reverse_load_reserve_m: float = 0.

    def __post_init__(self):
        if isinstance(self.braking_latency_s, bool) or not math.isfinite(self.braking_latency_s) or self.braking_latency_s < 0:
            raise ValueError("braking_latency_s phải hữu hạn và >= 0")
        for name in ("lateral_deadband_m", "heading_deadband_rad", "reverse_load_reserve_m"):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} phải hữu hạn và >= 0")
        for name in ("cusp_xy_tolerance", "cusp_yaw_tolerance"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} phải hữu hạn và > 0")


@dataclass(frozen=True)
class TrackerOutput:
    target_speed: float      # có dấu
    target_steer: float
    segment: int
    index: int
    distance_to_end: float
    lateral_error: float
    heading_error: float
    lookahead: Pose | None
    done: bool
    phase: str               # PRESET_STEER, TRACK, STOP_AT_CUSP, CUSP_POSE_ERROR, DONE


class TrajectoryTracker:
    def __init__(self, trajectory: Trajectory, cfg: VehicleConfig, params: TrackerParams | None = None):
        self.traj = trajectory
        self.cfg = cfg
        self.p = params or TrackerParams()
        self.segment = 0
        self.index = trajectory.segments[0][0]
        self.done = False
        self._holding_stop = False
        self.failed = False
        self.presetting = self.p.preset_steer
        self._corner_time = None
        self._turned_at = None
        self._last_steer = None
        self._response = None
        self._forward_response = None
        self._turn_feedback = MeasuredTurn(cfg.wheelbase)
        self.steering_gain = None
        self.reverse_gains = None
        self.forward_gains = None
        self.turn_sample = None
        self.coast_confirmed = False
        self._forward_setup = (trajectory.reverse_corner_reserve_m > 0 and trajectory.n_cusps == 1
                               and tuple(trajectory.points[a].direction for a, _ in trajectory.segments) == (1, -1))
        if self._forward_setup:
            self._response = SteeringResponse(cfg.wheelbase, max_nominal=math.radians(16.))
        if (trajectory.reverse_corner_reserve_m > 0 and trajectory.n_cusps == 2
                and tuple(trajectory.points[a].direction for a, _ in trajectory.segments) == (-1, 1, -1)
                and all(abs(pt.steer) <= math.radians(13.) + 1e-9 for pt in trajectory.segment_points(0))
                and all(abs(pt.steer) < 1e-6 for pt in trajectory.segment_points(2))):
            # Bộ ước lượng tại chỗ chỉ học được cung tới 13°. Với cung
            # gắt hơn, giữ hiệu chỉnh từ bảng và cặp đo C1, BNO085.
            self._response = SteeringResponse(cfg.wheelbase)

    def _corner_steer(self, state: VehicleState, requested: float, remaining: float) -> float:
        """Giảm tải trên cung lùi khi tốc độ C1 giảm. Không sửa đích hay ga."""
        # Dưới 4,5 cm/s thì giữ góc vừa phải. Khi đã lăn đủ nhanh,
        # trả dần quyền chỉnh hướng cho luật bám theo sai số ngang và góc.
        reserve = self.traj.reverse_corner_reserve_m
        approach = clamp((remaining - reserve) / .075, 0., 1.)
        # Góc lùi lớn khi mới vào cua làm mất đà trước khi cửa sổ
        # 300 ms kịp hết mẫu thẳng. Chừa lực lăn, chỉ mở thêm góc
        # khi vận tốc trên cung đã ổn định qua một cửa sổ đo.
        low_speed_limit = math.radians(18.5 + 2.5 * approach)
        rolling = clamp((-state.speed - .045) / .055, 0., 1.)
        # Tốc độ C1 lúc mới bẻ lái còn chứa đoạn thẳng (cửa sổ 0,3 s
        # và trễ công bố). Chỉ dùng nó để mở thêm lái sau khi vào cung.
        if abs(state.steer) < math.radians(15) or requested * state.steer <= 0:
            self._turned_at = None
        elif self._turned_at is None:
            self._turned_at = state.t
        elapsed = 0. if self._turned_at is None else state.t - self._turned_at
        low_speed_limit -= math.radians(2.) * clamp(1. - max(0., elapsed-.20)/.25, 0., 1.)
        rolling *= clamp((elapsed - .45)/.10, 0., 1.)
        limit = min(self.cfg.max_steer, low_speed_limit)
        limit += (self.cfg.max_steer - limit) * rolling
        target = clamp(requested, -limit, limit)

        # Bước vào cua từ đoạn thẳng từng nhảy hơn 20° chỉ trong một nhịp.
        # Khi đã chạy, giới hạn bước tăng theo tốc độ servo và góc đặt bo
        # phản hồi. Không dùng góc dự báo để bỏ qua pha chỉnh lái lúc đứng.
        previous, self._corner_time = self._corner_time, state.t
        if self.presetting or previous is None or abs(target) <= abs(state.steer):
            return target
        step = self.cfg.max_steer_rate * clamp(state.t - previous, 0., .02)
        return state.steer + clamp(target - state.steer, -step, step)

    def _adjustment_steer(self, state, nominal, requested, remaining, direction, forward_arc=False):
        """Giữ lực lăn trên cung lùi và khi tiến chỉnh trước khi lùi thẳng."""
        # Giảm phần bẻ thêm ở cuối chặng và khi xe mất đà. Không cắt
        # góc danh nghĩa của đường đã kiểm, không cản thao tác trả lái.
        if nominal * (requested - nominal) > 0.:
            reserve = self.traj.reverse_corner_reserve_m or self.p.reverse_load_reserve_m
            approach = clamp((remaining - .04) / reserve, 0., 1.)
            rolling = clamp((direction * state.speed - .025) / .045, 0., 1.)
            # Khi tiến chỉnh, chừa góc lái dự phòng đến khi đo được đáp ứng.
            limit = math.radians(17.5 + 2. * approach + .5 * rolling if direction < 0 else 17.5)
            response = (self._response if self._forward_setup or (direction < 0 and self.traj.rolling_turns)
                        else self._forward_response)
            if response is not None:
                # Chỉ bù phần hụt góc đã quan sát trên chặng này. Khi chưa
                # học đủ hoặc gần dừng vẫn giữ trần cũ.
                corrected = math.atan(math.tan(abs(nominal)) / response.gain)
                room = clamp((remaining - reserve) / .06, 0., 1.)
                if direction < 0:
                    rolling = clamp((-state.speed - .025) / .015, 0., 1.)
                elif forward_arc and not self.presetting and state.steer * nominal > 0.:
                    # Dự phòng tải lùi không phải quãng hãm của cung tiến.
                    # Giữ trần và hệ số theo đà, giảm bù tới điểm cắt ga.
                    room = clamp((remaining - self.p.stop_distance) / .06, 0., 1.)
                # Cung tiến lớn hơn 13° cần chỗ bù đáp ứng lái trước khi
                # trả thẳng. Chỉ dùng phần tăng khi đã đo hụt góc trong cung.
                upper = math.radians(20. if direction > 0 and abs(nominal) <= math.radians(13.) + 1e-9 else 23.)
                if (direction > 0 and self.forward_gains and self.turn_sample is not None
                        and state.steer * nominal > 0 and abs(nominal) >= math.radians(8)):
                    # 12:36, trần 20° cho bán kính 1,175 m thay vì 0,92 m.
                    # Chỉ mở phần góc còn thiếu nếu xe vẫn có đà. Trả dần
                    # quyền giới hạn cũ khi chậm lại hoặc gần đổi chiều.
                    support = clamp((state.speed - .07)/.03, 0., 1.)
                    upper += support * max(0., min(self.cfg.max_steer, corrected) - upper)
                    if (self.segment == self.traj.n_cusps and self.traj.rolling_turns
                            and self.steering_gain is None and not self.presetting
                            and not self._holding_stop and abs(nominal) <= math.radians(13.) + 1e-9):
                        # Chặng tiến chỉnh cuối có thể chỉ dài hơn dự phòng
                        # khởi hành vài cm. Hãm ga vẫn giữ nguyên, chỉ trả
                        # phần bù góc theo quãng tới điểm dừng và đà thực.
                        room = clamp((remaining - self.p.stop_distance) / .06, 0., 1.)
                        upper = min(self.cfg.max_steer, corrected)
                correction = min(upper, corrected + .3 * (corrected - abs(nominal)))
                limit += max(0., correction - limit) * rolling * room
            if self._response is not None and direction > 0 and abs(nominal) <= math.radians(10.) + 1e-9:
                # Trả dần phần hiệu chỉnh trước điểm đổi chiều, giữ nguyên góc của đường.
                limit = math.radians(15. + 2.5 * approach)
            # Ở chặng lùi ngắn giữa hai lần tiến, xe có thể hụt góc
            # vì đã dừng sớm ở cả hai đầu. Chỉ bù góc khi đã lăn ổn định.
            if direction < 0 and 0 < self.segment < self.traj.n_cusps:
                first, last = self.traj.segments[self.segment]
                if self.traj.points[last].s - self.traj.points[first].s < reserve:
                    limit = max(limit, abs(nominal) + math.radians(2.5) * rolling)
            # Khi đổi từ tiến sang lùi, xe có thể hụt góc của cả hai
            # cung. Chỉ bù thêm một bước servo khi còn lăn và đủ đường.
            if (direction < 0 and self.segment > 0 and self.turn_sample is not None
                    and state.steer * nominal > 0 and abs(state.steer-nominal) <= math.radians(3.)
                    and abs(nominal) >= math.radians(15.) and remaining > reserve):
                limit = min(self.cfg.max_steer, limit + self.cfg.max_steer_rate * .02 * rolling)
            # Khi lùi ở cung cuối dài, góc danh nghĩa gần hết lái có thể
            # chặn hết phần sửa sai. Chỉ trả lại tối đa một bước servo
            # khi đang lăn đúng chiều và góc đặt đã theo kịp cung.
            if (direction < 0 and self.segment == self.traj.n_cusps and not self._forward_setup
                    and state.steer * nominal > 0 and abs(state.steer - nominal) <= math.radians(3.)
                    and abs(nominal) > limit):
                first, last = self.traj.segments[self.segment]
                if self.traj.points[last].s - self.traj.points[first].s > reserve:
                    extra = min(self.cfg.max_steer - abs(nominal), self.cfg.max_steer_rate * .02)
                    limit = max(limit, abs(nominal) + extra * rolling * approach)
            # Sau bù đáp ứng, góc danh nghĩa có thể đã chạm giới hạn hiệu
            # chỉnh. Chừa tối đa một nhịp servo khi bánh lăn và lái đã khớp.
            if (self.steering_gain is not None and self.turn_sample is not None
                    and self._response is None and abs(nominal) > limit
                    and state.steer*nominal > 0 and abs(nominal-state.steer) < math.radians(3)):
                limit = min(self.cfg.max_steer, abs(nominal) + self.cfg.max_steer_rate*.02*rolling*approach)
            requested = math.copysign(min(abs(requested), max(abs(nominal), limit)), nominal)

        # Lệnh servo phản hồi từ bo là góc đặt. Không giả định rằng bánh
        # thật đã quay tới góc đó. Chỉ tăng thêm một bước servo mỗi nhịp.
        if self.presetting or (requested * state.steer >= 0 and abs(requested) <= abs(state.steer)):
            return requested
        previous = self._last_steer
        dt = .02 if previous is None else clamp(state.t - previous[0], 0., .02)
        step = self.cfg.max_steer_rate * dt
        reference = state.steer
        if previous is not None and abs(previous[1]) < abs(reference) and previous[1] * requested >= 0.:
            reference = previous[1]
        return reference + clamp(requested - reference, -step, step)

    def _nearest(self, state: VehicleState) -> int:
        a, b = self.traj.segments[self.segment]
        lo = max(self.index, a)
        hi = min(lo + self.p.search_window, b)
        best_i, best_d = lo, math.inf
        pts = self.traj.points
        for i in range(lo, hi + 1):
            d = math.hypot(pts[i].pose.x - state.pose.x, pts[i].pose.y - state.pose.y)
            if d < best_d:
                best_i, best_d = i, d
        return best_i

    def _steering_reference(self, pose: Pose) -> tuple[float, Pose]:
        """Chiếu tâm trục sau lên hai đoạn kề điểm gần nhất, trong cùng chặng."""
        pts = self.traj.points
        a, b = self.traj.segments[self.segment]
        idx = self.index
        s, anchor = pts[idx].s, pts[idx].pose
        best = math.inf
        for i in range(max(a, idx - 1), min(b, idx + 1)):
            p, q = pts[i], pts[i + 1]
            dx, dy = q.pose.x - p.pose.x, q.pose.y - p.pose.y
            length_sq = dx * dx + dy * dy
            if length_sq <= 1e-12 or q.s <= p.s:
                continue
            u = clamp(((pose.x - p.pose.x) * dx + (pose.y - p.pose.y) * dy) / length_sq, 0., 1.)
            x, y = p.pose.x + u * dx, p.pose.y + u * dy
            distance_sq = (pose.x - x) ** 2 + (pose.y - y) ** 2
            if distance_sq < best:
                best = distance_sq
                s = p.s + u * (q.s - p.s)
                yaw = p.pose.yaw + u * wrap_angle(q.pose.yaw - p.pose.yaw)
                anchor = Pose(x, y, wrap_angle(yaw))
        return s, anchor

    def update(self, state: VehicleState) -> TrackerOutput:
        if self.failed:
            return TrackerOutput(0.0, 0.0, self.segment, self.index, 0.0, 0.0, 0.0, None, False, "CUSP_POSE_ERROR")
        if self.done:
            return TrackerOutput(0.0, 0.0, self.segment, self.index, 0.0, 0.0, 0.0, None, True, "DONE")
        pts = self.traj.points
        a, b = self.traj.segments[self.segment]
        self.index = self._nearest(state)
        idx = self.index
        ref = pts[idx]
        direction = ref.direction

        # Sai số trong hệ điểm quỹ đạo gần nhất
        e_x, e_y = ref.pose.to_body(state.pose.x, state.pose.y)
        e_theta = wrap_angle(ref.pose.yaw - state.pose.yaw)
        # Quãng còn lại tới cuối đoạn, trừ phần xe đã vượt qua điểm gần nhất theo chiều chạy
        d_end = max(0.0, pts[b].s - ref.s - e_x * direction)

        # Chọn bảng theo chiều chạy, chọn trái/phải theo dấu góc lái.
        # Cung đơn và cung cuối dùng cùng bộ quan sát như các cung giữa.
        gains = self.forward_gains if direction > 0 else self.reverse_gains
        if (self.turn_sample is None or self._holding_stop or gains is None or len(gains) != 2
                or not all(math.isfinite(g) and g > 0. for g in gains)):
            gains = None
        use_pair = gains is not None and self.steering_gain is None
        forward = gains if use_pair and direction > 0 else None
        reverse = gains if use_pair and direction < 0 else None

        # Chỉ nội suy cho luật lái. Giữ nguyên dữ liệu kiểm tư thế và hãm.
        s, lateral, heading = ref.s, e_y, e_theta
        preview = max(abs(state.speed), ref.v) * self.p.ff_preview_time
        if self.turn_sample is not None:
            s, anchor = self._steering_reference(state.pose)
            _, lateral = anchor.to_body(state.pose.x, state.pose.y)
            heading = wrap_angle(anchor.yaw - state.pose.yaw)
            # Tư thế đã được bù tuổi C1. Chỉ nhìn trước theo trễ đáp ứng lái.
            preview = max(0., direction * state.speed) * min(self.p.ff_preview_time, SteeringResponse.DELAY_S)
        if (forward is not None and self.traj.rolling_turns and 0 < self.segment < self.traj.n_cusps
                and not self.presetting and state.speed > 0. and self.turn_sample[2] is not None
                and self.turn_sample[2] > 0.
                and d_end > self.p.stop_distance and abs(ref.steer) < 1e-6
                and preview > 0. and self.cfg.max_steer_rate > 0.):
            # Bù nửa thời gian tăng góc ngoài trễ đáp ứng. Chỉ nhìn tới
            # đầu cung đầu tiên trong chặng, giữ nguyên giới hạn tốc độ lái.
            edge = idx
            horizon = state.speed * self.p.ff_preview_time
            while edge < b and pts[edge].s - s < horizon and abs(pts[edge].steer) < 1e-6:
                edge += 1
            turn = pts[edge].steer
            gap = pts[edge].s - s
            if (edge < b and preview < gap <= horizon
                    and SteeringResponse.MIN_NOMINAL <= abs(turn) <= math.radians(13.) + 1e-9):
                aim = math.atan(math.tan(turn) / forward[0 if turn > 0. else 1])
                aim = clamp(aim, -self.cfg.max_steer, self.cfg.max_steer)
                rise = abs(aim - state.steer) / self.cfg.max_steer_rate
                preview = min(gap, preview + .5 * state.speed * rise)
        if (self.turn_sample is not None and preview > 0. and direction < 0 and self.traj.rolling_turns
                and self.p.reverse_load_reserve_m > 0 and self.segment == self.traj.n_cusps
                and ref.steer * state.steer > 0 and state.speed < -.01
                and abs(state.pose.heading_error_to(pts[b].pose)) <= self.p.preset_tolerance):
            # Khi trả thẳng tới đích, không cộng trùng hai khoảng đáp ứng.
            turn_time = abs(state.steer) / self.cfg.max_steer_rate
            horizon = max(preview, abs(state.speed) * turn_time)
            edge = idx
            while edge < b and pts[edge].s - s < horizon and pts[edge].steer * ref.steer > 0.:
                edge += 1
            if edge < b and all(abs(pts[k].steer) < .0005 for k in range(edge, b+1)):
                preview = horizon
        f = idx
        while f < b and pts[f].s - s < preview:
            f += 1
        if self.turn_sample is not None and f > idx and s + preview < .5 * (pts[f-1].s + pts[f].s):
            f -= 1
        steer_ff = pts[f].steer
        if (direction < 0 and self.p.reverse_load_reserve_m > 0 and self.turn_sample is not None
                and not self.presetting and not self._holding_stop and abs(ref.steer) > 1e-6
                and abs(steer_ff) < 1e-6 and d_end > self.p.reverse_load_reserve_m
                and preview > 0. and state.speed < -.01):
            # Trả lái dần trong quãng nhìn trước khi ra khỏi cung lùi.
            # Một bước nhảy từ 18° về 5° làm mất bù tải ngay lúc xe
            # còn lăn chậm. Không kéo góc cũ qua đoạn thẳng hay đổi số.
            edge = idx
            while edge < f and pts[edge+1].steer * ref.steer > 0.:
                edge += 1
            if edge < f and abs(pts[edge+1].steer) < 1e-6:
                left = pts[edge].s - s
                steer_ff = ref.steer * clamp(left / preview, 0., 1.)

        # Bỏ phần dao động nhỏ trong hiệu chỉnh lái. Giữ sai số gốc để ghi log
        # và để các phép kiểm lệch đường, đổi chiều và tới đích dùng như trước.
        adjustment = (self.traj.n_cusps > 0 and abs(steer_ff) > 1e-6
                      and (self.traj.reverse_corner_reserve_m > 0
                           or (direction < 0 and self.p.reverse_load_reserve_m > 0)))
        # Sai số ngang không được khuếch đại thêm khi xe hụt tốc trong
        # cung lùi. Vận tốc đo vẫn dùng nguyên vẹn cho ga và điều kiện dừng.
        active_turn = (self.turn_sample is not None and self.p.reverse_load_reserve_m > 0.
                       and direction < 0 and abs(steer_ff) > 1e-6)
        feedback_speed = max(abs(state.speed), ref.v) if adjustment or active_turn else abs(state.speed)
        lateral_control = math.copysign(max(0.0, abs(lateral) - self.p.lateral_deadband_m), lateral)
        heading_control = math.copysign(max(0.0, abs(heading) - self.p.heading_deadband_rad), heading)
        if (direction < 0 and self.traj.rolling_turns and self.turn_sample is not None
                and self.p.reverse_load_reserve_m > 0 and self.segment == self.traj.n_cusps
                and not self.presetting and not self._holding_stop):
            # Trên đoạn cuối, việc cố triệt vài cm lệch ngang có thể
            # làm xe xoay quá đích. Giảm dần phần hiệu chỉnh này khi
            # nó chống lại việc trả hướng. Không sửa sai số dùng để dừng.
            span = 2. * self.cfg.wheelbase
            near = clamp((span - d_end) / (span - .5*self.cfg.wheelbase), 0., 1.)
            conflict = clamp(-heading_control*math.copysign(1., lateral_control)/math.radians(2.), 0., 1.)
            room = clamp((self.cfg.width/4 - abs(e_y))/(self.cfg.width/12), 0., 1.)
            lateral_control *= 1. - near * conflict * room
            feedback_speed = max(feedback_speed, ref.v)
            # Lùi nốt trên tiếp tuyến cuối. Nếu giữ thẳng đã đủ gần
            # trục đích, ưu tiên sửa hướng thay vì bẻ lại để triệt
            # vài mm lệch ngang. Không áp dụng cho đoạn thẳng giữa hai cung.
            if (abs(steer_ff) < 1e-6 and d_end < span
                    and abs(e_theta) < self.p.preset_tolerance
                    and all(abs(pts[k].steer) < 1e-6 for k in range(f, b+1))):
                projected = abs(e_y + d_end*math.sin(e_theta))
                free = clamp((self.cfg.width/4-projected)/(self.cfg.width/16), 0., 1.)
                lateral_control *= 1. - free * clamp((span-d_end)/self.cfg.wheelbase, 0., 1.)
        # Các cung đã có bộ ước lượng riêng vẫn dùng đúng một nguồn bù.
        # Lúc thiếu mẫu C1 hoặc không hiệu chuẩn được góc, giữ luật cũ.
        gain = self.steering_gain if self.turn_sample is not None and self._response is None else None
        corrected = steer_ff
        if gain is not None and abs(steer_ff) >= math.radians(6):
            limit = min(self.cfg.max_steer, max(abs(steer_ff), math.radians(23 if adjustment else 24.5)))
            corrected = clamp(math.atan(math.tan(steer_ff) / gain), -limit, limit)
        feedforward = corrected
        forward_arc = (forward is not None and SteeringResponse.MIN_NOMINAL <= abs(steer_ff)
                       <= math.radians(16.) + 1e-9)
        if (self.turn_sample is None or direction <= 0 or self.steering_gain is not None
                or (not self.traj.reverse_corner_reserve_m and not forward_arc)):
            self._forward_response = None
        if (direction < 0 and (reverse is not None or self.traj.rolling_turns or self.p.reverse_load_reserve_m > 0)
                and self.turn_sample is not None
                and self.steering_gain is None and self._response is None):
            self._response = SteeringResponse(self.cfg.wheelbase, max_nominal=math.radians(16.))
        response = None
        if (direction > 0 and self.turn_sample is not None and self.steering_gain is None
                and not self._forward_setup and (self.traj.reverse_corner_reserve_m > 0 or forward_arc)
                and not self.presetting and not self._holding_stop):
            if self._forward_response is None:
                self._forward_response = SteeringResponse(self.cfg.wheelbase, max_nominal=math.radians(16.))
            response = self._forward_response
        elif self.segment < 2 or (direction < 0 and (reverse is not None or self.traj.rolling_turns)):
            response = self._response
        # Dùng cùng góc khởi hành khi đặt lái và khi vừa phát ga.
        slow_forward_limit = None
        if (direction > 0 and gains is not None
                and (forward_arc or (self.p.reverse_load_reserve_m > 0 and not self.presetting))
                and ref.steer * steer_ff > 0.
                and SteeringResponse.MIN_NOMINAL <= abs(steer_ff) <= math.radians(13.) + 1e-9
                and state.speed < .085 and d_end > self.p.stop_distance):
            aim = math.atan(math.tan(abs(steer_ff)) / gains[0 if steer_ff > 0 else 1])
            slow_limit = max(abs(steer_ff), min(aim, math.radians(18.5)))
            blend = clamp((state.speed - .035) / .050, 0., 1.)
            slow_forward_limit = slow_limit + blend * (self.cfg.max_steer - slow_limit)
            if forward_arc and 0. <= state.speed < .055:
                feedforward = math.copysign(min(aim, slow_limit), steer_ff)
        if response is not None and not self.presetting and not self._holding_stop:
            self._turn_feedback.reset()
            feedforward = response.correct(state, steer_ff, direction, reverse_gains=reverse,
                                           forward_gains=forward, start=feedforward)
        elif self.turn_sample is not None and not self.presetting and not self._holding_stop:
            # Các cung còn lại dùng cặp đo gốc, không cộng hai nguồn bù.
            feedforward = self._turn_feedback.correct(self.turn_sample, corrected, direction, gain or 1.)
        else:
            self._turn_feedback.reset()
        if forward_arc and not adjustment:
            limit = min(self.cfg.max_steer, math.radians(24.5))
            feedforward = clamp(feedforward, -limit, limit)
        steer = drive_math.steer(feedforward, direction, self.p.k_heading, heading_control,
                                 self.p.k_lateral, lateral_control, feedback_speed,
                                 self.p.v_eps, self.cfg.max_steer)
        if (direction < 0 and self.traj.rolling_turns and self.turn_sample is not None
                and self.steering_gain is None and 0 < abs(steer_ff) <= math.radians(13.) + 1e-9):
            # Lượt 07:06:15: bù đáp ứng và sửa sai cộng lại thành 22°
            # trên cung 12,3°, làm xe khựng. Giữ mức lái theo đà thực
            # cho cả chặng lùi đơn và chặng lùi sau khi đổi chiều.
            limit = min(self.cfg.max_steer, wide_reverse_limit(-state.speed))
            steer = clamp(steer, -limit, limit)
        if adjustment:
            if (self._response is not None and not self._forward_setup and self.segment == 0
                    and abs(steer_ff) <= math.radians(11) + 1e-9):
                limit = wide_reverse_limit(-state.speed)
                steer = clamp(steer, -limit, limit)
            steer = self._adjustment_steer(state, corrected, steer, d_end, direction, forward_arc)
        elif direction < 0 and self.traj.reverse_corner_reserve_m > 0 and not self.traj.n_cusps:
            steer = self._corner_steer(state, steer, d_end)

        if (self.traj.reverse_corner_reserve_m > 0 and self.traj.n_cusps and direction < 0
                and (self.segment == 1 or (self.steering_gain is not None and self._response is None))
                and abs(steer_ff) <= math.radians(8.) + 1e-9
                and (not self.traj.rolling_turns or abs(ref.steer) < .0005)):
            # Đã tới đoạn lùi thẳng. Không siết lái mạnh trở lại khi mất đà:
            # dành lực để bánh lăn và chỉnh sai số trên phần đường còn lại.
            limit = math.radians(10.)
            steer = clamp(steer, -limit, limit)

        if (direction < 0 and self.p.reverse_load_reserve_m > 0. and self.turn_sample is not None
                and not self.presetting and not self._holding_stop
                and 0. < abs(steer_ff) <= math.radians(13.) and steer_ff*steer > 0.
                and abs(e_theta) < math.radians(3.) and abs(e_y) < .015):
            # Trong vùng không còn bù ga, hạn chế góc bẻ thêm khi xe
            # đã gần đúng hướng. Không giảm góc danh nghĩa của quỹ đạo.
            room = clamp((d_end-self.p.reverse_load_reserve_m)/.06, 0., 1.)
            allowance = math.radians(2.)
            if self.segment < self.traj.n_cusps and self._response is not None:
                # Trước khi đổi chiều, trả về góc đã bù đáp ứng bánh.
                # Trả tuột từ 19° về 15° làm mất tải và xe vọt tới
                # điểm đổi chiều trước khi kịp nhận vòng C1 kế tiếp.
                gain = self._response.gain
                calibrated = math.atan(math.tan(abs(steer_ff))/gain)
                blend = clamp((-state.speed-.025)/.03, 0., 1.)
                extra = min(calibrated, wide_reverse_limit(-state.speed))-abs(steer_ff)
                allowance += blend * max(0., extra-allowance)
            limit = abs(steer_ff) + allowance + room*self.cfg.max_steer
            steer = clamp(steer, -limit, limit)

        rolling = (self.traj.rolling_turns and (self.traj.n_cusps or direction < 0) and self.turn_sample is not None
                   and self.steering_gain is None)
        if (rolling and abs(ref.steer) < 1e-6 and abs(steer_ff) < 1e-6
                and (ref.s - pts[a].s < .04 or d_end < .09)):
            # Trên tiếp tuyến, tránh bẻ mạnh do sai số ngang khi vận tốc
            # gần 0. Giữ nguyên kiểm sai số tư thế trước khi cho đổi chiều.
            steer = clamp(steer, -math.radians(4.), math.radians(4.))

        # 13:01, góc tiến tiếp tục tăng tới hết lái khi xe đang mất đà.
        # Chỉ nhả phần bù trên cùng cung, không kéo dài góc cũ sang
        # tiếp tuyến. Khi lên tốc độ lại, mở dần quyền sửa hướng.
        if slow_forward_limit is not None and steer * steer_ff > 0.:
            steer = clamp(steer, -slow_forward_limit, slow_forward_limit)

        # Cùng một trọng số khi đặt lái và khởi hành, cả sau đổi chiều.
        # Nếu đóng/mở bù ở đúng 2° hoặc 1 cm, nhiễu C1 có thể làm góc
        # đặt nhảy quá dung sai servo và chấm dứt hỗ trợ khởi hành.
        close = (clamp(min((.02-abs(e_y))/.01,
                           (math.radians(4.)-abs(e_theta))/math.radians(2.)), 0., 1.)
                 if active_turn else 0.)

        # Áp dụng sau toàn bộ bù lái. Trước đây chỉ giới hạn khi bẻ
        # thêm, nên khi trả thẳng lệnh có thể nhảy hơn 15° trong 20 ms.
        # Không tích lũy bước lớn sau nhịp chậm. Đổi chặng xóa mốc cũ.
        tracking_steer = ((self.p.reverse_load_reserve_m > 0 or use_pair) and self._last_steer is not None
                          and not self.presetting and not self._holding_stop and d_end > self.p.stop_distance)
        if tracking_steer:
            last_time, previous = self._last_steer
            steady_arc = (active_turn and rolling and abs(ref.steer - steer_ff) < .0005
                          and abs(steer_ff) <= math.radians(13.) + 1e-9)
            if not steady_arc and state.speed != 0.:
                # Khi xe đã lăn ngoài cung đều, trả quyền sửa sai cho
                # bộ bám. Lúc đó tốc độ servo giới hạn bước chỉnh bên dưới.
                close = float(active_turn and abs(e_y) < .01 and abs(e_theta) < math.radians(2.))
            if steady_arc:
                # Khi đang hụt đà chỉ nhả phần siết thêm ngoài góc
                # của đường. Không làm chậm trả lái ở biên cung.
                if previous*steer_ff > 0. and abs(steer) > abs(steer_ff) and steer*steer_ff > 0.:
                    unload = clamp((.085 + state.speed)/.040, 0., 1.)
                    # Xe đã chậm hẳn khi áp tới 18,5° ở cung rộng dù
                    # chỉ lệch hướng 1°. Không siết thêm khi đã bám sát.
                    ceiling = wide_reverse_limit(-state.speed)
                    if ref.v >= .10:
                        fine = clamp((math.radians(4.)-abs(e_theta))/math.radians(2.), 0., 1.)
                        ceiling = min(ceiling, math.radians(18.5-2.*fine))
                    limit = max(abs(steer_ff), ceiling - unload*math.radians(2.))
                    if reverse is not None and ref.v >= .10:
                        # Khi lùi phải, cung 12,86° chỉ cần khoảng 13,5°
                        # ở bánh. Tránh áp mức bù của chiều trái (16–18°)
                        # lên chiều phải khi sai số hướng còn nhỏ.
                        gain = reverse[0 if steer_ff > 0 else 1]
                        match = math.atan(math.tan(abs(steer_ff))/gain)
                        trim = clamp(abs(e_theta), math.radians(1.), math.radians(3.))
                        limit = min(limit, match + trim)
                    steer = math.copysign(min(abs(steer), limit), steer)
        if ((tracking_steer or self.presetting) and close and steer*steer_ff > 0
                and abs(steer) > abs(steer_ff)):
            # Chỉ giảm phần siết thêm. Giữ góc của đường, quyền trả lái,
            # sai số đo và mọi kiểm tra trước khi phát ga.
            weight = 1. - close * (1. - clamp((-state.speed - .035)/.055, 0., 1.))
            extra = abs(steer)-abs(steer_ff)
            steer = math.copysign(abs(steer_ff)+weight*extra, steer)
        if tracking_steer:
            centering = (self.segment > 0 and state.speed == 0. and abs(steer_ff) <= 1e-6
                         and max(abs(previous), abs(steer)) <= self.p.preset_tolerance)
            if centering or use_pair or (self.turn_sample is not None and state.speed*direction > 0.):
                rate = self.cfg.max_steer_rate
                easing = steady_arc and steer*steer_ff > 0. and abs(steer) >= abs(steer_ff)-.0005
                # Không hãm pha đặt góc ban đầu đã đo. Chỉ hạn chế
                # tốc độ sửa thêm sau khi sắp đạt góc đó.
                trim_start = abs(steer_ff)
                if steady_arc and reverse is not None:
                    gain = reverse[0 if steer_ff > 0 else 1]
                    trim_start = max(trim_start, math.atan(math.tan(trim_start)/gain) - math.radians(1.))
                if (active_turn and close and previous*steer_ff > 0. and abs(previous) >= trim_start-.0005
                        and (abs(steer) > abs(previous) or easing)):
                    # Chỉ làm mượt phần chỉnh thêm trong cùng cung. Khi
                    # trả thẳng, đổi dấu hay vào cung vẫn dùng tốc độ servo.
                    trim_rate = min(rate, self.p.preset_tolerance / max(.02, self.p.ff_preview_time))
                    rate -= close * (rate - trim_rate)
                dt = state.t - last_time
                steer = drive_math.slew(previous, steer, rate, clamp(dt, 0., .02) if use_pair else dt)
        if (self.p.hold_final_stop and self._last_steer is not None and not self.presetting
                and (self._holding_stop or d_end <= self.p.stop_distance)):
            # C1 vẫn cập nhật khi xe đang trôi tới chỗ dừng. Lúc 12:01
            # vận tốc về 0 làm góc sửa ngang tăng thêm 6° dù đã nhả ga.
            # Giữ đúng góc của lệnh cuối tới khi xác nhận đứng yên.
            # Điểm đổi chiều sẽ xóa mốc này trước khi đặt lái chặng mới.
            steer = self._last_steer[1]
        self._last_steer = state.t, steer

        j = idx
        while j < b and pts[j].s - ref.s < self.p.lookahead:
            j += 1
        lookahead = pts[j].pose

        # Đầu đoạn: đứng yên chỉnh lái tới góc danh nghĩa rồi mới chạy
        if self.presetting:
            if abs(state.steer - steer) > self.p.preset_tolerance:
                return TrackerOutput(0.0, steer, self.segment, idx, d_end, e_y, e_theta, lookahead, False, "PRESET_STEER")
            self.presetting = False

        # Reserve v*tau before braking: v*tau + v²/(2*a) <= distance.
        # A delayed link must slow down before reaching the normal stop band.
        a_tau = self.cfg.max_decel * self.p.braking_latency_s
        brake_speed = math.sqrt(a_tau*a_tau + max(0.0, 2.0*self.cfg.max_decel*(d_end-self.p.stop_distance))) - a_tau
        live_approach = self.p.hold_final_stop and self.p.reverse_load_reserve_m > 0.
        if live_approach:
            # Đặt 100 mm/s, C1 đo tới 170 mm/s và đã hãm khi còn 115 mm.
            # Chọn 0,015 m/s² để hạ tốc đặt từ 100 về 30 mm/s trên khoảng 30 cm.
            left = max(0., d_end - self.p.stop_distance)
            approach = math.sqrt(self.p.creep_speed**2 + 2. * .015 * left)
            brake_speed = min(brake_speed, approach)
        elif rolling and direction > 0 and self.segment < self.traj.n_cusps and d_end < .115:
            # Hạ tốc độ tiếp cận trước khi vào vùng hãm, giảm độ dời
            # trong lúc chờ vòng C1 tiếp theo ở điểm đổi chiều.
            brake_speed = min(brake_speed, .073)
        phase = "TRACK"
        stop_at = self.p.stop_distance
        brake = self.traj.terminal_brake
        if (brake is not None and self.p.hold_final_stop and self.turn_sample is not None
                and self.segment == self.traj.n_cusps and direction*state.speed > 0.
                and d_end <= brake.max_lead_m and abs(state.steer) <= self.p.preset_tolerance
                and abs(e_theta) <= self.p.preset_tolerance
                and all(abs(pts[k].steer) < .0005 for k in range(idx, b+1))):
            # Tới vùng hãm, vận tốc đo có thể lớn hơn tốc độ đặt. Cắt
            # ga theo quãng trôi của xe, không lấy gia tốc lý tưởng của
            # mô hình. Vẫn phải dừng hẳn rồi kiểm tư thế với đích gốc.
            coast = abs(state.speed)*self.p.braking_latency_s + state.speed**2/(2*brake.coast_decel)
            stop_at = max(stop_at, min(coast, brake.max_lead_m))
        # Khi C1 đã xác nhận xe đứng yên, xét ngay khả năng lấy lại
        # hướng ở chặng kế. Không cố kéo thêm vài mm rồi báo kẹt.
        handoff = False
        if (live_approach and self.segment < self.traj.n_cusps and d_end <= .10
                and state.speed == 0. and self.turn_sample is not None and self.turn_sample[2] == 0.
                and state.pose.distance_to(self.turn_sample[1]) <= .005
                and abs(state.pose.heading_error_to(self.turn_sample[1])) <= math.radians(1)):
            gains = self.forward_gains if direction < 0 else self.reverse_gains
            if d_end <= .05:
                handoff = can_join_next_leg(self.turn_sample[1], self.traj, self.segment,
                                            self.cfg, gains, self.p.reverse_load_reserve_m)
            if not handoff and self.coast_confirmed:
                # Dừng sau hãm giữa dải cắt ga và dung sai đổi chiều.
                # Cả tư thế gốc lẫn dự báo đều phải khớp nút đã duyệt.
                end = pts[b].pose
                handoff = all(pose.distance_to(end) <= self.p.cusp_xy_tolerance
                              and abs(pose.heading_error_to(end)) <= self.p.cusp_yaw_tolerance
                              for pose in (state.pose, self.turn_sample[1]))
            if not handoff and self.coast_confirmed:
                handoff = on_return_straight(self.turn_sample[1], self.traj, self.segment,
                                             self.p.reverse_load_reserve_m)
        # Với trễ C1, tốc độ hãm tiến dần về 0. Sai số dấu phẩy động
        # vài phần triệu mm ở biên không được giữ TRACK mãi qua điểm dừng.
        if d_end > stop_at + 1e-9 and not self._holding_stop and not handoff:
            v_cmd = min(ref.v, brake_speed)
            if live_approach:
                v_cmd = min(brake_speed, max(v_cmd, self.p.creep_speed))
            else:
                v_cmd = max(v_cmd, self.p.creep_speed)
        else:
            v_cmd = 0.0
            phase = "STOP_AT_CUSP"
            # Khi xe giảm tốc, tư thế dự báo có thể lùi vài mm. Giữ cùng
            # trạng thái ga 0 với bộ ga đến khi kiểm tư thế tại điểm dừng.
            if self.p.hold_final_stop:
                self._holding_stop = True
            # Stop-speed tolerance alone allowed changing gear with residual motion.
            # The phase-0 actuator reaches exact zero; wait for it before switching.
            if abs(state.speed) < self.p.stop_speed and state.speed == 0.0:
                if self.segment + 1 < len(self.traj.segments):
                    end_pose = pts[b].pose
                    if not handoff and (state.pose.distance_to(end_pose) > self.p.cusp_xy_tolerance
                                        or abs(state.pose.heading_error_to(end_pose)) > self.p.cusp_yaw_tolerance):
                        self.failed = True
                        return TrackerOutput(0.0, 0.0, self.segment, idx, d_end, e_y, e_theta,
                                             lookahead, False, "CUSP_POSE_ERROR")
                    self.segment += 1
                    if self._response is not None:
                        self._response.reset()
                    self._forward_response = None
                    self._turn_feedback.reset()
                    self._corner_time = self._turned_at = None
                    self._holding_stop = False
                    self._last_steer = None
                    self.index = self.traj.segments[self.segment][0]
                    self.presetting = self.p.preset_steer
                else:
                    self.done = True
                    phase = "DONE"
        return TrackerOutput(direction * min(v_cmd, self.cfg.max_speed), steer, self.segment, idx, d_end, e_y, e_theta,
                             lookahead, self.done, phase)
