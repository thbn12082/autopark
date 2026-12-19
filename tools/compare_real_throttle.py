"""Đối chiếu luật ga với đầu vào đã ghi, không tạo bo hoặc dự đoán chuyển động mới."""
import argparse
import json
import math
from bisect import bisect_right
from pathlib import Path

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


def real_trial(path):
    data = json.loads(path.read_text(encoding="utf8"))
    if not (data.get("transport") == "Serial" and data.get("esp32_via_pi") is True
            and data.get("firmware") == "1.13" and data.get("control_host") == "pi"
            and data.get("control_trace") and data.get("motor_feedback") and data.get("localization")
            and all(c.get("pose_simulated") == 0 and c.get("pose_source") == "lidar_c1_localize"
                    and c.get("mode") == "VEHICLE_IO" for c in data["commands"])
            and not any(data.get(k) for k in ("fake_board", "mock_board", "simulated"))):
        raise ValueError(f"{path.name} thiếu bằng chứng xe thật qua Pi")
    return data


def compare(data):
    """Giữ nguyên tốc độ, vị trí và thời gian thực kể cả khi ga tính lại khác ga cũ."""
    from types import SimpleNamespace
    from autopark.control.parking_progress import raw_remaining
    from autopark.storage.drive_profile import load_rolling
    loc = {p["t_io_scan"]: p for p in data["localization"]}
    commands = {c["seq"]: c for c in data["commands"] if c["sent"]}
    frames = data["motor_feedback"]
    time = [m["t_io"] for m in frames]
    if time != sorted(time):
        raise ValueError("Phản hồi bo đảo thời gian")
    ctl = LidarThrottle.parking(tuple(data["leg_directions"]), reverse_trial=data.get("reverse_trial", False))
    if data.get("profile_loaded"):
        raise ValueError("Cần bảng đo đúng phiên để tính lại ga")
    last_stamp = last_boost = deadline = None
    path = data["reference_path"]
    ctl.rolling_map = load_rolling(data.get("vehicle_key"))
    points = [SimpleNamespace(pose=Pose(row["x_m"],row["y_m"],row["yaw_rad"]),
                              segment=row["segment"],direction=row["direction"],s=row["s_m"]) for row in path]
    ends = {p.segment:p.s for p in points}
    neutral = set()
    for x in data["control_trace"]:
        t, stamp = x["t_io"], x["sample_t_io"]
        if x.get("kind") == "C1_WAIT" or x.get("direction_wait"):
            ctl.pause_launch(t)
            neutral.add(x["seq"])
            last_boost = None
            continue
        cmd = commands[x["seq"]]
        step = loc.get(stamp)
        if step is None:
            # Khi vừa ghép đồng hồ trước START, hai bản ghi của cùng vòng
            # sai khác tới 1,37 µs. Chỉ ghép duy nhất một vòng, giữ giờ lệnh gốc.
            matches = [p for s, p in loc.items() if abs(stamp-s) <= .000002]
            if len(matches) != 1:
                raise ValueError(f"Không xác định được vòng gốc của lệnh {x['seq']}")
            step = matches[0]
        if step["decision"] != "OK" or x["fraction"] and not 0 <= t-stamp <= ctl.LAUNCH_MAX_AGE_S:
            raise ValueError(f"Mẫu không dùng được ở lệnh {x['seq']}")
        ref, speed = cmd["target_speed_mps"], cmd["obs_speed_mps"]
        left = max(0.,cmd["distance_to_end_m"]-x.get("projection_guard_m",0.))
        angle = cmd["target_steer_rad"]
        board = math.radians(cmd["obs_steer_deg"])
        point = path[cmd["index"]]
        steer = ctl.matched_steer(point["steer_rad"], angle, board)
        aligned = cmd["phase"] == "TRACK" and abs(angle-board) <= math.radians(3)
        pose = None
        if aligned and (steer or max(abs(board), abs(angle)) <= math.radians(3)):
            pose = Pose(step["vehicle_x"], step["vehicle_y"], math.radians(step["vehicle_yaw_deg"]))
        k = bisect_right(time, t)-1
        echo = k >= 0 and frames[k]["last_cmd_seq"] in neutral and frames[k]["effort"] == 0.
        same = stamp == last_stamp
        progress = None
        if ref and cmd["phase"]=="TRACK":
            raw = Pose(step["vehicle_x"],step["vehicle_y"],math.radians(step["vehicle_yaw_deg"]))
            progress = raw_remaining(points,cmd["index"],cmd["segment"],ends[cmd["segment"]],raw)
            if progress is None:
                raise ControlStop("C1_OFF_PATH", "Không có hình chiếu C1")
        applied = (abs(4.*frames[k]["effort"]) if k >= 0 and frames[k]["fault"]=="NONE"
                   and 0. <= t-time[k] <= .1 and frames[k]["effort"]*ref > 0 else None)
        base = ctl.update(ref, speed, left, t, stationary=speed == 0., neutral_feedback=echo,
                          speed_sample_t=stamp, launch_sample_t=stamp if aligned else None,
                          turn_steer=steer, raw_pose=pose, predicted_mps=x.get("imu_speed_mps"),
                          confirmed_clear=x.get("recovery_clear") is True,
                          progress_m=progress, applied_fraction=x.get("applied_fraction",applied),
                          scan_pending=aligned and speed == 0. and t-stamp > ctl.CURVE_ENTRY_AGE_S)
        level = ctl.rolling_level(base, last_boost, same=same) if steer and aligned and ref else base
        # Dùng đúng giờ gửi trong log, kể cả nhịp vừa vượt mốc 120 ms.
        sent = x["send_t_io"]
        decided = x.get("packet_t_io", sent)
        base, level, ttl, kind = ctl.packet(base, level, stamp, decided, same=same, deadline=deadline)
        ttl = ctl.wire_ttl(stamp, decided, sent, ttl, same=same)
        if ttl is None:
            level, kind = base, "base"
        ctl.commit_packet(stamp, base, level, kind)
        if level != base:
            if ttl is None or ttl > .100 or same and sent+ttl > deadline+1e-9:
                raise ValueError(f"Sai hạn bù tại lệnh {x['seq']}")
            deadline = sent + ttl
            if kind in ("launch", "recovery"):
                if ((kind == "recovery" and not x.get("recovery_clear"))
                        or speed != 0. or not aligned or left <= ctl.launch_stop_reserve_m
                        or not 0 <= sent-stamp < ctl.LAUNCH_SAMPLE_GAP_S
                        or not same and sent-stamp > ctl.CURVE_ENTRY_AGE_S
                        or same and (last_boost is None or abs(level) > abs(last_boost)+1e-9)):
                    raise ValueError(f"Lấy đà ngoài giới hạn tại lệnh {x['seq']}")
            elif (abs(level) > (ctl.FORWARD_CURVE_CAP if ref > 0 else ctl.CURVE_CAP) + 1e-9
                    or not 0. < speed*ref or left <= ctl.rolling_stop_reserve_m
                    or not 0 <= sent-stamp < ctl.LAUNCH_SAMPLE_GAP_S
                    or (same and (last_boost is None or abs(level) > abs(last_boost)+1e-9))
                    or (not same and sent-stamp > ctl.CURVE_ENTRY_AGE_S)):
                raise ValueError(f"Bù ngoài giới hạn tại lệnh {x['seq']}")
        if level and (level*ref <= 0 or abs(level) > ctl.leg_cap + 1e-9):
            raise ValueError(f"Sai chiều hoặc trần ga ở lệnh {x['seq']}")
        # Chỉ dùng echo trung tính khi cả log và quyết định tính lại
        # đều là 0. Tuyệt đối không tạo phản hồi bo cho lệnh chưa chạy.
        if not x["fraction"] and not level:
            neutral.add(x["seq"])
        else:
            neutral.clear()
        last_boost = level if level != base else None
        last_stamp = stamp
        yield dict(seq=x["seq"], sample=stamp, v=speed, target=ref, left=left,
                   steering=cmd["obs_steer_deg"], recorded=x["fraction"], computed=level,
                   base=base, mode=kind, decision=ctl.curve_mode, ttl=ttl, raw=ctl.curve_raw_mps,
                   approach=ctl.approach_weight, progress=progress,
                   hold_hint=ctl.hold_hint, coast_m=ctl.coast_m)


