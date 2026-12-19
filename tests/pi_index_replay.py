"""Đối chiếu lưới C++ với hình học cũ trên các bản đồ C1 đã ghi.

Dùng python -m tests.pi_index_replay --replay <kết quả pi_retarget_replay>
--out <tệp JSON> trong thư mục có bản dựng Pi. Không mở USB hay SSH.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
import math
from pathlib import Path, PureWindowsPath
import random
from statistics import median
from time import perf_counter
from unittest.mock import patch

from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
from autopark.domain.types import Pose
from autopark.geometry import fast_collision as fast
from autopark.geometry.footprint import check_pose
from autopark.storage.scenario_store import CONFIGS_DIR,load_vehicle_config


def measure(checker, poses):
    times = []
    for _ in range(3):
        start = perf_counter()
        values = bytes(checker.pose_ok(*pose) for pose in poses)
        times.append((perf_counter()-start)*1000.)
    return values, median(times)


def compare(row, cfg, count, trials, maps):
    record = json.loads((trials/row["log"]).read_text(encoding="utf8"))
    paths = [maps/PureWindowsPath(p).name for p in record["map_sources"]]
    scene = scenario_from_map(build_real_map(paths, vehicle=cfg), cfg)
    rng = random.Random(54816)
    poses = [(rng.uniform(-1.25,1.25), rng.uniform(-1.,1.), rng.uniform(-math.pi,math.pi))
             for _ in range(count)]
    margin = .01
    index = fast.FastCollisionChecker(cfg, scene.obstacles, scene.bounds, margin)
    if index._native is None:
        raise RuntimeError("Chưa nạp chỉ mục C++")
    with patch.object(fast, "_kernels", None):
        baseline = fast.FastCollisionChecker(cfg, scene.obstacles, scene.bounds, margin)
    outputs,ms = measure(index, poses)
    expected,old_ms = measure(baseline, poses)
    if outputs != expected:
        i = next(i for i,(a,b) in enumerate(zip(outputs,expected)) if a!=b)
        raise AssertionError(f"Khác kết quả ở tư thế {i} {poses[i]}")
    # Một phép so độc lập với đa giác đầy đủ, gồm cả ô chưa quét.
    for i in range(0,count,100):
        exact = check_pose(cfg, Pose(*poses[i]), scene.obstacles, scene.bounds, margin)
        if outputs[i] != exact.ok:
            raise AssertionError(f"Không khớp đa giác tại {poses[i]}")
    return dict(log=row["log"], boxes=len(scene.obstacles), queries=len(poses),
                exact_checks=len(range(0,count,100)), clear=sum(outputs),
                sha256=sha256(outputs).hexdigest(), native_ms=ms, scalar_ms=old_ms)


def main():
    p=ArgumentParser()
    p.add_argument("--replay",type=Path,required=True)
    p.add_argument("--trials",type=Path,default=Path("runs/thu_xe"))
    p.add_argument("--maps",type=Path,default=Path("runs/lidar_pi/fsd"))
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--count",type=int,default=15000)
    args=p.parse_args()
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    results=json.loads(args.replay.read_text(encoding="utf8"))["results"]
    if args.count < 1 or not results:
        p.error("Cần bản đồ và số tư thế dương")
    rows=[]
    for record in results:
        out=compare(record,cfg,args.count,args.trials,args.maps)
        rows.append(out)
        print(record["log"],out["boxes"],round(out["native_ms"],2),round(out["scalar_ms"],2),flush=True)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    args.out.write_text(json.dumps(rows,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    main()
