"""Bản v4 (học theo jevpilot): mỗi lần hỏi, bộ não chọn trong ~8 THAO TÁC dài đã lọc an toàn, không phải nhịp ngắn.

Mỗi lần hỏi:
1. Rải các thao tác ứng viên: một đoạn (tiến/lùi × 5 mức lái × 5 độ dài, 3–45 cm) và hai đoạn có một lần đổi chiều
   (tiến rồi lùi hoặc lùi rồi tiến, mỗi đoạn 15 hoặc 30 cm).
2. Lọc bỏ thao tác mà thân xe quét trúng vật trên bản đồ (bộ não không bao giờ thấy chúng).
3. Chấm điểm cục bộ (cách đích, lệch hướng, độ dài, đổi chiều) CHỈ để chọn ra ~8 lựa chọn gửi đi: 4 tốt nhất,
   tốt nhất của từng nhóm (chỉ tiến / chỉ lùi / có đổi chiều) và 2 lựa chọn khám phá. Điểm số không gửi cho bộ não.
4. Mỗi lựa chọn kèm hệ quả: cách đích, lệch hướng, khoảng trống nhỏ nhất tới vật cản, độ dài, số lần đổi chiều.
5. Chỉ còn một lựa chọn an toàn thì không gọi API.
"""
from __future__ import annotations

import base64
import math
import random
import time
from dataclasses import dataclass, field

from shapely.geometry import LineString

from autopark.decision.brain import (DONE, INSTRUCTIONS_IMAGE, STEER_TEXT, Observation, read_gemini_key,
                                     render_bev)
from autopark.domain.types import Pose, Scenario, VehicleConfig, wrap_angle
from autopark.geometry.footprint import body_polygon, bounds_polygon, check_motion, obstacle_polygon
from autopark.simulation.vehicle import integrate_bicycle

STEERS = {"hard_left": 1.0, "left": 0.5, "straight": 0.0, "right": -0.5, "hard_right": -1.0}


@dataclass(frozen=True)
class Segment:
    direction: int        # +1 tiến, -1 lùi
    steer: str            # khóa trong STEERS
    length: float         # m

    def text(self) -> str:
        way = "forward" if self.direction > 0 else "reverse"
        return f"{way} {self.length * 100:.0f} cm {STEER_TEXT[self.steer].replace('with ', '')}"


@dataclass
class Candidate:
    segments: tuple[Segment, ...]
    path: list[Pose]
    end: Pose
    cost: float = math.inf
    info: dict = field(default_factory=dict)
    trajectory: object | None = None      # cách lai: đường của bộ lập đường, chạy bằng bộ lái theo đường

    @property
    def cusps(self) -> int:
        if self.trajectory is not None:
            return self.trajectory.n_cusps
        return sum(1 for a, b in zip(self.segments, self.segments[1:]) if a.direction != b.direction)

    def text(self) -> str:
        if self.trajectory is not None:
            return (f"follow the full parking path computed by the classical planner "
                    f"({self.trajectory.length * 100:.0f} cm, {self.trajectory.n_cusps} direction changes)")
        return ", then ".join(s.text() for s in self.segments)


def planner_candidate(cfg: VehicleConfig, scenario: Scenario, pose: Pose, goal: Pose,
                      time_limit: float = 4.0) -> Candidate | None:
    """Cách lai: hỏi bộ lập đường hiện tại một đường từ vị trí đang đứng tới đích; đường đã được chạy thử kín vòng
    trong bộ lập đường. Trả về một lựa chọn kèm kết quả chạy thử (sai số cuối dự kiến)."""
    from dataclasses import replace as dc_replace
    from autopark.planning.maneuver_planner import plan_maneuver
    from autopark.planning.types import PlannerParams
    from autopark.simulation.rollout import rollout
    sc = dc_replace(scenario, start=pose)
    res = plan_maneuver(sc, cfg, PlannerParams(time_limit=time_limit))
    if not res.ok or res.trajectory is None:
        return None
    traj = res.trajectory
    rep = rollout(sc, cfg, traj, max_time=120.0).report
    if rep.collided:
        return None
    path = [p.pose for p in traj.points]
    c = Candidate((), path, rep.final_state.pose if hasattr(rep, "final_state") else path[-1], trajectory=traj)
    c.cost = -1.0
    c.info = {"maneuver": c.text(), "source": "classical planner, verified in simulation",
              "after": {"distance_to_goal_cm": round(rep.position_error * 100, 1),
                        "heading_error_deg": round(math.degrees(rep.heading_error), 1),
                        "reaches_goal_within_tolerance": bool(rep.completed)},
              "min_clearance_to_obstacles_cm": clearance_cm(cfg, scenario, path),
              "length_cm": round(traj.length * 100), "direction_changes": traj.n_cusps}
    return c


