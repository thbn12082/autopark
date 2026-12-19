"""Tạo bảng giữ lăn từ các lần chạy xe thật cùng cấu hình và firmware."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from math import isfinite, radians, sin, cos
from pathlib import Path
from statistics import median

from autopark.control.drive_profile import _frame_times, _samples, _sector
from tools.measure_real_coast import measured_stops


def rolling_observations(d):
    """Ghép phản hồi thật với hai khoảng C1 ổn định. Loại nhịp lấy đà, trôi và đổi chiều."""
    if (d.get("transport") not in ("Serial", "SshSerialPort") or d.get("firmware") != "1.13"
            or d.get("esp32_via_pi") is not True or not d.get("neutral_confirmed")
            or not d.get("disarm_ack") or d.get("board_state") != "DISARMED"
            or any(d.get(k) for k in ("fake_board", "mock_board", "simulated"))
            or not d.get("control_trace") or not d.get("motor_feedback") or not d.get("commands")
            or any(c.get("pose_simulated") != 0 or c.get("pose_source") != "lidar_c1_localize"
                   or c.get("mode") != "VEHICLE_IO" for c in d["commands"])):
        return
    frames = d["motor_feedback"]
    times = _frame_times(frames)
    trace = {x["seq"]: x for x in d["control_trace"]}
    cmds = {c["seq"]: c for c in d["commands"] if c["sent"] and c["kind"] == "TRACK"}
    assisted = set()
    valid = {}
    for seq, x in trace.items():
        c = cmds.get(seq)
        if not c or c["phase"] != "TRACK" or x.get("direction_wait") or c["distance_to_end_m"] <= .2002:
            continue
        if (x.get("throttle_mode") in ("launch", "recovery") or x.get("launch_extra")
                or x["fraction"]*c["obs_speed_mps"] <= 0.
                or abs(c["obs_speed_mps"]) < .018 or abs(c["obs_speed_mps"]) > .18
                or c["target_speed_mps"]*c["obs_speed_mps"] <= 0.
                or abs(c["target_steer_deg"]-c["obs_steer_deg"]) > 3.):
            continue
        valid[seq] = c["segment"]
        if x.get("throttle_mode") == "curve" or x.get("curve") in ("apply","hold"):
            assisted.add(seq)
    # Không nối qua nhịp không hợp lệ. Dùng lại bộ ghép C1, gyro và
    # thời gian bo của hiệu chuẩn, thêm kiểm tra gia tốc ở hai nửa.
    frames = [f if f["last_cmd_seq"] in valid else dict(f, state="SKIP") for f in frames]
    def velocity(a,b):
        yaw = radians(a["vehicle_yaw_deg"])
        dx,dy = b["vehicle_x"]-a["vehicle_x"],b["vehicle_y"]-a["vehicle_y"]
        return (dx*cos(yaw)+dy*sin(yaw))/(b["t_io_scan"]-a["t_io_scan"])

    prev = None
    for row in d["localization"]:
        if row.get("phase")!="run" or row.get("decision")!="OK" or row.get("dropped_before"):
            prev = None
            continue
        if prev and .075 <= row["t_io_scan"]-prev[-1]["t_io_scan"] <= .15:
            prev = prev[-2:]+[row]
        else:
            prev = [row]
        if len(prev) != 3:
            continue
        a,b,e = prev
        u,v = velocity(a,b),velocity(b,e)
        if u*v <= 0. or abs(v-u) > .25*(e["t_io_scan"]-a["t_io_scan"])/2:
            continue
        for direction, steer, speed, effort, *_ in _samples(prev,frames,assisted,times,0.):
            if all(map(isfinite,(steer,speed,effort))) and speed <= .15:
                yield direction,steer,speed,effort


def learn(files, key):
    """Mỗi lượt có trọng số ngang nhau. Một ô cần ít nhất ba lượt khác nhau."""
    bins = defaultdict(lambda:defaultdict(list))
    seen = set()
    names = set()
    coast = []
    sources = {}
    for path in sorted(files):
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        if digest in seen or path.name in names or not data:
            continue
        d = json.loads(data)
        if not key or d.get("vehicle_key") != key:
            continue
        seen.add(digest)
        names.add(path.name)
        if d.get('esp32_via_pi') and not any(d.get(k) for k in ('simulated','fake_board','mock_board')):
            for stop in measured_stops(d):
                coast.append(dict(stop, file=path.name))
        for direction, angle, speed, fraction in rolling_observations(d):
            tag = direction, _sector(angle, direction), round(speed/.02)
            bins[tag][digest].append((angle,speed,fraction))
            sources[digest] = path.name
    points = []
    for (direction,sector,_),sessions in sorted(bins.items()):
        if len(sessions) < 3:
            continue
        reps = [tuple(median(x) for x in zip(*s)) for s in sessions.values()]
        angle,speed,effort = (median(x) for x in zip(*reps))
        if median(abs(x[2]-effort) for x in reps) > .035:
            continue
        points.append(dict(direction=direction, steer=angle, speed=speed, fraction=effort,
                           count=len(sessions)))
    return dict(version=1,vehicle_key=key,points=points,logs_used=len(sources),coast=coast,
                provenance=sha256("".join(sorted(sources)).encode()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    parser.add_argument("--vehicle-key", required=True)
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    result = learn([p for f in args.folders for p in f.glob("20??????_??????_????????.json")], args.vehicle_key)
    if not result["points"]:
        raise SystemExit("Chưa có vùng đo đủ tin cậy")
    args.out.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+chr(10),"utf8")
    print("Số lượt có mẫu",result["logs_used"],"Số ô",len(result["points"]))
