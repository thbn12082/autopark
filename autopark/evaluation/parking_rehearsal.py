"""Chạy bộ đỗ ngoại tuyến trên các vòng quét đã ghi. Chỉ dựng Session mô phỏng."""
import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import time

from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
from autopark.application.session import Session
from autopark.domain.types import Obstacle, ParkingGoal, ParkingSlot, ParkingMode, Pose
from autopark.evaluation.collision_oracle import pose_ok, vehicle_rectangle
from autopark.evaluation.parking_metrics import export_results, measure
from autopark.planning.types import PlannerParams
from autopark.storage.scenario_store import load_vehicle_config


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "scenarios" / "recorded_c1"

@dataclass(frozen=True)
class Bay:
    name: str
    x: float
    y: float
    angle: float
    length: float
    width: float
    end_walls: bool = False
    reverse_entry: bool = False

BAYS = (
    Bay("song_song", -.36, .26, 0, .60, .23, True),
    Bay("vuong_goc", .26, .50, 90, .45, .30),
    Bay("cheo", -.42, .26, -45, .48, .28),
    Bay("hep", .45, .02, 0, .42, .21),
    Bay("lui_vao_o", -.55, -.025, 180, .42, .23, reverse_entry=True),
    Bay("qua_hep", .45, .02, 0, .42, .14),
)

def marked_bay(scenario, vehicle, bay):
    """Đích và hai biên ô giả nằm trong hệ xe của bản ghi C1."""
    start = scenario.start
    yaw = start.yaw + math.radians(bay.angle)
    center = Pose(*start.to_world(bay.x, bay.y), yaw)
    slot = ParkingSlot(center.x, center.y, yaw, bay.length, bay.width)
    mode = ParkingMode.PARALLEL if bay.end_walls else ParkingMode.HEAD_IN
    if bay.reverse_entry:
        mode = ParkingMode.REVERSE_IN
    goal = ParkingGoal(slot.goal_pose(vehicle, mode, start.yaw))
    obstacles = list(scenario.obstacles)
    for side in (-1, 1):
        thickness = .04
        if bay.end_walls:
            dx, dy = side * (bay.length + thickness) / 2, 0.
            length, width = thickness, bay.width
        else:
            dx, dy = 0., side * (bay.width + thickness) / 2
            length, width = bay.length, thickness
        obstacles.append(Obstacle(f"bien_o_{side}", *center.to_world(dx, dy), length, width, yaw))
    return replace(scenario, goal=goal, obstacles=obstacles, name=bay.name), slot


def inside_bay(pose, slot, cfg):
    center = Pose(slot.cx, slot.cy, slot.yaw)
    corners = [center.to_body(p.real, p.imag) for p in vehicle_rectangle(cfg, pose)]
    return all(abs(x) <= slot.length / 2 and abs(y) <= slot.width / 2 for x, y in corners)


def run_case(real, base_scenario, cfg, bay, expected, budget):
    scenario, slot = marked_bay(base_scenario, cfg, bay)
    session = Session(scenario, cfg, PlannerParams(time_limit=budget))
    row = dict(case=bay.name, expected=expected, slot=slot.to_dict(), goal=scenario.goal.to_dict(),
               overlay=[o.to_dict() for o in scenario.obstacles[-2:]], planned_changes=None,
               collision=None, inside_bay=None, parked=False, trace=[])
    states = []
    try:
        start_time = time.perf_counter()
        result = session.plan_sync()
        row.update(status=result.status, reason=result.message,
                   planning_seconds=round(time.perf_counter()-start_time, 3))
        if result.ok:
            row["planned_changes"] = session.trajectory.n_cusps
            preview = session.begin_preview()
            report = preview.report
            states = list(preview.states)
            if not states or states[-1].t < report.final_state.t:
                states.append(report.final_state)
            # Loại hộp xa bằng khoảng bao toàn bộ trace trước khi kiểm SAT ở mỗi mẫu.
            reach = cfg.length + cfg.width
            xs = [s.pose.x for s in states]
            ys = [s.pose.y for s in states]
            xmin, xmax = min(xs)-reach, max(xs)+reach
            ymin, ymax = min(ys)-reach, max(ys)+reach
            near = []
            for o in scenario.obstacles:
                rad = math.hypot(o.width, o.height)/2
                if xmin-rad <= o.cx <= xmax+rad and ymin-rad <= o.cy <= ymax+rad:
                    near.append(o)
            collision = report.collided or any(not pose_ok(cfg, s.pose, near, real.bounds) for s in states)
            inside = inside_bay(report.final_state.pose, slot, cfg)
            row.update(status="COMPLETED" if report.completed else "STOPPED", reason=report.describe(),
                       collision=collision, inside_bay=inside)
            row["trace"] = [[s.t, s.pose.x, s.pose.y, s.pose.yaw, s.speed] for s in states]
        metrics = measure(states, scenario.goal)
        row["metrics"] = asdict(metrics)
        row["parked"] = bool(states and row["status"] == "COMPLETED" and row["inside_bay"]
                             and not row["collision"] and abs(states[-1].speed) < .001
                             and metrics.position_error_m <= scenario.goal.tolerance_xy
                             and math.radians(metrics.heading_error_deg) <= scenario.goal.tolerance_yaw)
        if bay.reverse_entry and row["parked"]:
            row["parked"] = any(s.speed < -.005 for s in states) and not any(s.speed > .005 for s in states)
        row["goal_body_clear"] = pose_ok(cfg, scenario.goal.pose, scenario.obstacles, real.bounds)
        row["met_expectation"] = (row["parked"] if expected == "park"
                                  else row["status"] == "GOAL_INVALID" and not row["goal_body_clear"])
        return row
    finally:
        session.close()


def run_suite(out, budget=10.):
    manifest = json.loads((DATA/"cases.json").read_text(encoding="utf-8"))
    cfg = load_vehicle_config(ROOT/"configs/vehicle_measured.json")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for spec in manifest:
        path = DATA / spec["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != spec["sha256"]:
            raise ValueError(f"Bản ghi đã thay đổi: {path.name}")
        real = build_real_map([path])
        scenario = scenario_from_map(real, cfg)
        for bay in BAYS:
            if bay.name not in spec["cases"]:
                continue
            row = run_case(real, scenario, cfg, bay, spec["cases"][bay.name], budget)
            trace = row.pop("trace")
            row.update(map=path.name, source_sha256=spec["sha256"], start=real.start.to_dict())
            trace_name = f"{path.stem}_{bay.name}.json"
            (out/trace_name).write_text(json.dumps(trace, allow_nan=False), encoding="utf-8")
            row["trace_t_x_y_yaw_speed"] = trace_name
            rows.append(row)
            print(path.stem, bay.name, row["status"], row["parked"], flush=True)
    return export_results(rows, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = run_suite(args.out)
    print(summary)
    raise SystemExit(0 if summary["expectations_met"] == summary["requested"] else 1)
