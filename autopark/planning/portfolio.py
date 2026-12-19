"""Bộ lập đường kiểu danh mục: leo thang cấu hình và tự kiểm chứng bằng mô phỏng.

Vì sao lại là kiến trúc này, theo đúng những gì đã đo được:

1. **Góc lái là một mâu thuẫn, không phải một hằng số.** Cắt góc lái cho bộ bám
   đường có dư địa sửa sai thì ô đỗ chật mất nghiệm (duyệt rộng không chạm tới đích
   ở ca `parallel_135` khi chỉ dùng 90% góc lái, nhưng chạm tới khi dùng đủ). Dùng
   hết góc lái thì có nghiệm, nhưng sai số hướng cuối vọt từ 3° lên 5–13° vì bộ bám
   chỉ còn sửa được một phía. Không có giá trị nào đúng cho mọi ca, nên phải thử dần.

2. **Lề an toàn cũng vậy.** Lề 1 cm với khoảng hở 2 cm khiến xe đã nằm trong ô
   không nhúc nhích được: tìm ngược từ đích chết ngay ở nút đầu tiên.

3. **Một đường tồn tại chưa chắc chạy được.** Nên mỗi ứng viên đều được cho xe mô
   phỏng chạy thử kín vòng; chỉ đường nào xe bám tới đích trong dung sai mới được nhận.
   Nếu không nấc nào đạt dung sai nghiệm thu, trả về TRACKING_FAILED; đường ứng
   viên chỉ phục vụ chẩn đoán, không được coi là sẵn sàng chạy.

Mỗi nấc là một bộ lập đường và tham số; có thể chèn thêm bộ lập đường khác
vào thang bằng cách sửa `default_ladder()`.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from functools import wraps
from typing import Callable

from autopark.domain.computation import ComputationTimedOut, checkpoint, current_control
from autopark.domain.plan_trace import PlanTraceEvent
from autopark.planning.computation import controlled_plan
from autopark.planning.cand_maneuver_arcs import TANGENT_LIMIT
from autopark.control.tracker import TrackerParams
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, ParkingSlot, Pose, Scenario, VehicleConfig, wrap_angle
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.geometry.footprint import body_fits_slot
from autopark.planning import cand_corridor as corridor
from autopark.planning import cand_direct as direct
from autopark.planning import cand_lattice_macro as lattice
from autopark.planning import cand_reference as ref
from autopark.planning import cand_rrt_rs as rrt
from autopark.planning.route_intent import route_matches
from autopark.planning.types import PlanResult
from autopark.simulation.rollout import rollout


def parking_score(trajectory, cfg, min_leg):
    """Xếp hạng đường đã nghiệm thu, chọn tuple nhỏ nhất."""
    if trajectory is None or not trajectory.valid or not trajectory.points or not trajectory.segments:
        raise ValueError("Thiếu mẫu quỹ đạo hợp lệ")
    if not math.isfinite(min_leg) or min_leg < 0:
        raise ValueError("Khoảng dự phòng không hợp lệ")
    pts = trajectory.points
    # Giới hạn phần dư được thưởng để tránh chọn đường vòng quá dài.
    spare = runout = min_leg
    short = next_index = 0
    peak = effort = end_s = 0.0
    for a, b in trajectory.segments:
        if a != next_index or not 0 <= a < b < len(pts) or abs(pts[a].s - end_s) > 1e-6:
            raise ValueError("Chặng thiếu mẫu hoặc đứt quãng")
        length = pts[b].s - pts[a].s
        if not math.isfinite(length) or length <= 0:
            raise ValueError("Chiều dài chặng không hợp lệ")
        spare = min(spare, length - min_leg)
        # Chặng ngắn nếu phần dư chưa bằng một chiều dài cơ sở.
        short += length < min_leg + cfg.wheelbase
        last_turn = pts[a].s
        for i in range(a + 1, b + 1):
            ds = pts[i].s - pts[i - 1].s
            angle = abs(pts[i].steer)
            if not math.isfinite(ds) or ds < 0 or not math.isfinite(angle):
                raise ValueError("Mẫu quãng đường hoặc góc lái không hợp lệ")
            # Tính mọi cung theo quãng đường, không triệt tiêu hai phía rẽ.
            if ds > 0 and angle >= 0.0005:
                last_turn = pts[i].s
                peak = max(peak, angle)
                effort += ds * angle * angle
        # Chỉ tính tiếp tuyến sau cung cuối của từng chặng (m).
        runout = min(runout, pts[b].s - last_turn)
        next_index, end_s = b + 1, pts[b].s
    if next_index != len(pts):
        raise ValueError("Còn mẫu ngoài các chặng")
    # Ưu tiên ít lần đổi chiều, sau đó phạt chặng thiếu dư địa
    # và góc lớn. Không thiên về đường vòng chỉ để kéo dài phần trả lái.
    risk = max(0., .5*cfg.wheelbase-spare) / cfg.wheelbase
    # Phân biệt đường đã chừa chỗ lăn thẳng với đường phải
    # bẻ lái khi bánh còn tì xuống sàn. Vẫn ưu tiên ít lần đổi chiều.
    lead = next((p.s for p in pts if abs(p.steer) > .0005),end_s)
    takeoff = max(0., 1. - (lead-pts[0].s)/.06)
    return (trajectory.n_cusps, takeoff, risk, short, round(peak, 3),
            effort, -runout, end_s)


@dataclass
class Rung:
    """Một nấc trong thang: bộ lập đường, tham số, ngân sách thời gian."""

    name: str
    planner: Callable[..., PlanResult]
    params: object
    budget: float
    note: str = ""


@dataclass
class PortfolioParams:
    time_limit: float = 8.0
    verify: bool = True                     # cho xe mô phỏng chạy thử trước khi nhận đường
    # Hai ngưỡng khác nhau, đừng lẫn:
    #  - `verify_*` là mức "đủ tốt để DỪNG leo thang": chặt hơn, để còn cố tìm đường đẹp hơn;
    #  - `accept_*` là mức "đủ tốt để NHẬN": bằng dung sai nghiệm thu.
    # Trước đây chỉ có một ngưỡng nên đường sai 4,0° bị dán cảnh báo dù vẫn đạt dung sai 5°.
    verify_xy: float = 0.04
    verify_yaw: float = math.radians(4.0)
    accept_xy: float = 0.05
    accept_yaw: float = math.radians(5.0)
    verify_max_time: float = 240.0
    tracker_params: TrackerParams | None = None
    ladder: list[Rung] | None = None
    max_path_length: float | None = None
    max_cusps: int | None = None
    verify_scenario: Scenario | None = None
    route_intent: str | None = None
    goal_slot: ParkingSlot | None = None
    prefer_aligned: bool = False
    prefer_reverse_corner: bool = False
    steering_gain: float | None = None
    min_planning_radius_m: float | None = None
    c1_latency_s: float | None = None


def default_ladder() -> list[Rung]:
    """Thang từ nhanh nhất tới đầy đủ nhất, chọn theo số đo trên 16 ca khó.

    Đích xa có một nấc nối trực tiếp trước: đường Reeds–Shepp một chiều ngắn,
    kiểm tra vùng quét và giữ dư góc lái. Đích gần hay đường bị chắn bỏ qua nấc này.

    Hai nấc lưới dùng LƯỚI CÓ THAO TÁC GỘP. Mỗi hành động mở rộng là trọn một nhịp đẩy
    tới-lui, nên lưới được phép thô (4,5 cm) mà vẫn biểu diễn được thao tác tinh.
    Đo được: lưới thô cộng nhịp gộp nhanh hơn hẳn lưới mịn cộng nhịp gộp, vì số
    trạng thái nhỏ hơn nhiều. Bản này giải ca cột chắn cửa ô trong 0,04 giây so với
    4,59 giây của bản gốc.

    Nấc tiếp theo dùng RRT-Connect với hàm lái Reeds–Shepp. Nó không có lưới nên không có
    giới hạn biểu diễn, và là bộ duy nhất giải được ca đỗ song song chật
    `parallel_135` (1,14 giây) — ca đã được duyệt rộng chứng minh là có nghiệm.
    Đổi lại nó ngẫu nhiên và cho đường xấu hơn, nên chỉ dùng khi hai nấc trên bó tay.

    Nấc cuối là Hybrid A* mịn có nhịp gộp, giữ làm lưới an toàn cho các hình thế mà
    RRT-Connect gặp khó.
    """
    return [
        Rung("nối trực tiếp", direct.plan, direct.DirectParams(), budget=.35,
             note="đích xa, đường một chiều ngắn được kiểm vùng quét"),
        Rung("gộp-nhanh", lattice.plan, lattice.LatticeParams(), budget=1.0,
             note="lưới thô + nhịp gộp: xong ngay với phần lớn ca"),
        Rung("gộp-kỹ", lattice.plan, lattice.LatticeParams(), budget=1.5,
             note="cùng bộ lập đường, thêm thời gian để nó tự leo qua các chặng bên trong"),
        Rung("ngẫu nhiên", rrt.plan, rrt.RRTParams(), budget=4.0,
             note="RRT-Connect + Reeds–Shepp: không có lưới nên không kẹt biểu diễn"),
        Rung("lưới mịn", ref.plan,
             ref.RefParams(steer_ratio=0.90, safety_margin=0.012, xy_resolution=0.025,
                           yaw_resolution=math.radians(5.0), step_length=0.04, n_steer=9,
                           heuristic_weight=2.6, use_macros=True),
             budget=1.5, note="lưới mịn: bắt các hình thế mà RRT khó trúng"),
    ]


@dataclass
class Attempt:
    rung: str
    status: str
    seconds: float
    tracked: bool = False
    position_error: float = float("nan")
    heading_error: float = float("nan")
    note: str = ""


def _as_scenario(start: Pose, goal: Pose, obstacles: list[Obstacle], bounds: Bounds) -> Scenario:
    return Scenario(name="portfolio", bounds=bounds, start=start, goal=ParkingGoal(goal),
                    obstacles=list(obstacles))


def _near_straight_corridor(start, goal, cfg, obstacles, bounds) -> bool:
    """Ordering hint only: a short aligned corridor pinches the coarse margin.

    The sampled line is never returned as a path. The unchanged fine planner,
    swept-body checks and closed-loop rollout still decide acceptance.
    """
    distance = start.distance_to(goal)
    if not obstacles or not .05 <= distance < direct.DirectParams().min_distance:
        return False
    if abs(wrap_angle(goal.yaw - start.yaw)) > 1e-4:
        return False
    dx, dy = goal.x - start.x, goal.y - start.y
    if abs(-math.sin(start.yaw) * dx + math.cos(start.yaw) * dy) > 1e-4:
        return False
    body = FastCollisionChecker(cfg, obstacles, bounds)
    coarse = FastCollisionChecker(cfg, obstacles, bounds, lattice.LatticeParams().safety_margin)
    narrow = False
    steps = math.ceil(distance / .02)
    for i in range(steps + 1):
        checkpoint()
        x, y = start.x + dx * i / steps, start.y + dy * i / steps
        if not body.pose_ok(x, y, start.yaw):
            return False
        narrow |= not coarse.pose_ok(x, y, start.yaw)
    return narrow


def _algorithm(rung: Rung) -> str:
    if rung.planner is direct.native_parking:
        return "Hybrid A* C++"
    if rung.planner is corridor.plan:
        return "Đường cong dịch ngang"
    if rung.planner is direct.plan:
        return "Reeds–Shepp nối trực tiếp"
    if rung.planner is lattice.plan:
        return "Lưới trạng thái + nhịp gộp"
    if rung.planner is rrt.plan:
        return "RRT-Connect + Reeds–Shepp"
    if rung.planner is ref.plan:
        return "Hybrid A* mịn" + (" + nhịp gộp" if rung.params.use_macros else "")
    return getattr(rung.planner, "__qualname__", type(rung.planner).__name__)


def _trace_outcome(func):
    """Observe even interruption before controlled_plan enters the portfolio.

    The existing decorator still owns deadlines and cancellation. This wrapper
    only records its actual return value; unexpected exceptions still propagate.
    """
    @wraps(func)
    def traced(*args, **kwargs):
        control = kwargs.get("control") or current_control()
        trace = control.trace if control is not None else None
        if trace is None:
            return func(*args, **kwargs)
        started = time.perf_counter()

        def finish(status, result=None):
            events = trace.snapshot()
            latest = {event.rung: event for event in events if event.rung}
            elapsed = time.perf_counter() - started
            selected = next((event for event in reversed(events)
                             if event.phase == "accepted"), None) if status == "OK" else None
            reasons = {
                "OK": "Đã chọn đường." if selected else "Kết thúc; chưa có đường được chọn.",
                "CANCELLED": "Đã hủy tính đường.",
                "TIMEOUT": "Hết ngân sách tìm đường hoặc kiểm chứng.",
                "START_INVALID": "Xuất phát không hợp lệ; dừng thang.",
                "GOAL_INVALID": "Đích không hợp lệ; dừng thang.",
                "MANEUVER_LIMIT": "Không có đường đạt giới hạn thao tác.",
                "TRACKING_FAILED": "Chưa có đường bám đạt dung sai nghiệm thu.",
                "NO_PATH": "Các nấc đã thử chưa tìm được đường.",
                "ERROR": "Lỗi thuật toán; dừng thang.",
            }
            reason = reasons.get(status, f"Kết quả {status}.")
            for event in latest.values():
                if event.phase == "queued":
                    trace.emit(PlanTraceEvent(event.rung, "skipped", "Dừng: " + reason,
                                              event.algorithm, elapsed))
                elif event.phase in ("searching", "verifying"):
                    phase = "cancelled" if status == "CANCELLED" else "rejected"
                    trace.emit(PlanTraceEvent(event.rung, phase, "Dừng: " + reason,
                                              event.algorithm, elapsed))
            trajectory = result.trajectory if result is not None else None
            trace.emit(PlanTraceEvent(
                "", "cancelled" if status == "CANCELLED" else "finished",
                f"{status}: {reason}", selected.algorithm if selected else "", elapsed,
                result.expanded if result is not None else None,
                trajectory.length if trajectory is not None else None,
                trajectory.n_cusps if trajectory is not None else None))

        try:
            result = func(*args, **kwargs)
        except Exception:
            finish("ERROR")
            raise
        finish(result.status, result)
        return result
    return traced


@_trace_outcome
@controlled_plan(8.0)
def plan(start: Pose, goal: Pose, cfg: VehicleConfig, obstacles: list[Obstacle],
         bounds: Bounds, params=None, time_limit: float | None = None,
         attempts: list[Attempt] | None = None) -> PlanResult:
    """Thử từng nấc cho tới khi có đường mà xe mô phỏng bám được.

    Truyền một list vào `attempts` để nhận nhật ký từng nấc đã thử.
    """
    p = params if isinstance(params, PortfolioParams) else PortfolioParams()
    if params is not None and not isinstance(params, PortfolioParams) and getattr(params, "time_limit", None):
        p = replace(p, time_limit=params.time_limit)
    if time_limit is not None:
        p = replace(p, time_limit=time_limit)
    # Vị trí tương đối của ô được xét trước khi bù. Cùng một đích kéo tay
    # không được đổi từ tiến vào ô sang lùi ra khỏi ô vì đổi bảng đo.
    nominal_radius = cfg.min_turn_radius
    free_fsd = (p.prefer_aligned and p.prefer_reverse_corner and p.ladder is None
                and p.route_intent is None and p.goal_slot is None)
    slot_fsd = (p.prefer_aligned and p.prefer_reverse_corner and p.ladder is None
                and p.goal_slot is not None and p.route_intent in (None, "forward_entry", "reverse_entry"))
    # Sau khi xe dừng giữa đường, ReplanTicket giữ chiều chạy cũ.
    # Việc gắn chiều không được làm mất bán kính quay đã đo của xe.
    directional_fsd = (p.prefer_aligned and p.prefer_reverse_corner and p.ladder is None
                       and p.route_intent in ("forward", "reverse", "forward_entry", "reverse_entry"))
    min_leg = 0.
    c1_preview = None
    if free_fsd or slot_fsd or directional_fsd:
        from autopark.control.lidar_throttle import LidarThrottle
        # Mỗi lần đổi chiều đều phải từ trạng thái đứng yên. Dành cả
        # dung sai dừng ở cuối chặng trước và quãng hãm của bộ điều khiển.
        throttle = LidarThrottle()
        min_leg = throttle.launch_stop_reserve_m + throttle.stop_band
        if p.c1_latency_s is not None and obstacles and p.verify:
            from autopark.planning.c1_preview import C1Preview
            tracker = p.tracker_params or TrackerParams()
            c1_preview = C1Preview(cfg, obstacles, bounds, throttle, p.c1_latency_s,
                                   preset_tolerance=tracker.preset_tolerance if tracker.preset_steer else None)
    # Bán kính quay của mô hình xe đạp là L/tan(góc). Chỉ thu hẹp
    # vùng lập đường theo đáp ứng đo được, không đổi giới hạn cơ khí,
    # thông số servo hay khóa nhận dạng xe khi nạp bảng.
    if (p.ladder is None and p.route_intent != "drive_calibration"
            and p.steering_gain is not None and .65 <= p.steering_gain < 1.):
        cfg = replace(cfg, max_steer=math.atan(p.steering_gain * math.tan(cfg.max_steer)))
    elif ((free_fsd or slot_fsd or directional_fsd) and p.steering_gain is None and p.min_planning_radius_m is not None
          and math.isfinite(p.min_planning_radius_m) and p.min_planning_radius_m > nominal_radius):
        # Góc đặt trả về từ ESP32 có thể lớn hơn góc tương đương suy ra
        # từ đường đi. Giữ nguyên xe thật, chỉ giới hạn độ cong khi tìm đường.
        cfg = replace(cfg, max_steer=math.atan(cfg.wheelbase / p.min_planning_radius_m))
    ladder = p.ladder or default_ladder()
    fine_first = p.ladder is None and _near_straight_corridor(start, goal, cfg, obstacles, bounds)
    if fine_first:
        ladder = [r for r in ladder if r.planner is ref.plan] + [r for r in ladder if r.planner is not ref.plan]
    if (p.ladder is None and p.goal_slot is not None
            and p.route_intent in (None, "forward_entry", "reverse_entry")):
        from autopark.control.lidar_throttle import LidarThrottle
        from autopark.planning import cand_maneuver_arcs as arcs
        # Chừa thêm 1 cm vì tư thế C1 khi xuất phát có thể lệch điểm đầu của đường.
        reserve = max(min_leg, LidarThrottle().launch_stop_reserve_m + .01)
        # Hướng vào ô chỉ ràng buộc chặng cuối. Cho phép lùi lấy chỗ khi
        # tiến vào ô và ngược lại, giữ khoảng khởi hành ở từng chặng.
        last_direction = {"forward_entry": 1, "reverse_entry": -1}.get(p.route_intent)
        ladder = [Rung("cung vào khe đủ chỗ khởi hành", arcs.plan_parking_arcs,
                       arcs.ParkingArcParams(reserve, entry_direction=last_direction), .6), *ladder]
        # Ô nằm chếch theo chiều đi có thể vào bằng hai cung nhẹ sau
        # một đoạn thẳng lấy chỗ. Kiểm đúng chiều cuối ngay khi sinh đường.
        dx, dy = start.to_body(goal.x, goal.y)
        if slot_fsd and last_direction is None and abs(start.heading_error_to(goal)) < math.pi/2:
            # Với ô song song chưa ấn định chiều vào, xét cả hai cách
            # tiến hoặc lùi lấy chỗ như khi người lái kéo xe đích tự do.
            approach = arcs.ParkingArcParams(reserve, max_cusps=p.max_cusps)
            ladder.insert(0, Rung("trả thẳng dọc lề", arcs.plan_rolling_connection, approach, .8))
            if abs(dy) >= cfg.width and abs(start.heading_error_to(goal)) <= math.radians(8):
                ladder.insert(1, Rung("dịch ngang dọc lề", arcs.plan_shift, approach, 1.2))
        if (slot_fsd and last_direction is not None and dx * last_direction > cfg.length
                and abs(dy) > cfg.width/2 and abs(start.heading_error_to(goal)) < math.pi/2):
            approach = arcs.ParkingArcParams(reserve, entry_direction=last_direction, max_cusps=p.max_cusps)
            ladder.insert(0, Rung("mở cung tránh vật trước ô", arcs.plan_rolling_connection, approach, .8))
            ladder.insert(1, Rung("đổi bán kính tránh vật bên ô", arcs.plan_offset_entry, approach, 1.0))
    if p.route_intent == "drive_calibration":
        from autopark.planning import cand_maneuver_arcs as arcs
        # Không thay bằng đường khác chỉ vì nó cũng đến cùng đích.
        ladder = [Rung("hiệu chuẩn xe", arcs.plan_calibration, arcs.ArcParams(p.route_intent), .5)]
    elif p.route_intent:
        from autopark.planning import cand_maneuver_arcs as arcs
        ladder = [Rung("cung theo tình huống", arcs.plan, arcs.ArcParams(p.route_intent, preview=c1_preview), .5), *ladder]
        if obstacles and p.verify and corridor.applicable(start, goal, cfg, p.route_intent):
            # Chừa phần dung sai còn lại cho bộ bám. Mỗi đích lấy mẫu được bám thử riêng.
            shift = min(p.accept_xy / 3, cfg.width / 8)
            offsets = (0., shift, -shift, shift / 2, -shift / 2)
            ladder[1:1] = [Rung(f"qua khe {1000 * delta:+.1f} mm", corridor.plan,
                                corridor.CorridorParams(delta), .35) for delta in offsets]
    # Đích kéo tay gần trục sau nhưng lệch hướng lớn dễ cho ra ba chặng
    # quá ngắn để lấy đà rồi hãm. Xét cùng các cung như khi chỉnh hướng
    # trong sa bàn, vẫn để bộ kiểm chọn theo đích và khoảng trống thực.
    free_turn = False
    if (p.prefer_aligned and p.ladder is None and p.route_intent is None and p.goal_slot is None
            and (p.max_cusps is None or p.max_cusps >= 2) and start.distance_to(goal) < cfg.length):
        x, y = start.to_body(goal.x, goal.y)
        yaw = start.heading_error_to(goal)
        free_turn = x >= 0 and y*yaw >= 0 and math.radians(20) < abs(yaw) < math.radians(75)
    if p.route_intent == "two_changes" or free_turn:
        from autopark.control.lidar_throttle import LidarThrottle
        from autopark.planning import cand_maneuver_arcs as arcs
        reserve = LidarThrottle().launch_stop_reserve_m
        roomy = arcs.ArcParams("two_changes", approach_m=cfg.wheelbase / 2, min_leg_m=reserve)
        balanced = arcs.ArcParams("two_changes", min_leg_m=reserve,
                                  steering_gain=p.steering_gain, min_curve=LidarThrottle.CURVE_MIN_STEER)
        ladder[:0] = [Rung("chỉnh hướng có đoạn lấy đà", arcs.plan, roomy, .5),
                      Rung("cân bằng ba chặng", arcs.plan_balanced, balanced, .7)]
    # Nếu đã biết đáp ứng lái của xe, thử lùi trực tiếp vào ô
    # song song trước phương án lấy chỗ hai lần đổi chiều. Nhánh
    # sát hết lái bên dưới vẫn được ưu tiên khi cần tiến chỉnh.
    parallel_slot = (slot_fsd and p.steering_gain is not None
                     and start.to_body(goal.x, goal.y)[0] < 0.)
    if (p.prefer_aligned and p.ladder is None and not p.route_intent
            and (p.goal_slot is None or parallel_slot)
            and abs(wrap_angle(goal.yaw - start.yaw)) <= math.radians(8)):
        # Đích song song với xe. Thử nối thẳng hoặc hai cung êm
        # trước lưới, vẫn phải kiểm thân xe và bám thử như mọi ứng viên.
        from autopark.planning import cand_maneuver_arcs as arcs
        from autopark.control.lidar_throttle import LidarThrottle
        reserve = LidarThrottle().launch_stop_reserve_m if p.max_cusps is None or p.max_cusps >= 1 else 0.
        ladder.insert(0, Rung("nối cùng hướng", arcs.plan, arcs.ArcParams(
            "aligned", min_leg_m=reserve, steering_gain=p.steering_gain if parallel_slot else None,
            preview=c1_preview), .5))
    if (p.prefer_aligned and p.ladder is None and p.route_intent is None
            and p.steering_gain is not None and .65 <= p.steering_gain < 1.
            and (p.max_cusps is None or p.max_cusps >= 1)):
        # Cùng giới hạn góc khi chọn cách vào ô và khi thử hai cung lùi.
        # Sát hết lái, đường ngắn nhất có thể mở đầu bằng chặng chỉ vài cm.
        from autopark.planning import cand_maneuver_arcs as arcs
        x, y = start.to_body(goal.x, goal.y)
        if arcs.needs_parallel_correction(x, y, start.heading_error_to(goal), cfg, p.steering_gain):
            from autopark.control.lidar_throttle import LidarThrottle
            adjustment = arcs.ParallelParams(LidarThrottle().launch_stop_reserve_m,
                                              p.steering_gain, LidarThrottle.CURVE_MIN_STEER,
                                              preview=c1_preview)
            ladder.insert(0, Rung("lùi song song rồi tiến chỉnh", arcs.plan_parallel_correction, adjustment, .6))
    if p.prefer_reverse_corner and p.ladder is None and p.route_intent in (None, "forward_entry", "reverse_entry"):
        # FSD dùng cùng cách tiếp cận cho đích kéo tay và ô phát hiện từ C1.
        # Không ép xe đổi số khi đích tiến đủ xa để ôm một cung đơn.
        x, y = start.to_body(goal.x, goal.y)
        yaw = wrap_angle(goal.yaw - start.yaw)
        if abs(abs(yaw) - math.pi/2) <= math.radians(15) and abs(y) >= nominal_radius:
            entry = {"forward_entry": 1, "reverse_entry": -1}.get(p.route_intent, 1 if y*yaw > 0 else -1)
            needs_setup = (entry == 1 and 0 <= x < cfg.min_turn_radius) or (entry == -1 and x >= 0)
            if needs_setup and (p.max_cusps is None or p.max_cusps >= (2 if entry == 1 else 1)):
                from autopark.control.lidar_throttle import LidarThrottle
                from autopark.planning import cand_maneuver_arcs as arcs
                reserve = LidarThrottle().launch_stop_reserve_m
                min_curve = LidarThrottle.CURVE_MIN_STEER if cfg.min_turn_radius > nominal_radius else 0.
                params_entry = arcs.ParkingArcParams(reserve, entry_direction=entry, min_curve=min_curve)
                ladder.insert(0, Rung("trả thẳng trước miệng ô", arcs.plan_perpendicular, params_entry, .6))
    if p.prefer_reverse_corner and p.ladder is None and p.route_intent in (None, "reverse", "reverse_entry"):
        from autopark.control.lidar_throttle import LidarThrottle
        from autopark.planning import cand_maneuver_arcs as arcs
        # Dùng hình học tương đối, không chọn thuật toán theo tên bài.
        x, y = start.to_body(goal.x, goal.y)
        yaw = wrap_angle(goal.yaw - start.yaw)
        if (p.route_intent is None and p.goal_slot is None
                and (p.max_cusps is None or p.max_cusps >= 2)
                and arcs.compact_corner_applicable(x, y, yaw, cfg)):
            compact = arcs.ArcParams("compact_corner", min_leg_m=LidarThrottle().launch_stop_reserve_m,
                                     steering_gain=p.steering_gain)
            # Nếu vừa ưu tiên một đường vào ô bằng đầu xe, thử góc hẹp
            # sau đường đó. Cả hai đều phải khớp đúng đích.
            rank = 1 if ladder and ladder[0].planner is arcs.plan_perpendicular else 0
            ladder.insert(rank, Rung("lùi lấy chỗ trước góc hẹp", arcs.plan_compact_corner, compact, .5))
        # Khi kéo xe đích tự do, FSD không gắn kiểu đỗ. Với đích vuông góc
        # quay đuôi về phía ô, thử cung tiến chỉnh nhẹ như khi chọn lùi vào ô.
        # Giữ các nấc cũ nếu thân xe không đủ chỗ hoặc bám thử không đạt.
        free_perpendicular = (p.route_intent is None and p.goal_slot is None
                              and abs(abs(yaw) - math.pi / 2) <= p.accept_yaw + 1e-9)
        if ((p.route_intent == "reverse_entry" or free_perpendicular)
                and (p.max_cusps is None or p.max_cusps >= 1)
                and arcs.forward_setup_applicable(x, y, yaw, cfg)):
            setup = arcs.ArcParams("reverse_entry", min_leg_m=LidarThrottle().launch_stop_reserve_m)
            ladder.insert(0, Rung("tiến chỉnh rồi lùi vào ô", arcs.plan_forward_setup, setup, .5))
        elif (p.route_intent == "reverse_entry" and (p.max_cusps is None or p.max_cusps >= 2)
              and arcs.lateral_reverse_entry(x, y, yaw, cfg)):
            # Khi lùi dở, đích cũ có thể đã nằm bên hông xe. Vẫn kiểm đầy đủ
            # va chạm và bám thử trước khi chọn phương án này thay cho cua gắt.
            lateral = arcs.ArcParams("reverse_entry", min_leg_m=LidarThrottle().launch_stop_reserve_m)
            ladder.insert(0, Rung("lùi vào ô bên hông", arcs.plan_reverse_adjustment, lateral, .5))
        elif (arcs.reverse_corner_applicable(x, y, yaw)
              or (free_fsd and arcs.reverse_adjustment_applicable(x, y, yaw, cfg))):
            corner = arcs.ArcParams("reverse", min_leg_m=LidarThrottle().launch_stop_reserve_m,
                                    steering_gain=p.steering_gain)
            single = arcs.reverse_corner_applicable(x, y, yaw)
            if single:
                ladder.insert(0, Rung("lùi trả lái dần", arcs.plan_reverse_corner, corner, .5))
            # Không thêm đoạn tiến nếu người dùng yêu cầu chỉ lùi.
            if (p.route_intent != "reverse" and (p.max_cusps is None or p.max_cusps >= 2)):
                ladder.insert(int(single), Rung("lùi cung rộng, tiến chỉnh, lùi thẳng",
                                      arcs.plan_reverse_adjustment, corner, .5))
    if free_fsd and (p.max_cusps is None or p.max_cusps > 0):
        from autopark.planning import cand_maneuver_arcs as arcs
        x, y = start.to_body(goal.x, goal.y)
        yaw = start.heading_error_to(goal)
        if (p.steering_gain is None and abs(abs(yaw)-math.pi/2) <= math.radians(10)
                and x*y*yaw > 0 and cfg.width <= min(abs(x), abs(y))
                and max(abs(x), abs(y)) < cfg.min_turn_radius + cfg.width/2
                and (p.max_cusps is None or p.max_cusps >= 2)):
            corner = arcs.ParkingArcParams(throttle.launch_stop_reserve_m, max_cusps=p.max_cusps)
            ladder.insert(0, Rung("đổi chiều trên tiếp tuyến", arcs.plan_rolling_corner, corner, .9))
        # Dịch ít hơn một bề rộng xe vẫn có thể cần hết lái nếu đích gần.
        # Khi chưa đo đáp ứng, xét góc cần thiết trước khi chọn chữ S ngắn.
        tight_shift = (p.steering_gain is None and x > 0 and abs(yaw) <= math.radians(8)
                       and abs(y) > .01
                       and math.atan(cfg.wheelbase * abs(arcs._opposed_curvature(x, y, yaw)))
                       >= throttle.FORWARD_MIN_STEER)
        if tight_shift or abs(yaw) > math.radians(8) or abs(y) >= cfg.width:
            # Tránh bẻ gần hết lái ngay khi khởi hành. Ưu tiên nối cung
            # nhẹ nếu chưa có cách vào ô chuyên biệt trong danh sách.
            pos = next((i for i, r in enumerate(ladder)
                        if r.planner in (direct.plan, lattice.plan)), len(ladder))
            split = False
            if p.steering_gain is None and abs(yaw) <= math.radians(8):
                # Đường chữ S trực tiếp không có đoạn trả lái trước khi
                # hãm. Chỉ ưu tiên đường lấy đà khi hai cung lùi quá gắt.
                k = arcs._opposed_curvature(x, y, yaw)
                if tight_shift or math.atan(cfg.wheelbase * abs(k)) >= throttle.CURVE_MIN_STEER:
                    pos = 0
                    split = abs(y) >= cfg.width and (p.max_cusps is None or p.max_cusps >= 2)
            rolling = arcs.ParkingArcParams(min_leg, max_cusps=p.max_cusps)
            ladder.insert(pos, Rung("lấy chỗ và trả thẳng", arcs.plan_rolling_connection, rolling, .6))
            if split:
                ladder.insert(pos+1, Rung("chia cung dịch ngang", arcs.plan_shift, rolling, 1.2))
                if x < 0 and c1_preview is not None:
                    setup = arcs.ParallelSetupParams(min_leg, c1_preview, tolerance_xy=p.accept_xy)
                    ladder.insert(pos+1, Rung("trả lái sớm rồi tiến chỉnh",
                                               arcs.plan_parallel_setup, setup, .8))
        # Chỉ thử lấy chỗ khi đích sát cản theo hướng vào. Đường ngắn
        # và ít lần đổi chiều vẫn được xét trước phương án này.
        if c1_preview is not None and not c1_preview.straight_finish_clear(
                goal, 1 if x > 0 else -1, boosted=True):
            pos = next((i for i, r in enumerate(ladder) if r.planner is lattice.plan), len(ladder))
            setup = arcs.SetupParams(min_leg, c1_preview, tolerance_xy=p.accept_xy)
            ladder.insert(pos, Rung("trả thẳng trước vùng hãm", arcs.plan_straight_runout, setup, .8))
        # Thử nối có dự phòng trước khi tìm trên lưới. Ưu tiên các
        # phương án đơn giản hơn đã xếp ở đầu danh sách.
        pos = next((i for i, r in enumerate(ladder) if r.planner is lattice.plan), len(ladder))
        ladder.insert(pos, Rung("nối đủ đà từng chặng", arcs.plan_parking_arcs,
                                arcs.ParkingArcParams(min_leg), .6))
    if ((slot_fsd or free_fsd) and (p.max_cusps is None or p.max_cusps > 0)
            and abs(start.heading_error_to(goal)) > TANGENT_LIMIT):
        from autopark.planning import cand_maneuver_arcs as arcs
        # Đích kéo tay giữ nguyên góc người lái chọn. Ô có kiểu đỗ
        # cố định phải kết thúc bằng đúng chiều tiến hoặc lùi vào ô.
        entry = {"forward_entry": 1, "reverse_entry": -1}.get(p.route_intent)
        if entry is None:
            entry = -1 if goal.to_body(start.x, start.y)[0] > 0 else 1
        reversal = arcs.ParkingArcParams(min_leg, entry_direction=entry, max_cusps=p.max_cusps)
        ladder.insert(0, Rung("trả lái khi quay đầu", arcs.plan_rolling_reversal, reversal, .9))
    if ((free_fsd or directional_fsd) and p.goal_slot is None
            and p.route_intent in (None, "forward", "reverse")
            and cfg.min_turn_radius > nominal_radius
            and start.distance_to(goal) <= cfg.length + cfg.width
            and abs(start.heading_error_to(goal)) <= math.radians(15)):
        from autopark.planning import cand_maneuver_arcs as arcs
        from autopark.control.lidar_throttle import LidarThrottle
        finish = arcs.FinishParams(p.accept_xy, p.accept_yaw, min_leg,
                                   allow_setup=free_fsd and (p.max_cusps is None or p.max_cusps >= 1))
        ladder.insert(0, Rung("chỉnh nhẹ cuối đường", arcs.plan_short_finish, finish, .4))
    # Dùng cùng biên góc với bộ nối tiếp tuyến. Đích vuông góc
    # không được mất đoạn lấy đà chỉ vì làm tròn ở đúng 90°.
    if ((free_fsd or slot_fsd or directional_fsd)
            and math.radians(8) < abs(start.heading_error_to(goal)) <= TANGENT_LIMIT):
        from autopark.planning import cand_maneuver_arcs as arcs
        # Thử cung tiếp tuyến trước khi dùng hai cung ngược dấu hoặc đổi số.
        entry = {"forward_entry": 1, "reverse_entry": -1, "forward": 1, "reverse": -1}.get(p.route_intent)
        bend = arcs.ParkingArcParams(min_leg, entry_direction=entry)
        ladder.insert(0, Rung("một cung giữa hai đoạn thẳng", arcs.plan_tangent_bend, bend, .5))
    single_candidate = None
    if ((free_fsd or slot_fsd or directional_fsd) and cfg.min_turn_radius > nominal_radius
            and math.radians(1) < abs(start.heading_error_to(goal)) <= TANGENT_LIMIT):
        from autopark.planning import cand_maneuver_arcs as arcs
        # Không đổi chiều hay trả lái giữa đường nếu hai tư thế nối được
        # bằng một cung duy nhất và thân xe còn đủ biên để bám.
        entry = {"forward_entry": 1, "reverse_entry": -1, "forward": 1, "reverse": -1}.get(p.route_intent)
        single = arcs.ParkingArcParams(min_leg, entry_direction=entry)
        pos = int(ladder[0].planner is arcs.plan_tangent_bend)
        single_candidate = Rung("giữ một cung tới đích", arcs.plan_single_bend, single, .45)
        ladder.insert(pos, single_candidate)
        # Chỉ lấy chỗ khi cho phép đổi chiều. Bài một chiều và thao tác
        # đã có thể đi thẳng vào cung vẫn giữ hướng người lái yêu cầu.
        if (p.route_intent in (None, "reverse_entry", "forward_entry")
                and (p.max_cusps is None or p.max_cusps >= 1)):
            setup = replace(single, max_cusps=p.max_cusps)
            # Thử hoàn tất ngay bằng một chặng trước khi buộc xe đổi chiều.
            setup_pos = pos + 1
            if setup_pos < len(ladder) and ladder[setup_pos].planner is arcs.plan_short_finish:
                setup_pos += 1
            ladder.insert(setup_pos, Rung("lấy chỗ rồi vào một cung", arcs.plan_bend_with_setup, setup, .45))
    if (c1_preview is not None and p.route_intent in (None,"reverse_entry","forward_entry")
            and (p.max_cusps is None or p.max_cusps >= 2)
            and math.radians(45.) <= abs(start.heading_error_to(goal)) <= TANGENT_LIMIT):
        from autopark.planning import cand_maneuver_arcs as arcs
        _, lateral = start.to_body(goal.x,goal.y)
        entry = p.route_intent or ("reverse_entry" if lateral*start.heading_error_to(goal)<0 else "forward_entry")
        params3 = arcs.ArcParams(entry, min_leg_m=min_leg, preview=c1_preview)
        ladder.insert(0, Rung("ba cung có dự phòng", arcs.plan_three_bends, params3, .75))
    if (free_fsd or slot_fsd or directional_fsd) and p.verify and direct.native_available():
        # Giữ ưu tiên cho các cung đã hiệu chuẩn, thử C++ trước lưới tổng quát.
        pos = next((i for i, r in enumerate(ladder)
                    if r.planner in (direct.plan, lattice.plan, ref.plan, rrt.plan)), len(ladder))
        ladder.insert(pos, Rung("Hybrid A* C++", direct.native_parking,
                                direct.DirectParams(safety_margin=.01, cruise_speed=.12), .35))
    trace = current_control().trace
    trace_started = time.perf_counter() if trace is not None else 0.0

    def emit(rung, phase, detail, result=None):
        if trace is not None:
            traj = result.trajectory if result is not None else None
            trace.emit(PlanTraceEvent(
                rung.name, phase, detail, _algorithm(rung), time.perf_counter() - trace_started,
                result.expanded if result is not None else None,
                traj.length if traj is not None else None,
                traj.n_cusps if traj is not None else None))

    for rung in ladder:
        emit(rung, "queued", "Ưu tiên lưới mịn: đích gần thẳng qua khe hẹp."
             if fine_first and rung.planner is ref.plan else "Chưa thử.")
    # Đích gần đã có nhịp gộp tinh: không tốn ngân sách thử đường trực tiếp xa.
    if p.ladder is None and start.distance_to(goal) < direct.DirectParams().min_distance:
        for rung in ladder:
            if rung.planner is direct.plan:
                emit(rung, "skipped", "Bỏ qua: đích gần hơn ngưỡng nối trực tiếp 0,70 m.")
        ladder = [r for r in ladder if r.planner is not direct.plan]

    t0 = time.perf_counter()
    log: list[Attempt] = attempts if attempts is not None else []
    scenario = (replace(p.verify_scenario) if p.verify_scenario is not None
                else _as_scenario(start, goal, obstacles, bounds)) if p.verify else None
    if scenario is not None:
        scenario.goal = ParkingGoal(goal, p.accept_xy, p.accept_yaw)
    fallback: PlanResult | None = None
    fallback_rung: Rung | None = None
    fallback_note = ""
    fallback_ok = False
    fallback_score = (True, math.inf, math.inf, math.inf, math.inf)
    last_failure: PlanResult | None = None
    longest_short_leg = None
    blocked_corridor = None

    # Chia đều phần thời gian dôi ra cho các nấc, giữ đúng tổng ngân sách
    total_budget = sum(r.budget for r in ladder)
    scale = p.time_limit / total_budget if total_budget > 0 else 1.0

    best_field = None
    field_cutoff = math.inf
    for index, rung in enumerate(ladder):
        if best_field is not None and time.perf_counter() >= field_cutoff:
            break
        current_control().check_cancelled()
        remaining = current_control().deadline - time.perf_counter()
        if remaining <= 0.05:
            for untried in ladder[index:]:
                emit(untried, "skipped", "Hết ngân sách: còn không quá 0,05 s; không chạy nấc này.")
            break
        # Cung đơn chỉ có một nghiệm hình học. Cho kiểm xong nghiệm
        # này trước khi thử đổi chiều, vẫn tuân thủ hạn chung và lệnh hủy.
        budget = remaining if rung is single_candidate else min(rung.budget * scale, remaining)
        t1 = time.perf_counter()
        emit(rung, "searching", f"Tìm đường: ngân sách nấc {budget:.2f} s.")
        result = rung.planner(start, goal, cfg, obstacles, bounds,
                              params=replace(rung.params, time_limit=budget))
        took = time.perf_counter() - t1

        if result.status == "CANCELLED":
            emit(rung, "cancelled", "Đã hủy: dừng tìm đường.", result)
            return result

        if result.status in ("GOAL_INVALID", "START_INVALID"):
            log.append(Attempt(rung.name, result.status, took, note=result.message))
            label = "Đích" if result.status == "GOAL_INVALID" else "Xuất phát"
            emit(rung, "rejected", f"{result.status}: {label} không hợp lệ; dừng thang.", result)
            return result                                # sai đầu bài: leo thang cũng vô ích
        if not result.ok or result.trajectory is None:
            log.append(Attempt(rung.name, result.status, took, note=result.message[:90]))
            last_failure = result
            reason = ("hết ngân sách nấc" if result.status == "TIMEOUT" else
                      "chưa tìm được đường" if result.status == "NO_PATH" else
                      "không có quỹ đạo" if result.ok else f"kết quả {result.status}")
            emit(rung, "rejected", f"Chuyển nấc nếu còn ngân sách: {reason}.", result)
            continue
        if not route_matches(p.route_intent, result.trajectory):
            last_failure = PlanResult("NO_PATH", "Đường chưa đúng chiều hoặc hình dạng của bài C1")
            log.append(Attempt(rung.name, last_failure.status, took, note=last_failure.message))
            emit(rung, "rejected", last_failure.message, result)
            continue
        if min_leg and result.trajectory.n_cusps:
            pts = result.trajectory.points
            short = min(pts[b].s - pts[a].s for a, b in result.trajectory.segments)
            if short <= min_leg and cfg.min_turn_radius > nominal_radius and p.verify:
                from autopark.planning.cand_maneuver_arcs import extend_short_legs
                adjusted = extend_short_legs(result.trajectory, cfg, obstacles, bounds,
                                             min_leg, margin=result.margin_used)
                if adjusted is not None:
                    result = replace(result, trajectory=adjusted,
                                     message="Đã dời điểm đổi chiều trên đoạn thẳng còn trống")
                    short = min(adjusted.points[b].s-adjusted.points[a].s for a, b in adjusted.segments)
            if short <= min_leg:
                if longest_short_leg is None or short > longest_short_leg:
                    longest_short_leg = short
                reason = (f"Chặng {short*100:.1f} cm quá ngắn để lấy đà và hãm "
                          f"khi đổi chiều (cần trên {min_leg*100:.1f} cm)")
                last_failure = PlanResult("NO_PATH", reason)
                log.append(Attempt(rung.name, last_failure.status, took, note=reason))
                emit(rung, "rejected", reason, result)
                continue
        if ((p.max_path_length is not None and result.trajectory.length > p.max_path_length)
                or (p.max_cusps is not None and result.trajectory.n_cusps > p.max_cusps)):
            last_failure = PlanResult("MANEUVER_LIMIT", "Chưa tìm được thao tác đủ ngắn trong giới hạn tiến/lùi")
            log.append(Attempt(rung.name, last_failure.status, took, note=last_failure.message))
            reason = ("đường dài hơn giới hạn" if p.max_path_length is not None
                      and result.trajectory.length > p.max_path_length else "quá số lần đổi chiều")
            emit(rung, "rejected", f"Chuyển nấc nếu còn ngân sách: {reason}.", result)
            continue
        if not p.verify or scenario is None:
            log.append(Attempt(rung.name, "OK", took, tracked=True, note="không kiểm chứng"))
            emit(rung, "accepted", "Đã chọn: cấu hình tắt kiểm chứng kín vòng.", result)
            return _stamp(result, rung, log, time.perf_counter() - t0)

        if min_leg and p.c1_latency_s is not None:
            from autopark.planning.trajectory import shape_reverse_bends
            shape_reverse_bends(result.trajectory, cfg, min_leg, throttle.speed_cap)
        if c1_preview is not None:
            conflict = c1_preview.first_conflict(result.trajectory)
            if conflict is not None:
                blocked_corridor = conflict
                log.append(Attempt(rung.name, "NO_PATH", time.perf_counter() - t1, note=conflict))
                emit(rung, "rejected", conflict, result)
                continue
        emit(rung, "verifying", "Kiểm chứng: cho xe mô phỏng bám đường kín vòng.", result)
        try:
            run = rollout(scenario, cfg, result.trajectory, tracker_params=p.tracker_params,
                          max_time=p.verify_max_time)
        except ComputationTimedOut:
            log.append(Attempt(rung.name, "TIMEOUT", time.perf_counter() - t1,
                               note="Hết thời gian kiểm chứng"))
            last_failure = PlanResult("TIMEOUT", "Hết thời gian kiểm chứng đường")
            emit(rung, "rejected", "Hết ngân sách kiểm chứng: chưa được nhận đường này.", result)
            for untried in ladder[index + 1:]:
                emit(untried, "skipped", "Dừng thang: hết thời gian kiểm chứng.")
            break
        rep = run.report
        if p.goal_slot is not None and not body_fits_slot(cfg, rep.final_state.pose, p.goal_slot):
            last_failure = PlanResult("TRACKING_FAILED", "Bám thử kết thúc với thân xe ra ngoài ô C1")
            log.append(Attempt(rung.name, last_failure.status, took, note=last_failure.message))
            emit(rung, "rejected", last_failure.message, result)
            continue
        if not rep.completed:
            last_failure = PlanResult("TRACKING_FAILED", rep.describe())
        tracked = bool(rep.completed and not rep.collided
                       and rep.position_error <= min(p.verify_xy, p.accept_xy)
                       and abs(rep.heading_error) <= min(p.verify_yaw, p.accept_yaw))
        log.append(Attempt(rung.name, "OK", took, tracked, rep.position_error, rep.heading_error,
                           "" if tracked else rep.describe()[:90]))
        if c1_preview is not None and rep.completed and not rep.collided and (
                rep.position_error <= p.accept_xy and abs(rep.heading_error) <= p.accept_yaw):
            # Chỉ so các đường đạt cả hình học, hành lang và kiểm bám.
            # Khi đã có phương án, dành tối đa một khoảng ngắn tìm
            # cách giảm số chặng. Giữ nguyên hạn chung và quyền hủy.
            score = parking_score(result.trajectory, cfg, min_leg)
            if best_field is None:
                field_cutoff = min(current_control().deadline, time.perf_counter() + .80)
            if best_field is None or score < best_field[0]:
                best_field = score, result, rung
            if result.trajectory.n_cusps == 0 and tracked:
                break
            continue
        if tracked:
            # Cả hai đều đạt nghiệm thu: không đổi đường ngắn, ít thao tác lấy
            # nhiều nhịp tới/lui chỉ để cải thiện một phần nhỏ sai số góc cuối.
            if fallback_ok and (fallback.trajectory.n_cusps, fallback.trajectory.length) < \
                    (result.trajectory.n_cusps, result.trajectory.length):
                emit(rung, "rejected", "Không chọn: đường trước đã đạt nghiệm thu, ít đổi chiều hoặc ngắn hơn.", result)
                break
            emit(rung, "accepted", "Đã chọn: bám xong, không va chạm, đạt ngưỡng kiểm chứng chặt.", result)
            return _stamp(result, rung, log, time.perf_counter() - t0)
        # Đường đạt CẢ HAI dung sai luôn đứng trước đường không đạt, dù lệch hướng ít hơn.
        acceptable = (rep.position_error <= p.accept_xy
                      and abs(rep.heading_error) <= p.accept_yaw)
        if fine_first and rung.planner is ref.plan and rep.completed and not rep.collided and acceptable:
            # This corridor's fine solution already satisfies the requested
            # tolerances. Do not spend the remaining search budget improving
            # the optional, stricter early-exit target (e.g. 4 vs 5 degrees).
            emit(rung, "accepted", "Đã chọn: bám qua khe hẹp, không va chạm, đạt dung sai của đích.", result)
            return _stamp(result, rung, log, time.perf_counter() - t0)
        score = (not acceptable,
                 result.trajectory.n_cusps if acceptable else math.inf,
                 result.trajectory.length if acceptable else math.inf,
                 abs(rep.heading_error), rep.position_error)
        finished = rep.completed or getattr(rep, "path_finished", False)
        if finished and not rep.collided and (fallback is None or score < fallback_score):
            if fallback_rung is not None and fallback_ok:
                emit(fallback_rung, "rejected", "Không chọn: có đường dự phòng xếp hạng tốt hơn.", fallback)
            fallback = result
            fallback_rung = rung
            fallback_score = score
            fallback_ok = acceptable
            fallback_note = (f"nấc '{rung.name}': xe mô phỏng dừng cách đích "
                             f"{rep.position_error * 100:.1f} cm / {math.degrees(rep.heading_error):+.1f}°")
            if acceptable:
                emit(rung, "rejected", "Giữ dự phòng: đạt nghiệm thu nhưng chưa đạt kiểm chứng chặt; thử tiếp nếu còn ngân sách.", result)
                continue
        reason = ("mô phỏng va chạm" if rep.collided else
                  "mô phỏng chưa đi hết đường" if not finished else
                  "sai số vị trí vượt dung sai nghiệm thu" if rep.position_error > p.accept_xy else
                  "sai số hướng vượt dung sai nghiệm thu" if abs(rep.heading_error) > p.accept_yaw else
                  "đường dự phòng hiện có tốt hơn")
        emit(rung, "rejected", f"Chuyển nấc nếu còn ngân sách: {reason}.", result)

    elapsed = time.perf_counter() - t0
    if best_field is not None:
        _, chosen, source = best_field
        emit(source, "accepted", "Đã kiểm hành lang, ưu tiên ít đổi chiều và cung rộng.", chosen)
        return _stamp(chosen, source, log, elapsed)
    if fallback is not None:
        traj = fallback.trajectory
        if fallback_ok:
            emit(fallback_rung, "accepted", "Đã chọn đường dự phòng: đạt nghiệm thu; ưu tiên ít đổi chiều rồi đường ngắn.", fallback)
        head = f"Tìm được đường dài {traj.length:.2f} m, {traj.n_cusps} lần đổi chiều"
        tail = (f" [{fallback_note}, trong dung sai]" if fallback_ok
                else f" — CẢNH BÁO: NGOÀI dung sai ({fallback_note})")
        return PlanResult("OK" if fallback_ok else "TRACKING_FAILED", head + tail, traj, elapsed,
                          fallback.expanded, fallback.popped, fallback.rs_tries, fallback.margin_used)
    if blocked_corridor is not None:
        return PlanResult("NO_PATH", blocked_corridor + ". Chưa tìm được đường khác đủ khoảng dừng.",
                          None, elapsed)
    if last_failure is not None:
        if longest_short_leg is not None and (free_fsd or slot_fsd):
            # Giữ lý do có ích khi nấc tìm cuối hết thời gian. Không
            # khẳng định mọi lời giải đều bị chặn khi chưa tìm hết.
            return PlanResult(last_failure.status,
                              f"Đường tìm được có chặng chỉ {longest_short_leg*100:.1f} cm, "
                              f"cần trên {min_leg*100:.1f} cm để lấy đà và hãm. "
                              "Chưa tìm được đường khác phù hợp.",
                              None, elapsed, last_failure.expanded, last_failure.popped)
        return PlanResult(last_failure.status,
                          f"Đã thử {len(log)} nấc, không nấc nào ra đường. Cuối cùng: {last_failure.message}",
                          None, elapsed, last_failure.expanded, last_failure.popped)
    return PlanResult("TIMEOUT", "Không nấc nào chạy được trong ngân sách thời gian", None, elapsed)


def _stamp(result: PlanResult, rung: Rung, log: list[Attempt], elapsed: float) -> PlanResult:
    traj = result.trajectory
    return PlanResult(
        "OK",
        f"Tìm được đường dài {traj.length:.2f} m, {traj.n_cusps} lần đổi chiều "
        f"[nấc '{rung.name}', {len(log)} lần thử, {elapsed:.2f} s]",
        traj, elapsed, result.expanded, result.popped, result.rs_tries, result.margin_used)