def simulate(cfg: VehicleConfig, pose: Pose, segments, step_m: float = 0.02) -> list[Pose]:
    out = [pose]
    for s in segments:
        n = max(1, round(s.length / step_m))
        for _ in range(n):
            out.append(integrate_bicycle(out[-1], s.direction * s.length / n, STEERS[s.steer] * cfg.max_steer,
                                         1.0, cfg.wheelbase))
    return out


def generate(cfg: VehicleConfig) -> list[tuple[Segment, ...]]:
    seqs = []
    for d in (1, -1):
        for st in STEERS:
            for ln in (0.03, 0.06, 0.10, 0.25, 0.45):
                seqs.append((Segment(d, st, ln),))
    for d in (1, -1):
        for s1 in STEERS:
            for s2 in STEERS:
                for l1 in (0.15, 0.30):
                    for l2 in (0.15, 0.30):
                        seqs.append((Segment(d, s1, l1), Segment(-d, s2, l2)))
    return seqs


SEQUENCES: list[tuple[Segment, ...]] | None = None


def _safe(cfg, scenario, path, margin=0.01) -> bool:
    pts = path[::2]
    if pts[-1] is not path[-1]:
        pts.append(path[-1])
    return all(check_motion(cfg, a, b, scenario.obstacles, scenario.bounds, margin).ok for a, b in zip(pts, pts[1:]))


def clearance_cm(cfg: VehicleConfig, scenario: Scenario, path: list[Pose]) -> float:
    obs = [obstacle_polygon(o) for o in scenario.obstacles]
    wall = LineString(list(bounds_polygon(scenario.bounds).exterior.coords))
    best = math.inf
    for p in path[::3] + [path[-1]]:
        body = body_polygon(cfg, p)
        best = min([best, body.distance(wall)] + [body.distance(o) for o in obs])
    return round(best * 100, 1)


def cost(end: Pose, goal: Pose, c: Candidate) -> float:
    total = sum(s.length for s in c.segments)
    return end.distance_to(goal) + 0.25 * abs(wrap_angle(end.yaw - goal.yaw)) + 0.03 * c.cusps + 0.02 * total


def options(cfg: VehicleConfig, scenario: Scenario, pose: Pose, goal: Pose, rng: random.Random,
            k_best: int = 4, k_explore: int = 2, hybrid: bool = False) -> list[Candidate]:
    opts = _options(cfg, scenario, pose, goal, rng, k_best, k_explore)
    if hybrid:
        pc = planner_candidate(cfg, scenario, pose, goal)
        if pc is not None:
            opts = [pc] + opts
    return opts


def _options(cfg: VehicleConfig, scenario: Scenario, pose: Pose, goal: Pose, rng: random.Random,
             k_best: int = 4, k_explore: int = 2) -> list[Candidate]:
    global SEQUENCES
    if SEQUENCES is None:
        SEQUENCES = generate(cfg)
    safe: list[Candidate] = []
    for seq in SEQUENCES:
        path = simulate(cfg, pose, seq)
        if not _safe(cfg, scenario, path):
            continue
        c = Candidate(seq, path, path[-1])
        c.cost = cost(c.end, goal, c)
        safe.append(c)
    if not safe:
        return []
    safe.sort(key=lambda c: c.cost)
    chosen: list[Candidate] = safe[:k_best]
    groups = {"forward_only": lambda c: all(s.direction > 0 for s in c.segments),
              "reverse_only": lambda c: all(s.direction < 0 for s in c.segments),
              "with_direction_change": lambda c: c.cusps > 0}
    for pred in groups.values():
        for c in safe:
            if pred(c):
                if c not in chosen:
                    chosen.append(c)
                break
    rest = [c for c in safe if c not in chosen]
    chosen += rng.sample(rest, min(k_explore, len(rest)))
    for c in chosen:
        gx, gy = c.end.to_body(goal.x, goal.y)
        c.info = {
            "maneuver": c.text(),
            "after": {"distance_to_goal_cm": round(c.end.distance_to(goal) * 100, 1),
                      "goal_ahead_cm": round(gx * 100, 1), "goal_left_cm": round(gy * 100, 1),
                      "heading_error_deg": round(math.degrees(wrap_angle(goal.yaw - c.end.yaw)), 1)},
            "min_clearance_to_obstacles_cm": clearance_cm(cfg, scenario, c.path),
            "length_cm": round(sum(s.length for s in c.segments) * 100),
            "direction_changes": c.cusps,
        }
    return chosen


