"""So sánh bộ não ra quyết định (Decisions API) với bộ lập đường hiện tại, chỉ trong MÔ PHỎNG.

Chạy (cmd.exe, mỗi lệnh một dòng):

    .venv\\Scripts\\python.exe -X utf8 -m autopark.decision.bench --brains planner,greedy --out runs\\decision_bench\\thu
    .venv\\Scripts\\python.exe -X utf8 -m autopark.decision.bench --brains planner,gemini --max-steps 150 --out runs\\decision_bench\\gemini

Mỗi lượt của bộ não: hỏi một nước đi → xe ảo đi đúng một nhịp rồi dừng → hỏi tiếp. Lớp an toàn giữ nguyên: nước đi
bị chặn nếu cảm biến khoảng cách theo chiều đi thấy vật gần hơn quãng nhịp + 3 cm; va chạm thật trong mô phỏng là
lượt hỏng. Kết quả ghi `results.json` và `summary.md` trong thư mục --out.
"""
from __future__ import annotations

from types import SimpleNamespace
import argparse
import copy
import json
import math
import statistics
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from autopark.decision.brain import DONE, MOVES, LIDAR_MOUNT, GeminiBrain, GreedyBrain, observe, path_hits, predict
from autopark.domain.types import ParkingGoal, Scenario, VehicleConfig, wrap_angle
from autopark.simulation.world import SimWorld
from autopark.safety.c1_guard import Body, blocked_by_c1

ROOT = Path(__file__).resolve().parents[2]
SPEED = 0.12

GEMINI_PRICE_PER_M = 0.10            # USD / 1 triệu token đầu vào (gói trả phí; gói miễn phí = 0)


@dataclass
class EpisodeResult:
    brain: str
    scenario: str
    success: bool
    collided: bool
    reason: str
    steps: int
    cusps: int
    distance_m: float
    sim_time_s: float
    pos_error_cm: float
    heading_error_deg: float
    decisions: int
    safety_blocks: int
    latency_mean_ms: float | None
    latency_p95_ms: float | None
    tokens: int
    cost_usd: float
    wall_s: float


def scenarios(cfg: VehicleConfig) -> list[tuple[str, Scenario]]:
    from autopark.planning import slot_finder as sf
    from autopark.storage.scenario_store import load_scenario
    out = []
    for name, f in (("cua_hep", "thao_tac_cua_hep.json"), ("lui_vao_khe", "thao_tac_lui_vao_khe.json")):
        out.append((name, load_scenario(ROOT / "scenarios" / f)))
    for name, f, idx in (("vuong_goc_o2", "tim_khe_vuong_goc.json", 1), ("song_song", "tim_khe_song_song.json", 0)):
        sc = load_scenario(ROOT / "scenarios" / f)
        states, grid = sf.sim_map(sc, resolution=0.02)
        cands = sf.find_slots(states, grid, cfg, vehicle_pose=sc.start)
        c = cands[idx]
        goal = c.goal_pose(cfg, c.modes[0], sc.start.yaw)
        out.append((name, replace(sc, goal=ParkingGoal(goal, sc.goal.tolerance_xy, sc.goal.tolerance_yaw),
                                  maneuver=sf.wide_limits(sc.bounds, 6))))
    return out


