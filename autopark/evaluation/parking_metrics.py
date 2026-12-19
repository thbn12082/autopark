"""Chấm một lần đỗ từ các mẫu trạng thái có dấu thời gian, đơn vị SI."""
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path

from autopark.domain.types import ParkingGoal, Pose, VehicleState


@dataclass(frozen=True)
class ParkingMetrics:
    sample_count: int
    seconds: float | None = None
    distance_m: float | None = None
    reverse_m: float | None = None
    changes: int | None = None
    position_error_m: float | None = None
    heading_error_deg: float | None = None


def measure(states: list[VehicleState], goal: ParkingGoal) -> ParkingMetrics:
    """Đếm đổi chiều theo tốc độ quan sát; bỏ nhiễu tốc độ dưới 5 mm/s."""
    if not states:
        return ParkingMetrics(0)
    if any(not s.usable() or s.source_id != states[0].source_id for s in states):
        raise ValueError("Mẫu trạng thái thiếu hoặc khác nguồn")
    if any(b.t <= a.t for a, b in zip(states, states[1:])):
        raise ValueError("Đồng hồ mẫu phải tăng")
    distance = reverse = 0.
    previous = switches = 0
    last = states[0]
    for current in states:
        step = current.pose.distance_to(last.pose)
        distance += step
        if current.speed + last.speed < 0:
            reverse += step
        if abs(current.speed) > .005:
            sign = 1 if current.speed > 0 else -1
            switches += int(previous != 0 and sign != previous)
            previous = sign
        last = current
    return ParkingMetrics(len(states), last.t - states[0].t, distance, reverse, switches,
                          last.pose.distance_to(goal.pose),
                          abs(math.degrees(last.pose.heading_error_to(goal.pose))))



def measure_straight(start, samples, feedback):
    """Độ dời trục sau khi chạy thẳng, thời điểm lăn và quãng trôi theo C1."""
    valid = [(r["t_io_scan"], start.to_body(r["vehicle_x"], r["vehicle_y"])[0]) for r in samples
             if r.get("decision") == "OK" and r.get("phase") == "run"
             and all(isinstance(r.get(k), (int, float)) and math.isfinite(r[k])
                     for k in ("t_io_scan", "vehicle_x", "vehicle_y"))]
    powered = [r for r in feedback if r["effort"] != 0]
    if not valid or not powered:
        return None
    first, last = powered[0], powered[-1]
    direction = 1 if first["effort"] > 0 else -1
    if any(r["effort"] * direction < 0 for r in powered):
        return None
    # Vượt vùng nhiễu đứng yên 6 mm ở hai vòng khác nhau mới coi là bắt đầu lăn.
    start_t = next((t for (t, x), (u, y) in zip(valid, valid[1:])
                    if first["t_io"] <= t < u <= t + .25 and min(x*direction, y*direction) > .006), None)
    cutoff = next((r["t_io"] for r in feedback if r["t_io"] > last["t_io"] and r["effort"] == 0), None)
    result = dict(displacement_m=valid[-1][1], launch_delay_s=None, effort_at_motion=None, coast_m=None)
    if start_t is not None:
        near = max((r for r in feedback if r["t_io"] <= start_t), key=lambda r: r["t_io"])
        result.update(launch_delay_s=start_t-first["t_io"], effort_at_motion=near["effort"])
    if cutoff is None or start_t is None or cutoff < start_t:
        return result
    # Nội suy tại lúc bo báo ga 0, không ngoại suy khi mất định vị hoặc thiếu mốc dừng.
    rest = [x for t, x in valid if t >= cutoff and valid[-1][0]-t <= .45]
    if len(rest) < 3 or max(rest)-min(rest) > .006 or valid[-1][0]-cutoff < .4:
        return result
    for (t, x), (u, y) in zip(valid, valid[1:]):
        if t <= cutoff <= u and 0 < u-t <= .25:
            result["coast_m"] = direction * (valid[-1][1] - (x + (y-x)*(cutoff-t)/(u-t)))
            break
    return result


