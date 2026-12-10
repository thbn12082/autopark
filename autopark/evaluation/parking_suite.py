"""Bộ thử tự tìm ô → lập đường → bám đường trên xe mô phỏng kích thước MN300.

Mọi kịch bản đóng băng và chấm lại bằng oracle hình học độc lập; không chọn đường bằng hình học thật của mô phỏng.
Lỗi không được đếm thành thành công. Không mở bo, không gửi lệnh chuyển động thật.

python -m autopark.evaluation.parking_suite --out runs/parking_suite_demo
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import time

from autopark.domain.types import Bounds, ParkingMode, ParkingSlot, Pose, VehicleConfig
from autopark.evaluation.collision_oracle import pose_ok
from autopark.lidar.recording import git_commit
from autopark.planning import slot_finder as sf
from autopark.simulation import slot_run
from autopark.storage.scenario_store import load_scenario, load_vehicle_config
from autopark.perception.paths import atomic_write_json
from autopark.power_throttling import apply_ecoqos_policy, ecoqos_state

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Case:
    id: str
    scenario: object
    seed: int
    kind: str
    mode: ParkingMode | None = None
    expected: str = "complete"


def rotate90(scenario):
    b = scenario.bounds
    def xy(x, y):
        return b.ymax-y, x-b.xmin
    def pose(p):
        x, y = xy(p.x, p.y)
        return Pose(x, y, p.yaw+math.pi/2)
    obstacles = []
    for o in scenario.obstacles:
        x, y = xy(o.cx, o.cy)
        obstacles.append(replace(o, cx=x, cy=y, yaw=o.yaw+math.pi/2))
    return replace(scenario, name=scenario.name + " xoay 90°",
                   bounds=Bounds(0, 0, b.ymax-b.ymin, b.xmax-b.xmin), start=pose(scenario.start),
                   goal=replace(scenario.goal, pose=pose(scenario.goal.pose)), obstacles=obstacles, slot=None)


def cases(seeds=(0, 1, 2)) -> list[Case]:
    base = [("perp", load_scenario(ROOT / "scenarios/tim_khe_vuong_goc.json"), sf.PERPENDICULAR),
            ("parallel", load_scenario(ROOT / "scenarios/tim_khe_song_song.json"), sf.PARALLEL)]
    out = []
    for name, scenario, kind in base:
        for seed in seeds:
            out.append(Case(f"{name}_seed{seed}", scenario, int(seed), kind))
        out.append(Case(f"{name}_rotated", rotate90(scenario), 0, kind))
        s = scenario.start
        out.append(Case(f"{name}_shifted", replace(scenario, start=Pose(s.x-0.08, s.y+0.04, s.yaw+math.radians(3))),
                        1, kind))
    perp = base[0][1]
    out += [Case("perp_reverse", perp, 0, sf.PERPENDICULAR, ParkingMode.REVERSE_IN),
            Case("perp_head", perp, 0, sf.PERPENDICULAR, ParkingMode.HEAD_IN)]
    obs = perp.obstacles[0]
    out.append(Case("invalid_start_in_obstacle", replace(perp, start=Pose(obs.cx, obs.cy, obs.yaw)),
                    0, sf.PERPENDICULAR, expected="refuse"))
    return out


def source_fingerprint() -> str:
    paths = [Path(__file__), ROOT / "autopark/evaluation/collision_oracle.py"]
    for folder in ("domain", "planning", "control", "geometry", "simulation", "lidar"):
        paths += list((ROOT / "autopark" / folder).glob("*.py"))
    paths += [ROOT / "autopark/perception/costmap.py", ROOT / "autopark/perception/paths.py"]
    paths += list((ROOT / "scenarios").glob("*.json")) + [ROOT / "configs/vehicle_measured.json"]
    h = hashlib.sha256()
    for p in sorted(set(paths)):
        h.update(str(p.relative_to(ROOT)).encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def evaluate(case: Case, cfg: VehicleConfig, *, time_limit=15.0, max_try=4):
    """Không dùng kết quả oracle để chọn đường: chỉ chấm sau khi thuật toán đã chọn và chạy mô phỏng."""
    start_ok = pose_ok(cfg, case.scenario.start, case.scenario.obstacles, case.scenario.bounds)
    result = slot_run.park_in_found_slot(case.scenario, cfg, map_seed=case.seed, mode=case.mode,
                                         time_limit=time_limit, max_try=max_try)
    result_data = slot_run.to_dict(result)
    states = result.rollout.states if result.rollout is not None else []
    trajectory = result.plan.trajectory if result.plan is not None else None
    oracle_bad = sum(not pose_ok(cfg, state.pose, case.scenario.obstacles, case.scenario.bounds) for state in states)
    path_bad = sum(not pose_ok(cfg, node.pose, case.scenario.obstacles, case.scenario.bounds)
                   for node in trajectory.points) if trajectory is not None else 0
    run = result.rollout.report if result.rollout is not None else None
    kind = result.candidates[result.chosen].kind if result.chosen is not None else None
    stopped = run is not None and abs(run.final_state.speed) <= 1e-3
    final_position_error = final_heading_error = None
    final_ok = False
    candidate = result.candidates[result.chosen] if result.chosen is not None else None
    slot = getattr(candidate, "slot", None)
    if (run is not None and trajectory is not None and isinstance(slot, ParkingSlot)
            and result.mode in candidate.modes):
        # Derive the target from the selected bay, independently of the trajectory
        # and run_scenario returned by the planner/executor.
        yaw = slot.yaw
        if result.mode == ParkingMode.REVERSE_IN:
            yaw += math.pi
        elif (result.mode == ParkingMode.PARALLEL
              and abs(math.atan2(math.sin(case.scenario.start.yaw - yaw),
                                 math.cos(case.scenario.start.yaw - yaw))) > math.pi / 2):
            yaw += math.pi
        back = cfg.length / 2 - cfg.rear_overhang
        goal = replace(case.scenario.goal,
                       pose=Pose(slot.cx - back * math.cos(yaw), slot.cy - back * math.sin(yaw), yaw))
        final = run.final_state.pose
        final_position_error = math.hypot(final.x-goal.pose.x, final.y-goal.pose.y)
        dyaw = final.yaw-goal.pose.yaw
        final_heading_error = abs(math.atan2(math.sin(dyaw), math.cos(dyaw)))
        final_ok = (not run.collided and final_position_error <= goal.tolerance_xy and
                    final_heading_error <= goal.tolerance_yaw and
                    pose_ok(cfg, final, case.scenario.obstacles, case.scenario.bounds))
    if case.expected == "complete":
        passed = bool(result.ok and start_ok and stopped and final_ok and states and trajectory.points and
                      not oracle_bad and not path_bad and kind == case.kind and
                      (case.mode is None or result.mode == case.mode))
    else:
        # Không phải PASS nếu đã gửi quỹ đạo/rollout vào đầu bài có xuất phát không hợp lệ.
        passed = not start_ok and result.plan is None and result.rollout is None
    return result, {"id": case.id, "seed": case.seed, "expected": case.expected, "expected_kind": case.kind,
                    "expected_mode": case.mode.value if case.mode is not None else None, "verdict": "PASS" if passed else "FAIL",
                    "start_ok": start_ok, "chosen_kind": kind, "oracle_samples": len(states), "oracle_bad": oracle_bad,
                    "planned_samples": len(trajectory.points) if trajectory is not None else 0,
                    "planned_bad": path_bad, "stopped": stopped, "oracle_goal_ok": final_ok,
                    "oracle_goal_translation_m": final_position_error,
                    "oracle_goal_heading_deg": math.degrees(final_heading_error) if final_heading_error is not None else None,
                    **result_data}


def run_suite(out: Path, *, seeds=(0, 1, 2), selected=None, time_limit=15.0, max_try=4, progress=print):
    from autopark.image_io import imwrite
    out = Path(out)
    if out.exists():
        raise ValueError(f"Không ghi đè thư mục {out}")
    chosen = cases(seeds)
    if selected:
        unknown = set(selected) - {c.id for c in chosen}
        if unknown:
            raise ValueError(f"Không có case {sorted(unknown)}")
        chosen = [c for c in chosen if c.id in selected]
    cfg = load_vehicle_config(ROOT / "configs/vehicle_measured.json")
    fingerprint = source_fingerprint()
    out.mkdir(parents=True)
    rows = []
    for c in chosen:
        start = time.perf_counter()
        folder = out / c.id
        folder.mkdir()
        atomic_write_json(folder / "scenario.json", c.scenario.to_dict())
        try:
            result, row = evaluate(c, cfg, time_limit=time_limit, max_try=max_try)
            imwrite(folder / "parking.png", slot_run.render_run(result, cfg, c.scenario.start))
        except Exception as exc:
            row = {"id": c.id, "seed": c.seed, "expected": c.expected, "verdict": "FAIL", "error": str(exc)}
        row["elapsed_s"] = time.perf_counter() - start
        atomic_write_json(folder / "result.json", row)
        rows.append(row)
        progress(f"{c.id}: {row['verdict']} · {row.get('summary', row.get('error', ''))} · {row['elapsed_s']:.1f}s", flush=True)
    summary = {"kind": "auto_parking_simulation", "vehicle": cfg.to_dict(), "git_commit": git_commit(),
               "ecoqos": ecoqos_state(),
               "source_sha256": fingerprint, "source_unchanged": source_fingerprint() == fingerprint,
               "time_limit_s": time_limit, "max_try": max_try, "total": len(rows),
               "passed": sum(r["verdict"] == "PASS" for r in rows),
               "failed": sum(r["verdict"] == "FAIL" for r in rows),
               "results": rows, "note": "Mô phỏng và kiểm hình học tại mẫu; chưa phải nghiệm thu xe thật."}
    atomic_write_json(out / "summary.json", summary)
    return summary


def main(argv=None):
    apply_ecoqos_policy("evaluation.parking_suite")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--seeds", default="0,1,2")
    p.add_argument("--case", action="append")
    p.add_argument("--time-limit", type=float, default=15.0)
    p.add_argument("--max-try", type=int, default=4)
    p.add_argument("--list", action="store_true")
    a = p.parse_args(argv)
    seeds = tuple(int(x) for x in a.seeds.split(","))
    if a.list:
        for c in cases(seeds):
            print(c.id)
        return 0
    out = a.out or ROOT / "runs" / ("parking_suite_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    summary = run_suite(out, seeds=seeds, selected=a.case, time_limit=a.time_limit, max_try=a.max_try)
    print(json.dumps({"out": str(out), "passed": summary["passed"], "total": summary["total"],
                      "source_unchanged": summary["source_unchanged"]}, ensure_ascii=False))
    return 0 if summary["failed"] == 0 and summary["source_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