def run_brain(brain, name: str, sc: Scenario, cfg: VehicleConfig, max_steps: int, *,
              veto: bool = False, done_check: bool = False) -> EpisodeResult:
    """veto: chặn nước đi mà đường quét thân xe chạm vật trên bản đồ (lớp an toàn dùng LiDAR/bản đồ).
    done_check: chỉ chấp nhận "done" khi xe thật sự trong dung sai; nếu không thì ghi lại và hỏi tiếp."""
    t_wall = time.perf_counter()
    world = SimWorld(copy.deepcopy(sc), cfg, dt=0.005)
    goal = sc.goal.pose
    history: list[str] = []
    cusps = blocks = consecutive_blocks = false_done = 0
    last_dir = 0
    reason, collided = "", False
    steps = 0
    lookahead = getattr(brain, "lookahead", False)
    image = getattr(brain, "image", False)
    while steps < max_steps:
        pose = world.state.pose
        obs = observe(sc, cfg, pose, goal, history, steps, max_steps, cusps, lookahead=lookahead, image=image)
        move = brain.decide(obs, sc, pose, goal)
        if move == DONE:
            inside = (pose.distance_to(goal) <= sc.goal.tolerance_xy
                      and abs(wrap_angle(pose.yaw - goal.yaw)) <= sc.goal.tolerance_yaw)
            if done_check and not inside:
                false_done += 1
                history.append("done (REJECTED: not yet within tolerance)")
                steps += 1
                if false_done >= 5:
                    reason = "báo 'đã vào ô' sai 5 lần"
                    break
                continue
            reason = "bộ não báo đã vào ô"
            break
        d, f, length = MOVES[move]
        # Xét điểm nằm trong vùng thân xe sẽ đi qua thay vì lấy cả vách của khe đỗ.
        steering = f * cfg.max_steer
        out = SimpleNamespace(target_speed=d*SPEED, target_steer=steering, distance_to_end=length)
        obs_state = SimpleNamespace(speed=0., steer=steering)
        blocked = blocked_by_c1(obs.scan, LIDAR_MOUNT, Body.from_vehicle(cfg), out, obs_state,
                                latency_s=.15, decel_mps2=.6)
        if veto and not blocked:
            blocked = path_hits(cfg, sc, predict(cfg, pose, move), margin=0.01)
        if blocked:
            blocks += 1
            consecutive_blocks += 1
            history.append(f"{move} (BLOCKED by safety layer)")
            if consecutive_blocks >= 8:
                reason = "lớp an toàn chặn 8 lần liền"
                break
            steps += 1
            continue
        consecutive_blocks = 0
        if last_dir and d != last_dir:
            cusps += 1
        last_dir = d
        steer = f * cfg.max_steer
        # 1) xoay bánh khi đứng yên, 2) đi đúng một nhịp, 3) phanh về 0
        for _ in range(400):
            if abs(world.state.steer - steer) < 1e-3:
                break
            world.step(0.0, steer)
        start_dist = world.distance
        stopped = False
        while world.distance - start_dist < length:
            r = world.step(d * SPEED, steer)
            if r.stopped_by_collision:
                stopped = True
                break
        while not stopped and abs(world.state.speed) > 1e-6:
            r = world.step(0.0, steer)
            if r.stopped_by_collision:
                stopped = True
        steps += 1
        history.append(move)
        if world.collided:
            collided = True
            reason = "va chạm: " + world.last_collision.describe()
            break
    else:
        reason = f"quá {max_steps} nhịp"
    pe = world.state.pose.distance_to(goal)
    he = wrap_angle(world.state.pose.yaw - goal.yaw)
    success = (not collided and pe <= sc.goal.tolerance_xy and abs(he) <= sc.goal.tolerance_yaw)
    lat = [x * 1000 for x in brain.latencies]
    lat_sorted = sorted(lat)
    return EpisodeResult(
        brain.name, name, success, collided, reason, steps, cusps, world.distance, world.time,
        pe * 100, math.degrees(he), brain.calls, blocks,
        statistics.fmean(lat) if lat else None,
        lat_sorted[int(0.95 * (len(lat_sorted) - 1))] if lat else None,
        brain.tokens, brain.tokens * GEMINI_PRICE_PER_M / 1e6, time.perf_counter() - t_wall)


def _drive_segment(world: SimWorld, cfg: VehicleConfig, direction: int, steer: float, length: float) -> bool:
    """Xoay bánh khi đứng yên, đi đúng `length`, phanh về 0. Trả False nếu va chạm."""
    for _ in range(400):
        if abs(world.state.steer - steer) < 1e-3:
            break
        world.step(0.0, steer)
    start = world.distance
    while world.distance - start < length:
        if world.step(direction * SPEED, steer).stopped_by_collision:
            return False
    while abs(world.state.speed) > 1e-6:
        if world.step(0.0, steer).stopped_by_collision:
            return False
    return not world.collided


def _drive_trajectory(world: SimWorld, cfg: VehicleConfig, traj, max_time: float = 120.0) -> bool:
    """Chạy một đường của bộ lập đường bằng bộ lái theo đường (như rollout), trên chính thế giới mô phỏng."""
    from autopark.control.tracker import TrajectoryTracker
    tracker = TrajectoryTracker(traj, cfg)
    t_end = world.time + max_time
    speed = steer = 0.0
    while world.time < t_end:
        if world.step_count % 4 == 0:
            out = tracker.update(world.state)
            speed, steer = out.target_speed, out.target_steer
            if out.phase == "CUSP_POSE_ERROR":
                return False
            if out.done and abs(world.state.speed) < 1e-3:
                return True
        if world.step(speed, steer).stopped_by_collision:
            return False
    return False  # A time limit is not successful execution.


