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
from autopark.control.tracker import TrackerParams
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario, VehicleConfig, wrap_angle
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.planning import cand_direct as direct
from autopark.planning import cand_lattice_macro as lattice
from autopark.planning import cand_reference as ref
from autopark.planning import cand_rrt_rs as rrt
from autopark.planning.types import PlanResult
from autopark.simulation.rollout import rollout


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
    ladder = p.ladder or default_ladder()
    fine_first = p.ladder is None and _near_straight_corridor(start, goal, cfg, obstacles, bounds)
    if fine_first:
        ladder = [r for r in ladder if r.planner is ref.plan] + [r for r in ladder if r.planner is not ref.plan]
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

    # Chia đều phần thời gian dôi ra cho các nấc, giữ đúng tổng ngân sách
    total_budget = sum(r.budget for r in ladder)
    scale = p.time_limit / total_budget if total_budget > 0 else 1.0

    for index, rung in enumerate(ladder):
        current_control().check_cancelled()
        remaining = current_control().deadline - time.perf_counter()
        if remaining <= 0.05:
            for untried in ladder[index:]:
                emit(untried, "skipped", "Hết ngân sách: còn không quá 0,05 s; không chạy nấc này.")
            break
        budget = min(rung.budget * scale, remaining)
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
        if not rep.completed:
            last_failure = PlanResult("TRACKING_FAILED", rep.describe())
        tracked = bool(rep.completed and not rep.collided
                       and rep.position_error <= min(p.verify_xy, p.accept_xy)
                       and abs(rep.heading_error) <= min(p.verify_yaw, p.accept_yaw))
        log.append(Attempt(rung.name, "OK", took, tracked, rep.position_error, rep.heading_error,
                           "" if tracked else rep.describe()[:90]))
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
    if fallback is not None:
        traj = fallback.trajectory
        if fallback_ok:
            emit(fallback_rung, "accepted", "Đã chọn đường dự phòng: đạt nghiệm thu; ưu tiên ít đổi chiều rồi đường ngắn.", fallback)
        head = f"Tìm được đường dài {traj.length:.2f} m, {traj.n_cusps} lần đổi chiều"
        tail = (f" [{fallback_note}, trong dung sai]" if fallback_ok
                else f" — CẢNH BÁO: NGOÀI dung sai ({fallback_note})")
        return PlanResult("OK" if fallback_ok else "TRACKING_FAILED", head + tail, traj, elapsed,
                          fallback.expanded, fallback.popped, fallback.rs_tries, fallback.margin_used)
    if last_failure is not None:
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
