"""Chấm chuỗi START lùi vuông góc từ các bản ghi độc lập của dịch vụ Pi."""
import argparse
import math
import json
from pathlib import Path

from tools.compare_real_throttle import field_evidence, real_trial


def score_trial(d):
    """Chấm đúng một START đã qua real_trial, thiếu chứng cứ thì không công nhận."""
    r = dict(passed=False, status="insufficient_evidence", legs=[])
    def n(v):
        if type(v) not in (int, float) or not math.isfinite(v): raise ValueError
        return v
    def wrap(v): return math.remainder(v, 360.)
    try:
        g, ds = d["goal"], d["leg_directions"]
        target = wrap(n(g["yaw_deg"]) - n(d["start_pose"]["yaw_deg"]))
        r["target_turn_deg"] = target
        if abs(abs(target)-90.) > 1.:
            return dict(r, maneuver="parallel_candidate" if min(abs(target), 180-abs(target)) <= 5 else "oblique_candidate")
        if ds[-1] != -1 or d.get("reverse_trial") or d.get("calibration_course"): return dict(r, maneuver="other")
        a, path = field_evidence(d), d["reference_path"]
        r.update(maneuver="reverse_90", outcome=a["outcome"], stop_verified=a["stop_verified"])
        if not a["command_audited"] or a["faults"] or a["warnings"]:
            return r
        if a["outcome"] != "COMPLETED" or not a["stop_verified"] or d.get("replanned"):
            return dict(r, status="incomplete")
        if d.get("pi_link",{}).get("cancelled") or d.get("pi_link",{}).get("closed"):
            return dict(r, status="connection_lost")
        paths = [[p for p in path if p["segment"] == i] for i in range(len(ds))]
        if [p for ps in paths for p in ps] != path: return r
        scans = [p for p in d["localization"] if p.get("decision") == "OK"]
        cmds = [c for c in d["commands"] if c["sent"] and c["kind"] in ("TRACK", "C1_WAIT")]
        fb = {}
        for f in d["motor_feedback"]:
            if f["state"] == "RUNNING": fb.setdefault(f["last_cmd_seq"], []).append((n(f["t_io"]), n(f["effort"])))
        prev, stamp, j, seen, turn = -math.inf, -math.inf, -1, set(), 0.
        for c, t in zip(cmds, d["control_trace"], strict=True):
            q, tx, u, ttl = t["seq"], n(t["send_t_io"]), n(t["fraction"]), n(t["validity_ms"])
            if q != c["seq"] or q in seen or tx <= prev or not 0 < ttl <= 250: return r
            prev = tx
            seen.add(q)
            if c["kind"] == "C1_WAIT" and not u: continue
            s, i = n(t["sample_t_io"]), c["segment"]
            p, = [p for p in scans if abs(n(p["t_io_scan"])-s) <= .000002]
            ts, x, y, h = (n(p[k]) for k in ("t_io_scan", "vehicle_x", "vehicle_y", "vehicle_yaw_deg"))
            if type(i) is not int or i < 0 or ts < stamp or not 0 <= tx-s <= .250: return r
            if i != j:
                if i != j+1 or (j >= 0 and not leg["complete"]): return dict(r, status="incomplete")
                ps, k, last = paths[i], n(ds[i]), i == len(ds)-1
                if abs(k) != 1 or (i and ds[i-1] == k) or any(p["direction"] != k for p in ps): return r
                length = n(ps[-1]["s_m"])-n(ps[0]["s_m"])
                j, dist, power, zero, moved = i, 0., math.inf, math.inf, False
                leg = dict(segment=i, direction=k, length_m=length)
                r["legs"].append(leg)
            elif ts > stamp:  # Chỉ cộng độ dời dọc xe trên vòng C1 mới.
                rad = math.radians(h0 + .5*wrap(h-h0))
                dist += k*((x-x0)*math.cos(rad)+(y-y0)*math.sin(rad))
            if stamp != -math.inf: turn += wrap(h-h0)
            stamp, x0, y0, h0 = ts, x, y, h
            v, ref = n(c["obs_speed_mps"]), n(c["target_speed_mps"])
            if u and (k*u <= 0 or k*ref <= 0 or c["phase"] != "TRACK"): return r
            if u: zero = math.inf  # Hủy mọi xác nhận trung tính trước lần kéo mới.
            for ft, w in fb.get(q, ()):
                if not tx <= ft < tx+ttl/1000: continue
                if u and k*w > 0: power = min(power, ft)
                if u == ref == w == 0 and (last or c["phase"] == "STOP_AT_CUSP"): zero = min(zero, ft)
            moved |= ts > power and v*k > 0
            end, tol = ps[-1], .05 if last else .03
            gap = math.hypot(x-n(end["x_m"]), y-n(end["y_m"]))
            err = abs(wrap(h-math.degrees(n(end["yaw_rad"]))))
            stopped = power < zero < ts and u == ref == v == 0  # C1 đứng yên sau phản hồi ga 0.
            ok = moved and stopped and length > 0 and dist > 0 and dist >= length-tol and gap <= tol and err <= 5
            leg.update(travel_m=dist, neutral_confirmed=stopped, gap_m=gap, heading_error_deg=err, complete=ok)
            r.update(observed_turn_deg=turn, goal_gap_cm=100*math.hypot(x-n(g["x"]), y-n(g["y"])), heading_error_deg=abs(wrap(h-g["yaw_deg"])))
        if j != len(ds)-1 or not leg["complete"]: return dict(r, status="incomplete")
        if not a["final_estimate"]["within_goal_and_stopped"]:
            return dict(r, status="incomplete")
        f, b = a["final_estimate"]["pose"], d["disarm_evidence"]
        if not (b["ack"] and n(b["ack_t"]) < n(b["telemetry_t"]) <= n(b["deadline"])):
            return r
        ok = (r["stop_verified"] and a["outcome"] == "COMPLETED" and abs(turn-target) <= 5
              and abs(abs(turn)-90) <= 5 and r["goal_gap_cm"] <= 5 and r["heading_error_deg"] <= 5
              and math.hypot(n(f["x"])-g["x"], n(f["y"])-g["y"]) <= .05 and abs(wrap(n(f["yaw_deg"])-g["yaw_deg"])) <= 5)
        return dict(r, passed=ok, status="passed" if ok else "failed")
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
        return r