def run_maneuver_brain(brain, name: str, sc: Scenario, cfg: VehicleConfig, max_decisions: int = 40,
                       seed: int = 0) -> EpisodeResult:
    """Bản v4: mỗi quyết định chọn một thao tác dài trong ~8 lựa chọn đã lọc an toàn (xem decision/maneuvers.py)."""
    import random
    from autopark.decision.maneuvers import STEERS, options
    t_wall = time.perf_counter()
    rng = random.Random(seed)
    world = SimWorld(copy.deepcopy(sc), cfg, dt=0.005)
    goal = sc.goal.pose
    history: list[str] = []
    cusps = false_done = decisions = hybrid_used = 0
    last_dir = 0
    reason, collided = f"quá {max_decisions} quyết định", False
    execution_failed = False
    for decisions in range(1, max_decisions + 1):
        pose = world.state.pose
        inside = (pose.distance_to(goal) <= sc.goal.tolerance_xy
                  and abs(wrap_angle(pose.yaw - goal.yaw)) <= sc.goal.tolerance_yaw)
        state = observe(sc, cfg, pose, goal, history, decisions, max_decisions, cusps).data
        state.pop("step", None), state.pop("max_steps", None)
        opts = options(cfg, sc, pose, goal, rng, hybrid=getattr(brain, "hybrid", False))
        if not opts:
            reason = "không còn thao tác an toàn nào"
            break
        res = brain.decide(state, opts, inside, sc, cfg, pose, goal)
        if res.choice is None:
            if inside:
                reason = "bộ não báo đã vào ô"
                break
            false_done += 1
            history.append("done (REJECTED: not yet within tolerance)")
            if false_done >= 5:
                reason = "báo 'đã vào ô' sai 5 lần"
                break
            continue
        c = res.choice
        ok = True
        if c.trajectory is not None:                  # cách lai: chạy cả đường của bộ lập đường bằng bộ lái
            hybrid_used += 1
            ok = _drive_trajectory(world, cfg, c.trajectory)
            cusps += c.trajectory.n_cusps
            last_dir = c.trajectory.points[-1].direction
        for s in c.segments:
            if not ok:
                break
            if last_dir and s.direction != last_dir:
                cusps += 1
            last_dir = s.direction
            ok = _drive_segment(world, cfg, s.direction, STEERS[s.steer] * cfg.max_steer, s.length)
            if not ok:
                break
        history.append(c.text())
        if not ok:
            execution_failed = True
            collided = world.collided
            reason = ("va chạm: " + world.last_collision.describe() if collided
                      else "Bám quỹ đạo chưa hoàn tất: hết thời gian hoặc sai tư thế đổi chiều")
            break
    pe = world.state.pose.distance_to(goal)
    he = wrap_angle(world.state.pose.yaw - goal.yaw)
    success = (not execution_failed and not collided and pe <= sc.goal.tolerance_xy
               and abs(he) <= sc.goal.tolerance_yaw)
    if getattr(brain, "hybrid", False):
        reason += f" (chọn đường của bộ lập đường {hybrid_used} lần / {decisions} quyết định)"
    lat = sorted(x * 1000 for x in brain.latencies)
    return EpisodeResult(
        brain.name, name, success, collided, reason, decisions, cusps, world.distance, world.time,
        pe * 100, math.degrees(he), brain.calls, 0,
        statistics.fmean(lat) if lat else None, lat[int(0.95 * (len(lat) - 1))] if lat else None,
        brain.tokens, brain.tokens * GEMINI_PRICE_PER_M / 1e6, time.perf_counter() - t_wall)


