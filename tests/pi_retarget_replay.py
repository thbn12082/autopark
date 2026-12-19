"""Đổi đích trên cùng các bản ghi C1. Không mở thiết bị, không cấp ga."""
import argparse
import json
import math
from pathlib import Path, PureWindowsPath
import random

from autopark.application.pi_parking import build_real_map, plan_session, relative_goal
from autopark.application.session import SessionState
from autopark.domain.types import Pose
from autopark.geometry.footprint import check_pose, path_clear
from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config


def run_trial(path, row, maps, cfg, rng):
    paths = [maps / PureWindowsPath(name).name for name in row["map_sources"]]
    if not paths or not all(p.is_file() and p.with_suffix(".json").is_file() for p in paths):
        raise FileNotFoundError(f"Thiếu bản quét hoặc mốc ghép của {path.name}")
    real = build_real_map(paths, vehicle=cfg)
    a = Pose.from_dict(row["goal"])
    info = dict(log=path.name, old_goal=a.to_dict())
    try:
        original = plan_session(real, cfg, a, row["vehicle_key"])
    except ValueError as exc:
        return dict(info, status="A_REJECTED", reason=str(exc))
    try:
        sc = original.scenario
        # Đích khác nằm trên một cung ngẫu nhiên. Không lấy các điểm
        # của đường A làm đầu vào cho lần lập mới.
        targets = []
        for _ in range(10):
            travel = rng.uniform(.35, .75) * rng.choice((-1,1))
            radius = rng.uniform(1.25,2.) * rng.choice((-1,1))
            angle = travel/radius
            pose = relative_goal(sc.start, (radius*math.sin(angle),radius*(1-math.cos(angle)),angle))
            if (a.distance_to(pose) > .14 and check_pose(cfg,pose,sc.obstacles,sc.bounds).ok):
                targets.append(pose)
        if not targets:
            return dict(info,status="NO_FREE_TARGET")
        b = targets[0]
        version = original.plan_version
        original.set_goal_pose(b)
        info["new_goal"] = b.to_dict()
        assert original.plan_version > version and original.trajectory is None
        assert original.state == SessionState.EDITING
        # Khi đích mới không hợp lệ cũng không được khôi phục đường A.
        occupied = (o for o in sc.obstacles if o.kind!="unknown")
        obstacle = min(occupied, key=lambda o:math.hypot(o.cx-sc.start.x,o.cy-sc.start.y))
        blocked = Pose(obstacle.cx,obstacle.cy,sc.start.yaw)
        assert not check_pose(cfg,blocked,sc.obstacles,sc.bounds).ok
        original.set_goal_pose(blocked)
        rejected = original.plan_sync()
        assert not rejected.ok and original.trajectory is None and original.state != SessionState.READY
        info["blocked_status"] = rejected.status
    finally:
        original.close()
    try:
        current = plan_session(real,cfg,b,row["vehicle_key"])
    except ValueError as exc:
        return dict(info,status="B_REJECTED",reason=str(exc))
    try:
        traj = current.trajectory
        assert current.state == SessionState.READY and traj.goal == b and traj.goal != a
        assert traj.end_pose.distance_to(b) <= current.scenario.goal.tolerance_xy
        assert abs(traj.end_pose.heading_error_to(b)) <= current.scenario.goal.tolerance_yaw
        assert path_clear(cfg,[p.pose for p in traj.points],sc.obstacles,sc.bounds,0.)
        return dict(info,status="READY",length=traj.length,
                    legs=[traj.points[i].direction for i,_ in traj.segments])
    finally:
        current.close()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--trials",type=Path,default=Path("runs/thu_xe"))
    parser.add_argument("--maps",type=Path,default=Path("runs/lidar_pi/fsd"))
    parser.add_argument("--day",default="20261218")
    parser.add_argument("--seed",type=int,default=814027)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    rng=random.Random(args.seed)
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    results=[]
    for path in sorted(args.trials.glob(args.day+"_*.json")):
        row=json.loads(path.read_text(encoding="utf8"))
        if row.get("drive_backend")!="c" or row.get("reverse_cruise") is None:
            continue
        item=run_trial(path,row,args.maps,cfg,rng)
        results.append(item)
        print(path.name,item["status"],item.get("blocked_status",""),flush=True)
    if not results:
        parser.error("Không có bản ghi tương thích")
    args.out.parent.mkdir(exist_ok=True,parents=True)
    args.out.write_text(json.dumps(dict(seed=args.seed,results=results),
                                    ensure_ascii=False,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    main()
