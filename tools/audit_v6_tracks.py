"""Đối chiếu lái và quỹ đạo C1 trên log xe thật, không phát lệnh."""
import argparse
import json
import math
from bisect import bisect_left, bisect_right
from pathlib import Path

from autopark.evaluation.parking_metrics import measure_c1_path
from tools.compare_real_throttle import field_evidence, real_trial


def finite(*values):
    return all(type(v) in (int, float) and math.isfinite(v) for v in values)


def scan_time(times, stamp):
    if not finite(stamp):
        return None
    i = bisect_left(times, stamp)
    if i < len(times) and times[i] == stamp:
        return stamp
    # Sai số ghép đồng hồ của log cũ, chỉ nhận khi có đúng một vòng.
    lo = bisect_left(times, stamp - .000002)
    hi = bisect_right(times, stamp + .000002)
    return times[lo] if hi == lo + 1 else None


def degrees(value):
    return round(math.degrees(value), 4) if finite(value) else None


def error(x, y, yaw, tx, ty, target_yaw):
    if not finite(x, y, yaw, tx, ty, target_yaw):
        return None
    return dict(distance_mm=round(1000 * math.hypot(x - tx, y - ty), 3),
                heading_deg=round(math.remainder(yaw - target_yaw, 360.), 4))


def final_error(estimate, goal):
    if not isinstance(estimate, dict) or not isinstance(goal, dict):
        return None
    estimate = estimate.get("pose", estimate)
    if not isinstance(estimate, dict):
        return None
    return error(estimate.get("x", estimate.get("x_m")),
                 estimate.get("y", estimate.get("y_m")),
                 estimate.get("yaw_deg", degrees(estimate.get("yaw_rad"))),
                 goal.get("x"), goal.get("y"), goal.get("yaw_deg"))


def audit(data):
    path, directions = data["reference_path"], data["leg_directions"]
    ends = {p["segment"]: p for p in path}
    if not directions or set(ends) != set(range(len(directions))):
        raise ValueError("Thiếu đường tham chiếu theo chặng")
    scans = {p["t_io_scan"]: p for p in data["localization"]
             if p.get("phase") == "run" and p.get("decision") == "OK"
             and finite(p.get("t_io_scan"), p.get("vehicle_x"), p.get("vehicle_y"),
                        p.get("vehicle_yaw_deg"))}
    times = sorted(scans)
    commands = {c["seq"]: c for c in data["commands"]
                if c.get("sent") and c.get("kind") == "TRACK"}
    selected, trace, last = {}, [], {}
    previous = -1
    for t in data["control_trace"]:
        c = commands.get(t["seq"])
        if c is None or t.get("kind") == "C1_WAIT":
            continue
        k, i = c.get("segment"), c.get("index")
        # Tại nhịp đổi chiều, tracker tăng số chặng để chuẩn bị lệnh sau.
        # Chỉ số điểm và tư thế dừng vẫn thuộc chặng vừa kết thúc.
        if (c.get("phase") == "STOP_AT_CUSP" and type(k) is int and k in ends
                and k == previous + 1 and previous in ends and type(i) is int
                and 0 <= i < len(path) and path[i]["segment"] == previous
                and directions[k] == -directions[previous]
                and c.get("target_speed_mps") == c.get("obs_speed_mps") == t.get("fraction") == 0):
            k = previous
            c = dict(c, segment=k)
        if (type(k) is not int or k not in ends or k < previous or type(i) is not int
                or not 0 <= i < len(path) or path[i]["segment"] != k
                or path[i]["direction"] != directions[k]):
            raise ValueError(f"Sai chặng hoặc chỉ số tại lệnh {c['seq']}")
        previous = k
        stamp = scan_time(times, t.get("sample_t_io"))
        last[k] = (stamp, c.get("obs_speed_mps"))
        if stamp is None or stamp in selected:
            continue
        if selected and stamp < next(reversed(selected)):
            raise ValueError("Mẫu C1 đảo thời gian")
        selected[stamp] = c
        trace.append(dict(seq=c["seq"], sample_t_io=stamp))

    # Hình chiếu cục bộ quanh chỉ số lệnh, không tìm gần nhất trên toàn đường.
    measured = measure_c1_path(path, selected.values(), trace, scans.values())
    groups = [[] for _ in directions]
    for z in measured["samples"] if measured else ():
        groups[z["segment"]].append(z)
    legs = []
    for k, direction in enumerate(directions):
        rows = groups[k]
        samples = []
        for z in rows:
            stamp = z["t_io_scan"]
            c = selected[stamp]
            samples.append([stamp, round(z["s_m"], 5), round(1000*z["lateral_m"], 3),
                            round(z["heading_deg"], 4), round(scans[stamp]["vehicle_yaw_deg"], 4),
                            degrees(path[c["index"]].get("steer_rad")),
                            degrees(c.get("target_steer_rad")), c.get("obs_steer_deg")])
        leg = dict(segment=k, direction=direction, sample_count=len(rows), samples=samples,
                   max_abs_lateral_mm=max((abs(r[2]) for r in samples), default=None),
                   max_abs_heading_deg=max((abs(r[3]) for r in samples), default=None))
        if k + 1 < len(directions) and directions[k + 1] != direction:
            # Đo vòng cuối trước đổi chiều, không chọn vòng đẹp nhất hay suy ra đã dừng.
            leg["node"] = None
            stamp, speed = last.get(k, (None, None))
            if rows and groups[k + 1] and stamp == rows[-1]["t_io_scan"]:
                p, end = scans[stamp], ends[k]
                gap = error(p["vehicle_x"], p["vehicle_y"], p["vehicle_yaw_deg"],
                            end["x_m"], end["y_m"], math.degrees(end["yaw_rad"]))
                if gap is not None:
                    leg["node"] = dict(t_io_scan=stamp, obs_speed_mps=speed, **gap)
        legs.append(leg)
    evidence = field_evidence(data)
    estimate = evidence["final_estimate"]
    receipt = data.get("disarm_evidence") or {}
    verified = evidence["stop_verified"] and finite(receipt.get("ack_t"), receipt.get("telemetry_t"))
    return dict(policy=evidence["policy"], logged_outcome=evidence["outcome"],
                waits=evidence["waits"], faults=evidence["faults"], stop_verified=verified,
                final_estimate=estimate, final_error=final_error(estimate, data.get("goal")),
                columns=["t_io_scan", "s_m", "lateral_mm", "heading_deg", "yaw_deg",
                         "index_steer_deg", "target_steer_deg", "echo_steer_deg"], legs=legs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    reports = {}
    for path in sorted(args.folder.glob("20??????_??????_????????.json")):
        try:
            reports[path.name] = audit(real_trial(path))
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
            reports[path.name] = dict(error=str(exc))
    if not reports:
        raise SystemExit("Không tìm thấy log xe")
    text = json.dumps(reports, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf8")
    else:
        print(text)
    if any("error" in r for r in reports.values()):
        raise SystemExit("Có nhật ký không đủ bằng chứng hoặc sai thứ tự chặng")


if __name__ == "__main__":
    main()