def measure_tracking(rows, goal):
    """Chấm cửa sổ phản hồi của bộ bám C1, từ mẫu TRACK đầu đến mẫu TRACK cuối."""
    samples = []
    for row in rows:
        if row["kind"] != "TRACK":
            continue
        pose = Pose(float(row["obs_x"]), float(row["obs_y"]), math.radians(float(row["obs_yaw_deg"])))
        sample = VehicleState(pose, float(row["obs_speed_mps"]), math.radians(float(row["obs_steer_deg"])),
                              float(row["t_session"]), source_id=row["pose_source"])
        samples.append(sample)
    return measure(samples, goal)


def measure_c1_path(reference, commands, trace, localization):
    """So vị trí C1 gốc với tiếp tuyến của đường đã chọn, mỗi vòng dùng đúng một lần."""
    by_seq = {row["seq"]: row.get("sample_t_io") for row in trace}
    poses = {row["t_io_scan"]: row for row in localization
             if row.get("phase") == "run" and row.get("decision") == "OK"
             and all(isinstance(row.get(k), (int, float)) and math.isfinite(row[k])
                     for k in ("t_io_scan", "vehicle_x", "vehicle_y", "vehicle_yaw_deg"))}
    samples = []
    seen = set()
    for cmd in commands:
        if cmd.get("kind") != "TRACK" or not cmd.get("sent") or cmd.get("pose_simulated") != 0:
            continue
        stamp = by_seq.get(cmd.get("seq"))
        pose = poses.get(stamp)
        i = cmd.get("index")
        if pose is None or stamp in seen or not isinstance(i, int) or not 0 <= i < len(reference):
            continue
        point = reference[i]
        if point["segment"] != cmd.get("segment"):
            continue
        # C1 chậm hơn bộ bám. Tìm hình chiếu gần chỉ số đang theo,
        # không lấy nhầm nhánh đi qua cùng vị trí ở chiều ngược lại.
        x, y = pose["vehicle_x"], pose["vehicle_y"]
        best = None
        for j in range(max(0, i-8), min(len(reference)-1, i+3)):
            a, b = reference[j], reference[j+1]
            if a["segment"] != point["segment"] or b["segment"] != point["segment"]:
                continue
            dx, dy = b["x_m"]-a["x_m"], b["y_m"]-a["y_m"]
            length2 = dx*dx + dy*dy
            if length2 <= 1e-12:
                continue
            u, v = x-a["x_m"], y-a["y_m"]
            t = min(1., max(0., (u*dx + v*dy)/length2))
            gap = math.hypot(u-t*dx, v-t*dy)
            if best is not None and gap >= best[0]:
                continue
            angle = a["yaw_rad"] + t * math.remainder(b["yaw_rad"] - a["yaw_rad"], math.tau)
            lateral = -(u-t*dx)*math.sin(angle) + (v-t*dy)*math.cos(angle)
            heading = math.remainder(pose["vehicle_yaw_deg"] - math.degrees(angle), 360.)
            best = (gap, lateral, heading, a["s_m"] + t*(b["s_m"]-a["s_m"]))
        if best is not None:
            seen.add(stamp)
            samples.append(dict(t_io_scan=stamp, segment=point["segment"], direction=point["direction"],
                                gap_m=best[0], lateral_m=best[1], heading_deg=best[2], s_m=best[3]))
    if not samples:
        return None
    return dict(samples=samples, sample_count=len(samples),
                max_abs_lateral_m=max(abs(z["lateral_m"]) for z in samples),
                max_abs_heading_deg=max(abs(z["heading_deg"]) for z in samples),
                rms_lateral_m=math.sqrt(sum(z["lateral_m"]**2 for z in samples)/len(samples)))


def export_results(rows, directory: Path):
    """Lưu từng ca, kể cả lỗi lập đường, và tỷ lệ hoàn thành trên toàn bộ yêu cầu."""
    rows = list(rows)
    completed = sum(r["parked"] for r in rows)
    summary = {"requested": len(rows), "parked": completed,
               "fraction_parked": completed / len(rows) if rows else None,
               "expectations_met": sum(r["met_expectation"] for r in rows)}
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(json.dumps(
        {"source": "simulation_on_recorded_C1", "summary": summary, "cases": rows},
        ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    fields = ["map", "case", "status", "expected", "parked", "met_expectation",
              "planning_seconds", "planned_changes", *ParkingMetrics.__dataclass_fields__]
    with (directory / "results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, **row["metrics"]})
    return summary
