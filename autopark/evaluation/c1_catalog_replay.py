"""Đối chiếu 34 tình huống của giao diện trên bản đồ dựng từ các vòng C1 đã ghi."""
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
import json
import math

from autopark.application.c1_cases import resolve_case
from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
from autopark.application.scenario_catalog import MEASURED_VEHICLE, entries
from autopark.application.session import Session
from autopark.application.slot_search import search
from autopark.domain.types import Pose
from autopark.evaluation.parking_rehearsal import inside_bay
from autopark.evaluation.collision_oracle import pose_ok
from autopark.geometry.footprint import check_motion, check_pose
from autopark.planning.types import PlannerParams
from autopark.storage.scenario_store import load_vehicle_config


def evaluate(entry, real, base, cfg, slots, budget, *, truth=None):
    choice = resolve_case(entry, real, base, cfg, slots)
    row = dict(key=entry.key, title=entry.title, status="NO_SLOT", detail=choice.message)
    if choice.diagnostic:
        row["status"] = "REFUSED" if choice.message.startswith("Từ chối") else "NO_EVIDENCE"
        return row
    if choice.slot_index is None and choice.offset is None:
        return row
    slot = None
    if choice.slot_index is not None:
        candidate = slots[choice.slot_index]
        slot = candidate.slot
        goal = candidate.goal_pose(cfg, choice.mode, base.start.yaw)
    else:
        offset = choice.offset
        goal = Pose(*base.start.to_world(offset.x, offset.y), base.start.yaw + offset.yaw)
    scene = replace(base, goal=replace(base.goal, pose=goal))
    session = Session(scene, cfg, PlannerParams(time_limit=budget))
    try:
        session.set_case_requirements(choice.intent, choice.template, slot)
        result = session.plan_sync()
        row.update(status=result.status, detail=result.message)
        if result.ok:
            preview = session.begin_preview()
            report = preview.report
            end = report.final_state.pose
            directions = []
            for state in preview.states:
                if abs(state.speed) > .001:
                    direction = 1 if state.speed > 0 else -1
                    if not directions or directions[-1] != direction:
                        directions.append(direction)
            planned = [result.trajectory.points[a].direction for a, _ in result.trajectory.segments]
            row.update(heading_error_deg=round(math.degrees(abs(report.heading_error)), 2),
                       driven_legs=directions, planned_legs=planned, stage="preview",
                       position_error_cm=round(report.position_error * 100, 2),
                       changes=result.trajectory.n_cusps, final_direction=result.trajectory.points[-1].direction,
                       inside_slot=inside_bay(end, slot, cfg) if slot else None)
            good = (report.completed and not report.collided and row["inside_slot"] is not False
                    and check_pose(cfg, end, scene.obstacles, scene.bounds).ok)
            if truth is not None:
                poses = [state.pose for state in preview.states] + [end]
                row["fixture_clear"] = (
                    all(pose_ok(cfg, pose, truth.obstacles, truth.bounds) for pose in poses)
                    and all(check_motion(cfg, a, b, truth.obstacles, truth.bounds).ok
                            for a, b in zip(poses, poses[1:])))
                good = good and row["fixture_clear"]
            row["status"] = "COMPLETED" if good and directions == planned else "TRACKING_FAILED"
    finally:
        session.close()
    return row


def replay(path, budget=8.0):
    cfg = load_vehicle_config(MEASURED_VEHICLE)
    real = build_real_map([path], vehicle=cfg)
    base = scenario_from_map(real, cfg)
    slots = search(base, cfg, real_map=real)
    return [evaluate(entry, real, base, cfg, slots, budget) for entry in entries()]


def synthetic_cases(budget, *, classroom=False):
    """Phát tia qua từng sa bàn gốc; đầu vào bộ lập đường chỉ là lưới đã quét."""
    from autopark.application.lidar_real_parking import RealLidarMap
    from autopark.planning.slot_finder import sim_map
    from autopark.application.c1_cases import SLOT_MODES
    rows = []
    for entry in entries():
        fixture = entry.build()
        cfg = load_vehicle_config(MEASURED_VEHICLE)
        coords = None
        if classroom:
            from autopark.evaluation.classroom_layout import classroom_map
            real, coords = classroom_map(entry, fixture.scenario)
        else:
            states, grid = sim_map(fixture.scenario)
            real = RealLidarMap(states, grid, fixture.scenario.start, ["synthetic"])
            fine = real.detail_grid()
            if fine is not None:
                detail, _ = sim_map(fixture.scenario, grid=fine)
                real.set_planning_detail(detail)
        base = scenario_from_map(real, cfg)
        slots = search(base, cfg, real_map=real) if entry.key in SLOT_MODES else []
        row = evaluate(entry, real, base, cfg, slots, budget,
                       truth=None if classroom else fixture.scenario)
        if coords is not None:
            row["boxes_xy_from_start_m"] = coords
        rows.append(row)
        print(entry.key, row["status"], flush=True)
    return rows


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    inputs = cli.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--recording", type=Path)
    inputs.add_argument("--synthetic", action="store_true")
    inputs.add_argument("--classroom", action="store_true")
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--budget", type=float, default=8.0)
    args = cli.parse_args()
    if args.recording:
        source, rows = args.recording.name, replay(args.recording, args.budget)
    else:
        source = "synthetic_two_boxes" if args.classroom else "synthetic_multiview"
        rows = synthetic_cases(args.budget, classroom=args.classroom)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dict(source=source, budget_s=args.budget, cases=rows), ensure_ascii=False, indent=2)
                        + "\n", encoding="utf-8")