def consecutive(paths):
    """Không cộng dồn lượt khác chiều, khác hệ xe, đổi phần mềm hoặc đổi đích."""
    streak, last, seen = 0, None, set()
    for file in sorted(paths):
        try:
            d = real_trial(file)
            g, p = d["goal"], d["start_pose"]
            yaw = math.radians(p["yaw_deg"])
            dx, dy = g["x"]-p["x"], g["y"]-p["y"]
            match = (d["vehicle_key"], d["throttle_policy"], round(dx*math.cos(yaw)+dy*math.sin(yaw),2),
                     round(-dx*math.sin(yaw)+dy*math.cos(yaw),2),
                     round(math.remainder(g["yaw_deg"]-p["yaw_deg"],360.),1))
            result = score_trial(d)
            token = (d["disarm_evidence"]["session"], d["disarm_evidence"]["device_ms"],
                     d["disarm_evidence"]["ack_seq"])
            if token in seen:
                result.update(passed=False, status="duplicate")
            seen.add(token)
            streak = (streak+1 if match == last else 1) if result["passed"] else 0
            last = match
        except (KeyError,TypeError,ValueError,OverflowError,OSError):
            result = dict(passed=False, status="insufficient_evidence")
            streak = 0
        yield dict(result, file=file.name, streak=streak)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    args = cli.parse_args()
    for trial in consecutive(args.folder.glob("20??????_??????_????????.json")):
        print(json.dumps(trial,ensure_ascii=False))
