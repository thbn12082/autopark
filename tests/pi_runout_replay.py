"""Thử đích gần vật cản bằng bản đồ C1 ghi sẵn và bo giả.

Quy trình có hai nguồn riêng. Lập đường bằng bản đồ phòng đã ghi.
Khi mô hình chuyển động, quét tổng hợp lại các vật cản gần đích và
kiểm đường đã đi với toàn bộ bản đồ gốc. Không mở thiết bị hay mạng.
"""
import argparse
from collections import deque
from threading import Event
from dataclasses import replace
import json
import math
from pathlib import Path, PureWindowsPath

from autopark.application.fsd_control import _confirm_neutral
from autopark.application.lidar_real_parking import build_real_map
from autopark.application.pi_parking import plan_session
from autopark.application.session import SessionState
from autopark.domain.types import Pose, ParkingGoal
from autopark.geometry.footprint import check_pose, path_clear
from autopark.storage import drive_profile
from autopark.transport.loopback import FirmwareSerialLoopback
from autopark.transport.protocol import State
from tests.pi_runtime_bench import Plant, Rig, CFG


class CornerPlant(Plant):
    def __init__(self, scene, key, seed):
        self.lag = deque([0.]*10)
        self.freeze = self.collision = False
        self.motion_legs = []
        self.scene = scene
        # Rig tạo một phiên riêng để khởi động C1 tổng hợp. Không chạy
        # hoặc lấy quỹ đạo của phiên đó làm đầu vào cho bộ điều khiển.
        initial = Pose(*scene.start.to_world(.5, 0.), scene.start.yaw)
        Rig.__init__(self, .5, scan_seed=seed, scene=replace(scene, goal=ParkingGoal(initial)))
        assert isinstance(self.port, FirmwareSerialLoopback)
        self.scene = scene
        self.scanner.scenario = scene
        self.link.parking_demo = True
        # Bo giả mặc định kiểm ở trần quá tốc suốt chặng. Giống bài
        # kiểm tải trong test_fsd_steering_load, dùng chính sách FSD
        # thích ứng của Pi và vẫn kiểm hành lang trước từng lệnh.
        self.link._segment_launch = False
        self.link.reverse_gains = drive_profile.reverse_gains(key)
        self.link.forward_gains = drive_profile.forward_gains(key)


class DelayedMatch:
    """Mô phỏng một vòng C1 đang khớp và hàng chờ trên đồng hồ bo giả."""

    def __init__(self, source, ticks):
        if not ticks or any(type(t) is not int or t <= 0 for t in ticks):
            raise ValueError("Độ trễ cần số nhịp 20 ms dương")
        self.ticks = ticks
        self.next = self.due = 0
        self.active = None
        self.source = source
        # Không tạo luồng hệ điều hành. Chốt lệnh đầu rồi dùng cùng
        # hợp đồng active_successor với nguồn định vị đang chạy.
        assert not source.threaded and source._thread is None
        source.pump()
        source.threaded = True

    def tick(self, i):
        src = self.source
        if self.active is not None and i >= self.due:
            src._process(self.active)
            self.active = None
        if self.active is None and src._queue:
            self.active = src._queue.popleft()
            src._processing_t = self.active.t_perf
            src._processing_done = Event()
            self.due = i + self.ticks[self.next % len(self.ticks)]
            self.next += 1


def simulate(real, goal, key, seed, delay):
    """delay nguyên dùng bài cũ. Chuỗi số nhịp mô phỏng độ trễ khớp của từng vòng."""
    session = plan_session(real, CFG, goal, key)
    data = session.scenario
    near = [o for o in data.obstacles if o.kind != "unknown"
            and check_pose(CFG,goal,[o],data.bounds).min_clearance < .15]
    # Tường tổng hợp phải theo biên bản đồ. Biên phòng cố định từng
    # chặn cả các đích hợp lệ nằm ngoài hình chữ nhật của phòng mẫu.
    # Kiểm độc lập bên dưới vẫn xét toàn bộ ô thật và ô chưa quét.
    scene = replace(data, goal=ParkingGoal(goal), obstacles=near)
    rig = CornerPlant(scene,key,seed)
    try:
        assert rig.start.distance_to(data.start) < 1e-8
        assert abs(rig.start.heading_error_to(data.start)) < 1e-8
        burst = isinstance(delay, (list, tuple))
        if burst:
            rig.link.params = replace(rig.link.params, max_pose_age_s=rig.source.config.max_pose_age_s)
            rig.link.local_pi = True
            rig.link.start_permitted = lambda: True
        session.set_vehicle_link(rig.link)
        history = [rig.truth]
        reports = []
        def after_stop(result, *_):
            # Đồng hồ bo giả chỉ tiến khi gọi advance. Đợi một khung sau
            # ACK rồi dùng phép xác nhận của vòng Pi, không tự gán kết quả.
            rig.port.advance(20)
            history.append(rig.truth)
            rig.io.service(block=False)
            _confirm_neutral(rig.io,result)
            reports.append(result)

        rig.link.on_trial_end = after_stop
        session.start_run()
        worker = DelayedMatch(rig.source, delay) if burst else None
        for i in range(3000):
            rig.port.advance(20)
            history.append(rig.truth)
            if i % 5 == 0:
                rig.scan(process=False)
            if worker is not None:
                worker.tick(i)
            elif i % 5 == delay:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        rig.port.advance(200)
        history.append(rig.truth)
        end = reports[-1] if reports else {}
        neutral = (rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
                   and end.get("neutral_confirmed") and end.get("disarm_ack"))
        clear = not rig.collision and path_clear(CFG,history,data.obstacles,data.bounds,0.)
        cm = 100*rig.truth.distance_to(goal)
        deg = abs(math.degrees(rig.truth.heading_error_to(goal)))
        success = bool(session.state == SessionState.COMPLETED and neutral and clear
                       and cm<=5. and deg<=5. and session.trajectory.goal == goal)
        timings = [20*v for v in delay] if burst else 20*delay
        trace = end.get("control_trace", ())
        return dict(seed=seed, delay_ms=timings, near_count=len(near), passed=success,
                    neutral_waits=sum(row.get("kind") == "C1_WAIT" for row in trace),
                    max_powered_age_ms=max((round(row["sample_age_ms"], 3) for row in trace
                                            if row["fraction"]),default=0.),
                    used_runout=session.trajectory.terminal_brake is not None,
                    length_m=session.trajectory.length, legs=rig.motion_legs,
                    neutral=bool(neutral), clear=bool(clear), result=session.state.name,
                    reason=session.stop_reason, cm=round(cm,3), degrees=round(deg,3))
    finally:
        rig.source.threaded = False
        session.close()
        rig.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", required=True, type=Path)
    p.add_argument("--trial", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--seeds", type=int, nargs="+", default=list(range(1,11)))
    args = p.parse_args()
    replay = json.loads(args.replay.read_text(encoding="utf8"))
    target = next(t for t in replay["results"] if t["log"] == args.trial)
    goal = Pose.from_dict(target["new_goal"])
    trial = json.loads((Path("runs/thu_xe")/target["log"]).read_text(encoding="utf8"))
    files = [Path("runs/lidar_pi/fsd")/PureWindowsPath(f).name for f in trial["map_sources"]]
    real = build_real_map(files,vehicle=CFG)
    rows = []
    for delay in (2,3):
        for seed in args.seeds:
            row = simulate(real,goal,trial["vehicle_key"],seed,delay)
            print(row,flush=True)
            rows.append(row)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dict(simulation=True,source=args.trial,target=goal.to_dict(),
                                         trials=rows),ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    return int(not all(row["passed"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
