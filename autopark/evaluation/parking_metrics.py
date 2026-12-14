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
