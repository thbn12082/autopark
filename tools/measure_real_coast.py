"""Ước lượng quãng trôi từ lệnh ga 0, phản hồi ESP32 và tư thế C1 đã ghi."""
import argparse
from collections import defaultdict
from itertools import pairwise
import json
from math import hypot, isfinite
from pathlib import Path
from statistics import median


def measured_stops(d):
    ack = d.get("disarm_evidence") or {}
    end = d.get("final_estimate") or {}
    if not (d.get("esp32_via_pi") and d.get("firmware") == "1.13" and d.get("vehicle_key")
            and d.get("transport") in ("Serial", "SshSerialPort") and d.get("motor_feedback")
            and d.get("outcome") == "COMPLETED" and end.get("within_goal_and_stopped")
            and d.get("disarm_ack") and d.get("neutral_confirmed") and ack.get("ack")
            and ack.get("board_state") == "DISARMED" and ack.get("effort") == ack.get("fault") == 0
            and 0 < ack.get("ack_t", 0) < ack.get("telemetry_t", 0) <= ack.get("deadline", 0)):
        return
    frames = d["motor_feedback"]
    cmds = [c for c in d["commands"] if c.get("sent")]
    if any(c.get("pose_simulated") != 0 or c.get("mode") != "VEHICLE_IO" for c in cmds):
        return
    scans = [p for p in d["localization"] if isinstance(p.get("t_io_scan"), (int, float))]
    trace = {x["seq"]: x for x in d["control_trace"]}
    for i, c in enumerate(cmds):
        if not i or c["kind"] != "TRACK" or c["phase"] != "STOP_AT_CUSP" or c["target_speed_mps"]:
            continue
        before = cmds[i-1]
        if not before["target_speed_mps"] or before["seq"] not in trace or c["seq"] not in trace:
            continue
        v = c["obs_speed_mps"]
        if not .02 < abs(v) <= .24 or v*before["target_speed_mps"] <= 0.:
            continue
        t = trace[c["seq"]]["send_t_io"]
        # Chỉ nhận đoạn ga 0 liên tục đến khi đủ bốn mẫu C1 gần như đứng yên.
        until = next((row["t_io"] for row in cmds[i+1:] if row["target_speed_mps"]), float("inf"))
        loc = [p for p in scans if t-.15 <= p["t_io_scan"] < min(t+1.5, until)]
        anchor = [p for p in loc if p["t_io_scan"] <= t]
        if not anchor:
            continue
        points = [anchor[-1]]
        for p in loc:
            if p["t_io_scan"] <= t:
                continue
            points.append(p)
            if len(points) >= 5 and max(dist(a, b) for a in points[-4:] for b in points[-4:]) <= .006:
                break
        else:
            continue
        if any(p["decision"] != "OK" or p["dropped_before"] or
               not all(isfinite(p[k]) for k in ("vehicle_x","vehicle_y")) for p in points):
            continue
        if any(not 0 < b["t_io_scan"]-a["t_io_scan"] <= .15 for a,b in pairwise(points)):
            continue
        actual = [x for x in frames if t-.12 <= x["t_io"] <= points[-1]["t_io_scan"]]
        pre = [x for x in actual if x["t_io"] < t]
        zeros = {row["seq"] for row in cmds[i:] if row["t_io"] < until and not row["target_speed_mps"]}
        echo = [x for x in actual if x["last_cmd_seq"] in zeros and x["effort"] == 0.]
        if not pre or not echo or pre[-1]["effort"]*v <= 0. or not 0 <= echo[0]["t_io"]-t <= .15:
            continue
        if (any(x["fault"] != "NONE" or x["effort"]*v < 0. or
                x["t_io"] >= echo[0]["t_io"] and x["effort"] for x in actual)
                or actual[-1]["t_io"] < points[-1]["t_io_scan"]-.065
                or any(not 0 < b["t_io"]-a["t_io"] <= .065 for a,b in pairwise(actual))):
            continue
        yield dict(seq=c["seq"], speed_mps=round(v,5), steer_deg=round(c["obs_steer_deg"],2),
                   applied_pct=round(400*abs(pre[-1]["effort"]),2),
                   zero_ms=round((echo[0]["t_io"]-t)*1000,2),
                   travel_m=round(sum(dist(a,b) for a,b in pairwise(points)),5),
                   scans=len(points))


def dist(a,b):
    return hypot(a["vehicle_x"]-b["vehicle_x"],a["vehicle_y"]-b["vehicle_y"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folders", nargs="+", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    grouped = defaultdict(list)
    seen = set()
    for root in args.folders:
        for f in sorted(root.glob("20??????_??????_????????.json")):
            if f.name in seen or not f.stat().st_size:
                continue
            data = json.loads(f.read_text("utf8"))
            seen.add(f.name)
            for stop in measured_stops(data):
                grouped[data["vehicle_key"]].append(dict(file=f.name, **stop))
    for group in grouped.values():
        for direction in (1,-1):
            subset = [x for x in group if x["speed_mps"]*direction > 0.]
            if subset:
                travel = [x["travel_m"] for x in subset]
                print(direction, len(subset), "median/max m",round(median(travel),4),max(travel),
                      "highest effort %",max(x["applied_pct"] for x in subset))
    args.out.write_text(json.dumps(dict(vehicles=grouped, measured_only=True,
        note="Độ dài đa tuyến C1 từ vòng trước ga 0, có nhiễu và độ trễ. Không ngoại suy sang ga cao hơn."),
        ensure_ascii=False,indent=2)+"\n","utf8")


if __name__ == "__main__":
    main()
