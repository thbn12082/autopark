"""Đối chiếu số học trên mẫu đã ghi. Không mở USB, SSH hoặc cấp quyền lái."""
from argparse import ArgumentParser
from collections import Counter
import json
import math
from pathlib import Path, PureWindowsPath
from statistics import median
import sys
from time import perf_counter

import numpy as np


def replay(rows):
    from autopark.control.imu_motion import GyroMotion
    from autopark.control.lidar_motion import LidarMotion
    from autopark.control.lidar_fusion import C1GyroEkf
    from autopark.domain.types import Pose

    output, errors = [], 0
    elapsed = []
    for trial in rows:
        imu, ekf = GyroMotion(), C1GyroEkf()
        motion = LidarMotion(gyro_delta=imu.angle)
        frames = iter(trial.get("motor_feedback", ()))
        frame = next(frames, None)
        for row in trial.get("localization", ()):
            t = row.get("t_io_scan")
            if not isinstance(t,(float,int)) or row.get("decision") != "OK":
                motion.reset()
                ekf.reset()
                continue
            while frame and frame["t_io"] <= t:
                imu.add(frame["t_io"], frame["device_time_ms"], frame["gyro_z_rad_s"])
                frame = next(frames, None)
            p = Pose(row["vehicle_x"],row["vehicle_y"],math.radians(row["vehicle_yaw_deg"]))
            begin = perf_counter()
            try:
                v = motion.update(p,t)
                ekf.update(p,t,v,imu.angle)
            except ValueError:
                errors += 1
                motion.reset()
                ekf.reset()
                continue
            elapsed.append((perf_counter()-begin)*1e6)
            q = ekf.origin[2] if ekf.origin else p
            output.append((t, v if v is not None else float("nan"), q.x,q.y,q.yaw, bool(ekf.origin)))
    return np.asarray(output), errors, elapsed


def verify_maps(rows):
    from autopark.lidar import occupancy, scan_odometry, localize
    from autopark.lidar.recording import read_recording
    from autopark.perception.costmap import GridSpec
    sources = sorted({p for trial in rows for p in trial.get("map_sources",()) if Path(p).is_file()})
    times = [[],[]]
    modules = occupancy,scan_odometry,localize
    compiled = [m._kernels for m in modules]
    diffs = []
    beam_count = 0
    grid = GridSpec(-2.0,2.0,-2.0,2.0,.02)
    for name in sources:
        rec = read_recording(name)
        scans = [rec.scan(i) for i in range(len(rec))]
        beam_count += len(scans)
        results = []
        try:
            for i in (0,1):
                for m,k in zip(modules,compiled):
                    m._kernels = k if i else None
                counts=occupancy.OccupancyCounts(grid, trace_crossings=True)
                t=perf_counter()
                for scan in scans:
                    counts.add_scan(scan,max_range=3.,min_range=.05)
                times[i].append(1000*(perf_counter()-t)/len(scans))
                results.append((counts.passes,counts.hits,counts._crossings))
            if any(not np.array_equal(a,b) for a,b in zip(*results)):
                diffs.append(Path(name).name)
        finally:
            for m,k in zip(modules,compiled):
                m._kernels=k
    if not sources or diffs:
        raise RuntimeError(f"Bản đồ lệch: {diffs}, số tệp {len(sources)}")
    return dict(files=len(sources),scans=beam_count,grid_differences=diffs,
                ms_per_scan_median=[median(v) for v in times])


def main():
    parser=ArgumentParser()
    parser.add_argument("--core",type=Path,default=Path("build/pi-core"))
    parser.add_argument("--trials",type=Path,default=Path("runs/thu_xe"))
    parser.add_argument("--day",default="20261218")
    parser.add_argument("--maps",type=Path,
                        help="Thư mục chứa từng cặp .npz và .json đã chuyển từ Windows sang Linux")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    sys.path.insert(0,str(args.core.resolve()))
    from autopark.control import lidar_motion, lidar_fusion
    from autopark.bootstrap.pi_parking import require_native
    from autopark.application.pi_parking import plan_session, build_real_map
    from autopark.domain.types import Pose
    from autopark.storage.scenario_store import load_vehicle_config, CONFIGS_DIR

    paths=sorted(args.trials.glob(args.day+"_*.json"))
    if not paths:
        parser.error("Không có lượt chạy")
    rows=[json.loads(p.read_text(encoding="utf-8")) for p in paths]
    if args.maps is not None:
        # Chuỗi đường dẫn trong nhật ký dùng ổ đĩa Windows. Chỉ ghép
        # đúng tên tệp ở thư mục chỉ định, không tìm bản ghi thay thế.
        seen = {}
        for row in rows:
            mapped = []
            for original in row.get("map_sources",()):
                name = PureWindowsPath(original).name
                if not name or seen.setdefault(name,original) != original:
                    raise ValueError(f"Tên bản quét không duy nhất: {name}")
                new = args.maps/name
                for file in (new, new.with_suffix(".json")):
                    if not file.is_file():
                        raise FileNotFoundError(file)
                # Thiếu JSON làm mất tư thế ban đầu của các góc khảo sát
                # và buộc thuật toán ghép bản đồ lại từ đầu.
                mapped.append(str(new))
            row["map_sources"] = mapped
    count=require_native()
    fast,n1,u1=replay(rows)
    ks=lidar_motion._kernels, lidar_fusion._kernels
    try:
        lidar_motion._kernels=lidar_fusion._kernels=None
        ref,n2,u2=replay(rows)
    finally:
        lidar_motion._kernels, lidar_fusion._kernels=ks
    assert len(fast)>0 and n1==n2
    np.testing.assert_allclose(fast,ref,rtol=1e-11,atol=1e-11,equal_nan=True)
    report=dict(native_modules=count, files=len(paths), old_results=dict(Counter(v["outcome"] for v in rows)),
                note="So sánh vòng đo cũ với cùng dữ liệu đầu vào. Không phải kết quả chạy mới.",
                samples=len(fast),filtered=int(fast[:,5].sum()),rejected=n1,
                max_error=np.nanmax(np.abs(fast-ref),axis=0).tolist(),
                us_per_motion_median=[median(u2),median(u1)])
    report["map"]=verify_maps(rows)
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    report["plans"]=[]
    for p,v in zip(paths,rows):
        if v.get("drive_backend") != "c" or not v.get("adaptive_parking"):
            continue
        if not v.get("map_sources") or not all(Path(s).exists() for s in v["map_sources"]):
            continue
        item={"trial":p.name}
        try:
            real=build_real_map(v["map_sources"], vehicle=cfg)
            s=plan_session(real,cfg,Pose.from_dict(v["goal"]),v["vehicle_key"])
            item.update(length=s.trajectory.length,cusps=s.trajectory.n_cusps,ready=True)
            s.close()
        except (ValueError, RuntimeError) as exc:
            item.update(ready=False,error=str(exc))
        report["plans"].append(item)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