def motion_evidence(data):
    """Ghép lệnh Pi, phản hồi ESP32 và vòng C1 gốc theo từng chặng của một START."""
    scans = {r["t_io_scan"]: r for r in data["localization"]
             if r.get("phase") == "run" and r.get("decision") == "OK"
             and all(isinstance(r.get(k), (int, float)) and math.isfinite(r[k])
                     for k in ("t_io_scan", "vehicle_x", "vehicle_y", "vehicle_yaw_deg"))}
    commands = {c["seq"]: c for c in data["commands"] if c.get("sent") and c.get("kind") == "TRACK"}
    frames = {}
    for row in data["motor_feedback"]:
        frames.setdefault(row["last_cmd_seq"], []).append(row)
    legs = []
    seen = set()
    for i, direction in enumerate(data["leg_directions"]):
        traces = [t for t in data["control_trace"] if commands.get(t["seq"], {}).get("segment") == i]
        echoed, poses = [], []
        drops = {"same_scan": 0., "new_scan": 0.}
        previous = None
        for t in traces:
            c = commands[t["seq"]]
            stamp = t.get("sample_t_io")
            if stamp in scans and stamp not in seen:
                poses.append(scans[stamp])
                seen.add(stamp)
            # 1.13 truyền 0,250 trên dây ở 100% dải ga tay. Đây là
            # mức bo báo lại, không phải tốc độ hoặc công suất motor.
            echoed.extend(r for r in frames.get(t["seq"], ()) if r["t_io"] >= t["send_t_io"])
            rolling = (c.get("phase") == "TRACK" and stamp in scans
                       and c["distance_to_end_m"] > .2002 and t["fraction"]*direction > 0.
                       and 0. < c["obs_speed_mps"]*direction < min(.12, c["target_speed_mps"]*direction)
                       and abs(c["obs_steer_deg"]) >= 10.)
            if rolling and previous is not None:
                key = "same_scan" if previous["sample_t_io"] == stamp else "new_scan"
                drops[key] = max(drops[key], abs(previous["fraction"])-abs(t["fraction"]))
            previous = t if rolling else None
        turn = None
        if len(poses) > 1:
            turn = sum(math.remainder(b["vehicle_yaw_deg"]-a["vehicle_yaw_deg"], 360.)
                       for a, b in zip(poses, poses[1:]))
        legs.append(dict(segment=i, direction=direction, scans=len(poses), commands=len(traces),
                         powered_commands=sum(t["fraction"] != 0 for t in traces),
                         peak_command_pct=round(100*max((abs(t["fraction"]) for t in traces), default=0.), 2),
                         peak_echo_pct=round(400*max(abs(r["effort"]) for r in echoed), 2) if echoed else None,
                         echoed_sequences=len({r["last_cmd_seq"] for r in echoed}),
                         accel_predictions=sum(t.get("imu_speed_mps") is not None for t in traces),
                         observed_turn_deg=round(turn, 2) if turn is not None else None,
                         max_under_target_curve_drop_pp={k: round(100*v, 2) for k, v in drops.items()}))
    # Báo riêng sai số từ mẫu gốc cuối cùng. Mẫu này có thể đến trước
    # khi xe dừng, vì vậy không thay thế biên nhận dừng và báo cáo cuối.
    start, goal = data.get("start_pose"), data.get("goal")
    last = None
    if scans and start and goal:
        end = scans[max(scans)]
        last = dict(t_io_scan=end["t_io_scan"],
                    target_turn_deg=round(math.remainder(goal["yaw_deg"]-start["yaw_deg"], 360.), 2),
                    observed_turn_deg=round(math.remainder(end["vehicle_yaw_deg"]-start["yaw_deg"], 360.), 2),
                    goal_gap_cm=round(100*math.hypot(goal["x"]-end["vehicle_x"], goal["y"]-end["vehicle_y"]), 2),
                    heading_error_deg=round(abs(math.remainder(end["vehicle_yaw_deg"]-goal["yaw_deg"], 360.)), 2))
    return dict(legs=legs, last_raw_c1=last)