INSTRUCTIONS_V4 = (
    "You are the driving brain of a small car-like robot (front-wheel steering, it cannot move sideways) that must "
    "park exactly at the goal pose. Each turn you pick ONE of the listed maneuvers; the car executes it, stops, and "
    "you are asked again with new options. All listed maneuvers are already checked to be collision-free. For each "
    "option you get its predicted result: distance and heading error to the goal after it, where the goal will be "
    "relative to the car, the smallest clearance to obstacles along the way, its length and number of direction "
    "changes. One option may be a complete parking path computed by a classical planner; its predicted result comes "
    "from a closed-loop simulation. Choose the option that leads to the goal most reliably, thinking a few maneuvers ahead like a human "
    "parking: it can be right to first move away from the goal to get a better angle. Prefer larger clearance and "
    "fewer direction changes when progress is similar. Choose 'done' only if the car is ALREADY within the position "
    "and heading tolerance."
)


@dataclass
class ManeuverResult:
    choice: Candidate | None       # None = done
    local: bool = False            # quyết định tại chỗ, không gọi API


class LocalManeuverBrain:
    """Mốc so sánh: luôn chọn lựa chọn có điểm cục bộ tốt nhất (không gọi API) – tách đóng góp của Gemini."""
    name = "v4_diem_cuc_bo"

    def __init__(self):
        self.calls = 0
        self.tokens = 0
        self.latencies: list[float] = []

    def decide(self, state: dict, opts: list[Candidate], within_tolerance: bool, *_args) -> ManeuverResult:
        if within_tolerance:
            return ManeuverResult(None, True)
        return ManeuverResult(min(opts, key=lambda c: c.cost), True)


@dataclass
class GeminiManeuverBrain:
    image: bool = False
    hybrid: bool = False
    model: str = "gemini-decision-1"
    min_interval_s: float = 0.32
    calls: int = 0
    tokens: int = 0
    latencies: list[float] = field(default_factory=list)
    errors: int = 0
    probs: list[dict] = field(default_factory=list)

    def __post_init__(self):
        key = read_gemini_key()
        if not key:
            raise RuntimeError("Chưa có GEMINI_API_KEY trong biến môi trường")
        from google import genai
        self.client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        self._last = 0.0
        self.name = "gemini_v4" + ("+anh" if self.image else "") + ("+lai" if self.hybrid else "")

    def decide(self, state: dict, opts: list[Candidate], within_tolerance: bool,
               scenario: Scenario, cfg: VehicleConfig, pose: Pose, goal: Pose) -> ManeuverResult:
        if len(opts) == 1 and not within_tolerance:
            return ManeuverResult(opts[0], True)
        aliases = {f"m{i}": c for i, c in enumerate(opts)}
        criteria = {k: c.info["maneuver"] for k, c in aliases.items()}
        criteria[DONE] = "stop: the car is already within tolerance of the goal"
        payload = dict(state)
        payload["options"] = {k: c.info for k, c in aliases.items()}
        text = Observation(payload, {}).text()
        if self.image:
            png = render_bev(scenario, cfg, pose, goal)
            content = [{"type": "image", "data": base64.b64encode(png).decode(), "mime_type": "image/png"},
                       {"type": "text", "text": text}]
        else:
            content = text
        instr = INSTRUCTIONS_V4 + (INSTRUCTIONS_IMAGE if self.image else "")
        wait = self.min_interval_s - (time.perf_counter() - self._last)
        if wait > 0:
            time.sleep(wait)
        for attempt in range(4):
            t0 = time.perf_counter()
            try:
                res = self.client.decisions.create(
                    model=self.model, input=content,
                    questions={"maneuver": {"type": "choice", "instructions": instr, "criteria": criteria}})
            except Exception:
                self.errors += 1
                time.sleep(1.5 * (attempt + 1))
                continue
            self._last = time.perf_counter()
            self.latencies.append(self._last - t0)
            self.calls += 1
            usage = getattr(res, "usage", None)
            self.tokens += int(getattr(usage, "total_input_tokens", 0) or 0)
            ans = res.answers["maneuver"]
            self.probs.append(dict(getattr(ans, "probabilities", {}) or {}))
            if ans.choice == DONE:
                return ManeuverResult(None)
            return ManeuverResult(aliases.get(ans.choice, opts[0]))
        raise RuntimeError("Gemini Decisions API lỗi liên tiếp 4 lần")