def run_planner(name: str, sc: Scenario, cfg: VehicleConfig) -> EpisodeResult:
    from autopark.planning.maneuver_planner import plan_maneuver
    from autopark.planning.types import PlannerParams
    from autopark.simulation.rollout import rollout
    t0 = time.perf_counter()
    res = plan_maneuver(sc, cfg, PlannerParams(time_limit=8.0))
    plan_ms = (time.perf_counter() - t0) * 1000
    if not res.ok or res.trajectory is None:
        return EpisodeResult("planner_hien_tai", name, False, False, res.message, 0, 0, 0.0, 0.0, math.nan, math.nan,
                             1, 0, plan_ms, plan_ms, 0, 0.0, time.perf_counter() - t0)
    rep = rollout(sc, cfg, res.trajectory, max_time=180.0).report
    return EpisodeResult("planner_hien_tai", name, bool(rep.completed and not rep.collided), bool(rep.collided),
                         rep.reason or "đỗ xong", 0, res.trajectory.n_cusps, rep.distance, rep.sim_time,
                         rep.position_error * 100, math.degrees(rep.heading_error), 1, 0, plan_ms, plan_ms, 0, 0.0,
                         time.perf_counter() - t0)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--brains", default="planner,greedy", help="planner, greedy, gemini, gemini_v2, gemini_v3 (phân cách bằng dấu phẩy)")
    p.add_argument("--scenarios", default="all")
    p.add_argument("--max-steps", type=int, default=150)
    p.add_argument("--max-decisions", type=int, default=40, help="giới hạn số quyết định cho bản v4")
    p.add_argument("--repeat", type=int, default=1, help="số lần chạy lặp mỗi bộ não × kịch bản")
    p.add_argument("--out", type=Path, default=ROOT / "runs" / "decision_bench" / time.strftime("%Y%m%d_%H%M%S"))
    a = p.parse_args(argv)
    from autopark.storage.scenario_store import load_vehicle_config
    cfg = load_vehicle_config(ROOT / "configs" / "vehicle_measured.json")
    scs = scenarios(cfg)
    if a.scenarios != "all":
        keep = set(a.scenarios.split(","))
        scs = [s for s in scs if s[0] in keep]
    results: list[EpisodeResult] = []
    runs = [(rep, bname, sname, sc) for rep in range(a.repeat) for bname in a.brains.split(",") for sname, sc in scs]
    for rep, bname, sname, sc in runs:
            seed = rep
            if bname == "planner":
                r = run_planner(sname, sc, cfg)
            elif bname == "greedy":
                r = run_brain(GreedyBrain(cfg), sname, sc, cfg, a.max_steps)
            elif bname == "gemini":                       # bản 1: chỉ JSON trạng thái
                r = run_brain(GeminiBrain(), sname, sc, cfg, a.max_steps)
            elif bname == "gemini_v2":                    # + dự đoán từng nước, chặn theo bản đồ, kiểm "done"
                r = run_brain(GeminiBrain(lookahead=True), sname, sc, cfg, a.max_steps, veto=True, done_check=True)
            elif bname == "gemini_v3":                    # v2 + ảnh nhìn từ trên xuống
                r = run_brain(GeminiBrain(lookahead=True, image=True), sname, sc, cfg, a.max_steps,
                              veto=True, done_check=True)
            elif bname == "local_v4":                     # v4 không gọi API: luôn lấy lựa chọn điểm cục bộ tốt nhất
                from autopark.decision.maneuvers import LocalManeuverBrain
                r = run_maneuver_brain(LocalManeuverBrain(), sname, sc, cfg, a.max_decisions, seed=seed)
            elif bname in ("gemini_v4", "gemini_v4_anh", "gemini_lai"):  # v4 / v4 + ảnh / cách lai
                from autopark.decision.maneuvers import GeminiManeuverBrain
                r = run_maneuver_brain(GeminiManeuverBrain(image=bname.endswith("anh"), hybrid=bname == "gemini_lai"),
                                       sname, sc, cfg, a.max_decisions, seed=seed)
            else:
                raise SystemExit(f"bộ não không hỗ trợ: {bname}")
            r.scenario = f"{r.scenario}#{rep + 1}" if a.repeat > 1 else r.scenario
            results.append(r)
            print(f"{r.brain:18s} {r.scenario:14s} {'ĐẠT ' if r.success else 'HỎNG'} "
                  f"lệch {r.pos_error_cm:6.1f} cm / {r.heading_error_deg:+6.1f}°  nhịp {r.steps:3d}  đổi chiều {r.cusps}  "
                  f"chặn {r.safety_blocks}  trễ TB {r.latency_mean_ms or 0:7.1f} ms  token {r.tokens}  | {r.reason}",
                  flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "results.json").write_text(json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    lines = ["| Bộ não | Kịch bản | Kết quả | Lệch cuối | Nhịp | Đổi chiều | Lớp an toàn chặn | Trễ TB (ms) | Token |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r.brain} | {r.scenario} | {'ĐẠT' if r.success else 'HỎNG'} | {r.pos_error_cm:.1f} cm / "
                     f"{r.heading_error_deg:+.1f}° | {r.steps} | {r.cusps} | {r.safety_blocks} | "
                     f"{(r.latency_mean_ms or 0):.0f} | {r.tokens} |")
    (a.out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Đã ghi", a.out)


if __name__ == "__main__":
    main()
