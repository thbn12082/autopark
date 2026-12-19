"""Đổi đích A sang B bằng thiết bị giả. Không truy cập mạng hoặc cổng xe.

Dùng --check-only để chấm lại nhật ký mà không chạy lại mô hình.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys

from autopark.domain.types import Pose
from tests.pi_runtime_bench import layout


def cases():
    # Giữ danh sách cố định để không loại ca xấu sau khi biết kết quả.
    sets = (
        (2026121801, "reverse left forward right parallel mirror left reverse right forward mirror parallel"),
        (2026121900, "free free free free free free free free"),
        (2026122100, "free free free free reverse forward parallel mirror left right"),
        (40753100, "free free free free free free free free"),
    )
    return [[seed+i, name] for seed, names in sets for i, name in enumerate(names.split())]


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def check(folder, seed, name):
    data = read(folder/"summary.json")
    require(data["simulation"] and data["case"]==name and data["variant_seed"]==seed
            and data["fault"]=="swap", f"Sai ca {seed}")
    require(data["board_state"]=="DISARMED" and data["effort"]==0, f"Chưa về ga 0 ở {seed}")
    logs = sorted((folder/"trials").glob("*.json"))
    target = layout(name, Pose(0.,0.,0.), seed)[2]
    require(math.dist(data["target"],[target.x,target.y,math.degrees(target.yaw)])<1e-6,
            f"Đích thử không đúng với hạt giống {seed}")
    row = {k:data[k] for k in ("case","variant_seed","target","bay","approvals","rejected_old",
                                "new_goal_ok","blocked_old","result","board_state","effort",
                                "max_plan_gap_ms","collision","passed")}
    row["last_note"]=data["events"][-1][1]
    if data["approvals"]==0:
        require(not logs and not data["passed"], f"Có nhật ký chạy khi chưa duyệt ở {seed}")
        row["outcome"]="B_REJECTED" if data["blocked_old"] else "NOT_STARTED"
        return row
    require(data["approvals"]==1 and data["new_goal_ok"] and len(logs)==1
            and data["rejected_old"]==3, f"Không xác nhận duy nhất đường B ở {seed}")
    log = read(logs[0])
    require(log["control_host"]=="pi" and not log["profile_loaded"] and log["neutral_confirmed"]
            and log["disarm_ack"] and log["board_state"]=="DISARMED", f"Sai trạng thái bo ở {seed}")
    start = Pose.from_dict(log["start_pose"])
    goal = Pose.from_dict(log["goal"])
    dx,dy = start.to_body(goal.x,goal.y)
    angle = start.heading_error_to(goal)
    require(math.hypot(dx-target.x,dy-target.y)<1e-6 and abs(angle-target.yaw)<1e-6,
            f"Nhật ký không bám đúng đích B ở {seed}")
    require(math.hypot(dx-.38,dy)>1e-6 or abs(angle)>1e-6, f"Hai đích trùng nhau ở {seed}")
    end = log["reference_path"][-1]
    planned = Pose(end["x_m"],end["y_m"],end["yaw_rad"])
    require(planned.distance_to(goal)<=.05 and abs(planned.heading_error_to(goal))<=math.radians(5),
            f"Đường trên bo giả không kết thúc tại B ở {seed}")
    row.update(outcome="PARKED" if data["passed"] else "B_NOT_COMPLETED",
               legs=log["leg_directions"],position_cm=data["position_cm"],yaw_deg=data["yaw_deg"],
               log_sha256=sha256(logs[0].read_bytes()).hexdigest())
    if data["passed"]:
        require(data["result"]=="COMPLETED" and log["outcome"]=="COMPLETED" and data["stopped"]
                and not data["collision"] and data["position_cm"]<=5 and data["yaw_deg"]<=5,
                f"Vượt dung sai ở {seed}")
    return row


def main():
    parser=ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--jobs",type=int,choices=(1,2,3,4),default=2)
    parser.add_argument("--check-only",action="store_true")
    args=parser.parse_args()
    root=args.out
    manifest=root/"manifest.json"
    if not args.check_only:
        root.mkdir(exist_ok=False,parents=True)
        manifest.write_text(json.dumps(cases()),encoding="utf8")
        def run(pair):
            seed,name=pair
            cmd=[sys.executable,"-B","-X","utf8","-m","tests.pi_runtime_bench",name,
                 "--seed",str(seed),"--fault","swap","--output",str(root/str(seed))]
            if sys.flags.safe_path:
                cmd.insert(1,"-P")
            with (root/f"{seed}.txt").open("wb") as out:
                return subprocess.run(cmd,stdout=out,stderr=subprocess.STDOUT,
                    env=dict(os.environ,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1"),
                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).returncode
        with ThreadPoolExecutor(args.jobs) as pool:
            results=list(pool.map(run,cases()))
        require(all(code in (0,1) for code in results),"Tiến trình thử kết thúc bất thường")
    require(read(manifest)==cases(),"Danh sách ca không khớp")
    trials=[check(root/str(seed),seed,name) for seed,name in cases()]
    summary=dict(simulation=True,goal_A=[.38,0.,0.],units=["m","m","deg"],
                 total=len(trials),parked=sum(t["passed"] for t in trials),
                 started=sum(t["approvals"] for t in trials),
                 old_commands_rejected=sum(t["rejected_old"] for t in trials))
    print(summary)
    (root/"report.json").write_text(json.dumps(dict(summary=summary,trials=trials),ensure_ascii=False,
                                              allow_nan=False,indent=2)+"\n",encoding="utf8")
    return int(any(r["outcome"] not in ("PARKED","B_REJECTED") for r in trials))


if __name__=="__main__":
    raise SystemExit(main())