def field_evidence(data):
    """Đọc bằng chứng gốc, không gọi bộ điều khiển hoặc dự đoán chuyển động."""
    rows = data["motor_feedback"]
    def valid(v):
        return type(v) in (int, float) and math.isfinite(v)
    accel = sum(valid(row.get("accel_x_mps2")) and valid(row.get("accel_y_mps2")) for row in rows)
    faults = sorted({row["fault"] for row in rows if row["fault"] != "NONE"})
    supports_recovery = data.get("throttle_policy") in (
        "c1_imu_v3", "c1_imu_v3_1", "c1_imu_v4", "c1_imu_v5", "c1_imu_v6", "c1_imu_v6_1", "c1_imu_v6_2")
    current = supports_recovery or data.get("throttle_policy") == "c1_imu_v2"
    warnings = []
    waits = boosts = 0
    previous = None
    for x in data["control_trace"]:
        level, stamp, sent = x["fraction"], x.get("sample_t_io"), x.get("send_t_io")
        old, previous = previous, None
        mode = x.get("throttle_mode")
        if x.get("kind") == "C1_WAIT":
            waits += 1
            if level:
                warnings.append([x["seq"], "WAIT_NONZERO"])
            continue
        if x.get("post_brake_hold") and level:
            warnings.append([x["seq"], "COAST_NONZERO"])
        if x.get("direction_wait") and level:
            warnings.append([x["seq"], "DIRECTION_WAIT_NONZERO"])
        if not current or not level:
            continue
        if not valid(stamp) or not valid(sent) or not 0 <= sent-stamp <= .250:
            warnings.append([x["seq"], "POSE_AGE"])
            continue
        caps = {"launch": .60 if level > 0. else .70,
                "curve": .60 if level > 0. else .66, "base": .52}
        if supports_recovery and x.get("recovery_clear"):
            caps["recovery"] = .54 if level > 0 else .60
        if mode not in caps or abs(level) > caps.get(mode, 0.)+1e-8:
            warnings.append([x["seq"], "CAP_OR_MODE"])
        if mode in ("launch", "curve", "recovery"):
            boosts += 1
            ttl = x["validity_ms"]
            repeated = x.get("repeated_scan")
            if not 0 < ttl <= 100 or sent-stamp >= .15 or not repeated and sent-stamp > .12:
                warnings.append([x["seq"], "BOOST_AGE"])
            end = sent+ttl/1000
            if repeated and old and x.get("sent_t_io", sent)+ttl/1000 > old[3]+1e-8:
                warnings.append([x["seq"], "LATE_WRITE"])
            if repeated and (old is None or old[:2] != (stamp, mode) or old[2]*level <= 0.
                             or abs(level) > abs(old[2])+1e-8 or end > old[3]+1e-8):
                warnings.append([x["seq"], "REUSED_BOOST"])
            previous = (stamp, mode, level, end)
    receipt = data.get("disarm_evidence", {})
    neutral = bool(data.get("disarm_ack") and data.get("neutral_confirmed")
                   and data.get("board_state") == "DISARMED" and receipt.get("effort") == 0.
                   and receipt.get("fault") == 0 and receipt.get("telemetry_t", -1.) > receipt.get("ack_t", 0.))
    return dict(policy=data.get("throttle_policy"), command_audited=current, warnings=warnings,
                outcome=data["outcome"], stop_verified=neutral, faults=faults, waits=waits,
                boost_commands=boosts if current else None, accel_frames=accel,
                accel_updates=data.get("accel_updates"), pi_link=data.get("pi_link"),
                final_estimate=data.get("final_estimate"), reason=data.get("reason"),
                control_loop=data.get("control_loop"), **motion_evidence(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--actual", action="store_true", help="Chỉ kiểm lệnh đã ghi và phản hồi thật")
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(exist_ok=True, parents=True)
    files = sorted(args.folder.glob("20??????_??????_????????.json"))
    if not files:
        raise SystemExit("Không tìm thấy log xe")
    for path in files:
        d = real_trial(path)
        if args.actual:
            result = field_evidence(d)
            print(path.stem, json.dumps(result, ensure_ascii=False))
            if args.out:
                (args.out/(path.stem+".audit.json")).write_text(
                    json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
            continue
        trace = []
        reason = None
        try:
            trace.extend(compare(d))
        except ControlStop as err:
            reason = err.code
        boosts = [x for x in trace if x["mode"] == "curve"]
        print(path.stem, len(trace), len({x["sample"] for x in boosts}),
              round(max((abs(x["computed"]) for x in boosts), default=0.)*100, 2), reason)
        if args.out:
            (args.out/path.name).write_text(json.dumps(dict(source=path.name, stop=reason,
                measured_motion_is_historical=True, comparison=trace), ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    main()
