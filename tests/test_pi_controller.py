"""Hợp đồng điều khiển Wi-Fi, không mở SSH, USB hoặc luồng điều khiển xe."""
import math
from types import SimpleNamespace
import pytest

from autopark.application.pi_parking import PiParking, relative_goal
from autopark.application.parking_recovery import reframe
from autopark.bootstrap.cli import parse_args
from autopark.domain.types import Pose
from autopark.transport.pi_console import PiConsole, encode, remote_command, display_scan, scan_payload


def test_proof_expires_does_not_repeat_and_stop_cancels_queued_start():
    t = [0.]
    link = PiConsole(lambda: t[0])
    stale = link.challenge()
    t[0] += .21
    link.accept(dict(op="start", proof=stale))
    assert link.action() is None and not link.allowed()
    t[0] += .01
    # START không thể tự mở lại phiên đã mất liên lạc.
    link.accept(dict(op="start", ticket="one", proof=link.challenge()))
    assert link.action() is None and not link.allowed()
    link.accept(dict(op="plan", request_id="A", proof=link.challenge()))
    assert link.action()["op"] == "plan" and link.allowed()
    msg = dict(op="start", ticket="one", proof=link.challenge())
    link.accept(msg)
    link.accept(msg)
    assert link.allowed() and link.action() == msg and link.action() is None
    t[0] += .005
    link.accept(dict(op="start", proof=link.challenge()))
    link.accept(dict(op="stop"))
    assert link.action() is None and not link.allowed()
    t[0] += .01
    link.accept(dict(op="pulse", proof=link.challenge()))
    assert link.connected() and not link.allowed()
    t[0] += .01
    link.accept(dict(op="plan", proof=link.challenge()))
    assert link.action()["op"] == "plan" and link.allowed()
    t[0] += .251
    assert not link.allowed()


def test_stop_confirmation_tracks_only_the_last_cancellation():
    t = [1.]
    link = PiConsole(lambda: t[0])
    old = link.challenge()
    link.accept(dict(op="stop",stop_id="first"))
    link.accept(dict(op="stop",stop_id="second"))
    t[0] += .03
    b = dict(op="plan",request_id="B",goal=[-.6,.2,.1],proof=old)
    link.accept(b)
    assert link.stopped_id()=="second" and link.action() is None
    link.accept(dict(b,proof=link.challenge()))
    assert link.stopped_id() is None and link.action()["request_id"]=="B"
    link.accept(dict(op="stop",stop_id={"bad":True}))
    assert not link.allowed() and link.stopped_id() is None


def test_no_actuator_command_or_arbitrary_host():
    link = PiConsole()
    with pytest.raises(ValueError):
        link.accept(dict(op="throttle", effort=1., proof=link.challenge()))
    assert not link.allowed()
    args = parse_args(["--pi-fsd","--host","192.168.1.77"])
    assert args.pi_fsd and "xe@192.168.1.77" in remote_command(args.host)
    with pytest.raises(ValueError):
        remote_command("192.168.1.77 -o nope")


def test_no_telemetry_cannot_start_even_with_ticket():
    car = PiParking.__new__(PiParking)
    car.io = SimpleNamespace(connected=False, latest=lambda:None)
    car.loop = None
    car.locked = False
    car.ticket = "valid"
    with pytest.raises(RuntimeError):
        car.start("other", lambda:True)
    assert car.ticket == "valid"
    with pytest.raises(RuntimeError):
        car.start("valid", lambda:True)
    assert car.ticket is None


def test_wire_missing_ray_is_unknown():
    points = [[.01, None], [.1, .033]]
    scan = display_scan(points, 4.)
    assert math.isnan(scan.ranges_m[0])
    assert scan_payload(scan) == points
    assert b"null" in encode(points)
    with pytest.raises(ValueError):
        encode([math.nan])


@pytest.mark.parametrize("goal",[(0,0,0),(.76,-.52,math.pi/2),(-.8,.28,-.003)])
def test_goal_in_rear_axle_coordinates(goal):
    start = Pose(-.179,-.034,.02)
    end = relative_goal(start, goal)
    p = reframe(end, start, Pose(0.,0.,0.))
    assert (p.x,p.y,p.yaw) == pytest.approx(goal)
    for bad in (None, {}, [True,2.,3.], [0.,0.,math.inf], [1,2]):
        with pytest.raises(ValueError):
            relative_goal(start,bad)


def test_cancel_before_arm_and_disconnect_end_the_console():
    import io
    link = PiConsole()
    link.listen(io.BytesIO(encode({"op":"stop"})))
    assert link.closed.wait(1) and not link.allowed()


@pytest.mark.parametrize("rate", [10, 15, 20])
def test_local_window_covers_stationary_map_at_each_rate(rate):
    from autopark.transport.pi_devices import LocalScans
    n=0
    def read():
        nonlocal n
        n+=1
        if n>rate*7:
            raise EOFError("Hết dữ liệu thử")
        return display_scan([[0., 1.]],n/rate)
    samples=LocalScans(SimpleNamespace(t0=10.,read=read),lambda _:None)
    samples._read()
    frames=samples.window(10.,17.)
    assert 5.4<=frames[-1].stamp.t-frames[0].stamp.t<=6.
    assert frames[-1].stamp.t==17.
    assert samples.window(17.,17.)==[]


@pytest.mark.parametrize("cancel", [True, False])
def test_planning_keeps_ssh_alive_and_discards_cancelled_plan(cancel):
    from autopark.bootstrap.pi_parking import serve
    import json
    from threading import Event
    from time import monotonic

    conn=PiConsole()
    compute=Event()
    discarded=[]
    calls=[]
    poses=[display_scan([[0.,1.]],monotonic()-5.8)]
    scans=SimpleNamespace(stop=Event(), window=lambda after,now:poses+[display_scan([[0.,1.]],now)])
    io=SimpleNamespace(connected=True,hello=SimpleNamespace(boot_id=7),poll=lambda **kw:None,latest=lambda:None)
    session=SimpleNamespace(close=lambda:discarded.append(True))
    def prepare(*a,**k):
        def plan():
            assert compute.wait(2)
            return 1,session
        return plan
    def accept(real,planned,**kw):
        assert kw["permitted"]()
        assert planned is session
        calls.append("accepted")
    car=SimpleNamespace(io=io,after=0,loop=None,boot=7,source=None,locked=False,session=None,
                        ticket=None,replan=None,prepare=prepare,accept_plan=accept,
                        idle=lambda:True,ready=lambda:False)
    states=[]
    def write(data):
        msg=json.loads(data)
        states.append(msg)
        op="pulse"
        if len(states)==1:
            op="plan"
        elif len(states)==4:
            if cancel:
                op="stop"
            compute.set()
        elif len(states)>4 and not msg["planning"]:
            conn.closed.set()
        assert len(states)<25
        conn.accept(dict(op=op,proof=msg["proof"],goal=[.5,0.,0.],request_id="req1",stop_id="huy-A"))
    serve(car,scans,conn,SimpleNamespace(write=write,flush=lambda:None))
    assert all(m["planning"] and not m["can_plan"] and m["request_id"]=="req1" for m in states[1:4])
    assert bool(discarded) == cancel and bool(calls) != cancel
    assert not any(m.get("stop_id") for m in states[:-1])
    assert states[-1].get("stop_id") == ("huy-A" if cancel else None)


def test_transient_pose_failure_keeps_path_but_cannot_arm():
    car=PiParking.__new__(PiParking)
    car.ticket="p"
    car.loop=None
    car.idle=lambda:True
    car.ready=lambda:False
    with pytest.raises(RuntimeError):
        car.start("p",lambda:True)
    assert car.ticket=="p"


def test_swept_path_matches_exact_checks_on_random_obstacles():
    from autopark.geometry.footprint import path_clear,check_motion
    from autopark.domain.types import Bounds,Obstacle
    from autopark.storage.scenario_store import CONFIGS_DIR,load_vehicle_config
    import random
    rng=random.Random(1707)
    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    bounds=Bounds(-.55,-.55,.55,.55)
    verdicts=set()
    for n in range(60):
        x,y,yaw=rng.uniform(-.28,.28),rng.uniform(-.28,.28),rng.uniform(-3.1,3.1)
        poses=[Pose(x+i*.009,y+i*.003,yaw+i*.021) for i in range(19)]
        obs=[Obstacle("o",rng.uniform(-.4,.4),rng.uniform(-.4,.4),.12,.12,rng.random())]
        clearance=(0.,.035,.04)[n%3]
        exact=all(c.ok and c.min_clearance>=clearance
                  for c in (check_motion(cfg,a,b,obs,bounds) for a,b in zip(poses,poses[1:])))
        verdicts.add(exact)
        assert path_clear(cfg,poses,obs,bounds,clearance)==exact
    assert verdicts=={True,False}


def test_new_pulse_never_reactivates_old_lease_or_action():
    now = [1.]
    conn = PiConsole(lambda: now[0])
    conn.accept(dict(op="plan", request_id="A", proof=conn.challenge()))
    assert conn.action()["op"] == "plan"
    conn.accept(dict(op="start", proof=conn.challenge()))
    old = conn.lease()
    assert old()
    now[0] += .25
    assert not old()
    conn.accept(dict(op="pulse", proof=conn.challenge()))
    assert conn.allowed() and not old() and conn.action() is None
    new = conn.lease()
    assert new()
    conn.stop()
    now[0] += .01
    conn.accept(dict(op="plan", proof=conn.challenge()))
    assert conn.action() and conn.allowed() and not new()


@pytest.mark.parametrize("mode", ["slow", "stop", "lost", "expired_ticket", "wrong_ticket"])
def test_start_worker_keeps_pulses_and_exclusive_telemetry(mode):
    """Giả lập kiểm START lâu hơn hạn 250 ms, có cả mất mạng rồi kết nối lại."""
    from autopark.bootstrap.pi_parking import serve
    import json
    from threading import Event

    now = [10.]
    clock = lambda: now[0]
    conn = PiConsole(clock)
    release, inside = Event(), Event()
    polls, attempts, results = [], [], []
    def poll(**kw):
        assert not inside.is_set()
        polls.append(clock())
    def start(ticket, permitted):
        assert ticket == "active"
        inside.set()
        attempts.append(clock())
        try:
            assert release.wait(2)
            results.append(permitted())
            car.ticket = None
            raise RuntimeError("Đã kiểm thử START")
        finally:
            inside.clear()
    def accept(real, session, **kw):
        car.ticket = "active"
        car.session = SimpleNamespace(trajectory=SimpleNamespace(points=[],segments=[]),
                                      scenario=SimpleNamespace(goal=SimpleNamespace(pose=Pose(.5,0.,0.))))
        car.source = SimpleNamespace(latest=lambda:None,available=True)
    io = SimpleNamespace(connected=True, hello=SimpleNamespace(boot_id=8), poll=poll, latest=lambda:None)
    car = SimpleNamespace(io=io, after=0., loop=None, boot=8, source=None, locked=False, session=None,
                          ticket=None, replan=None, prepare=lambda *a, **k: lambda: (1, object()),
                          accept_plan=accept, start=start, idle=lambda:True, ready=lambda:bool(car.ticket))
    scans = SimpleNamespace(stop=Event(), window=lambda after,t: [display_scan([],t-5.6),display_scan([],t)])
    frames, busy = [], []
    def write(data):
        msg = json.loads(data)
        frames.append(msg)
        assert len(frames)<35
        now[0] += .01
        op = "pulse"
        if len(frames) == 1:
            op = "plan"
        elif msg["ready"]:
            if mode == "expired_ticket" and not any(f["ready"] for f in frames[:-1]):
                now[0] += .30
                return
            op = "start"
        elif msg["running"]:
            busy.append(clock())
            assert not msg["ready"] and not msg["ticket"] and not msg["can_plan"]
            if len(busy) == 2:
                if mode == "stop":
                    op = "stop"
                elif mode == "lost":
                    now[0] += .30
                    return
        elif results or (mode == "expired_ticket" and any(f["ready"] for f in frames[:-1])):
            conn.closed.set()
        if mode == "wrong_ticket" and sum(f["ready"] for f in frames)>2:
            conn.closed.set()
        ticket = "old" if mode == "wrong_ticket" else "active"
        conn.accept(dict(op=op,proof=msg["proof"],request_id="id",ticket=ticket,goal=[.5,0.,0.],review=msg["route"]))
        now[0] += .04
        if len(busy) >= 7:
            release.set()
    serve(car, scans, conn, SimpleNamespace(write=write,flush=lambda:None), clock)
    assert polls
    if mode in ("expired_ticket", "wrong_ticket"):
        assert not attempts
    else:
        assert len(attempts) == 1 and results == [mode == "slow"]
        assert busy[-1] - busy[0] > .25


@pytest.mark.parametrize("side", [-1, 1])
def test_parallel_rollout_keeps_room_and_respects_obstacles(side):
    """Đích kéo tay hai phía. Hộp chắn đích phải làm mọi nghiệm bị loại."""
    from dataclasses import replace
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.control.tracker import TrackerParams, TrajectoryTracker
    from autopark.control.steering_response import SteeringResponse
    from autopark.domain.types import Bounds, Obstacle, VehicleState
    from autopark.planning.c1_preview import C1Preview
    from autopark.planning.cand_maneuver_arcs import ParallelSetupParams, plan_parallel_setup
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config
    measured = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    cfg = replace(measured, max_steer=math.atan(measured.wheelbase/.92))
    start, goal = Pose(0.,0.,0.), Pose(-.8,side*.32,0.)
    bounds = Bounds(-1.8,-1.5,2.2,1.5)
    boxes = [Obstacle(str(i),-.7+i*.59,goal.y,.20,.15,0.) for i in (-1,1)]
    ctl = LidarThrottle()
    preview = C1Preview(measured,boxes,bounds,ctl,.25,preset_tolerance=TrackerParams().preset_tolerance)
    params = ParallelSetupParams(ctl.launch_stop_reserve_m+ctl.stop_band, preview, time_limit=3.)
    result = plan_parallel_setup(start,goal,cfg,boxes,bounds,params=params)
    assert result.ok
    path = result.trajectory
    assert path.end_pose.distance_to(goal)<1e-6 and abs(path.end_pose.heading_error_to(goal))<1e-6
    assert [path.points[i].direction for i,j in path.segments] == [1,-1,1]
    assert all(path.points[b].s-path.points[a].s > params.min_leg_m for a,b in path.segments)
    assert all(abs(pt.steer)<=cfg.max_steer for pt in path.points)
    assert not preview.first_conflict(path)
    tracker = TrajectoryTracker(path, measured, TrackerParams(reverse_load_reserve_m=params.min_leg_m))
    tracker.segment = path.n_cusps
    tracker.presetting = False
    tracker.turn_sample = object()
    tracker.forward_gains = (.49,.65)
    tracker._forward_response = SteeringResponse(measured.wheelbase)
    tracker._forward_response.gain = tracker.forward_gains[0 if side>0 else 1]
    def correction(speed, remaining):
        state = VehicleState(start,speed,side*math.radians(17.5),.1)
        return side * tracker._adjustment_steer(state,side*math.radians(12.),side*measured.max_steer,remaining,1)
    assert correction(.09,.15)>math.radians(17.5)
    assert correction(0.,.15)<=math.radians(17.5)
    assert correction(.09,0.)<=math.radians(17.5)
    blocked = boxes + [Obstacle("chắn",goal.x,goal.y,.2,.2,0.)]
    assert not plan_parallel_setup(start,goal,cfg,blocked,bounds,params=params).ok


def test_stationary_scan_at_grid_boundary_and_actual_motion():
    """Cùng cảnh sau khi khựng. Không coi nhiễu ô lưới là xe đang lăn."""
    from dataclasses import replace
    from autopark.application.pi_parking import verify_capture
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Scenario
    from autopark.lidar.pose_config import load_lidar_pose_config
    from autopark.lidar.synthetic import SyntheticScanner
    c = load_lidar_pose_config()
    start = c.mount.vehicle_pose(Pose(0.,0.,0.))
    bounds = Bounds(-1.8,-1.5,2.2,1.5)
    boxes = [Obstacle(str(i),*start.to_world(.6,i*.27),.2,.15,start.yaw) for i in (-1,1)]
    world = Scenario("Kiểm vị trí C1",bounds,start,ParkingGoal(start),boxes)
    scanner = SyntheticScanner(world,replace(c.sim,noise_m=.003,dropout=.03,seed=2),c.mount)
    def scan(i,x=.112,angle=0.):
        pose = Pose(*start.to_world(x,0.),start.yaw+angle)
        a,r = scanner.scan(pose)
        return LidarScan(SourceStamp("pi_lidar",i/10.,True,"lidar"),tuple(a),tuple(r))
    fixed = [scan(i) for i in range(10)]
    verify_capture(fixed)
    for step in (scan(10,.15),scan(10,angle=math.radians(-3.5))):
        with pytest.raises(ValueError,match="đứng yên"):
            verify_capture([*fixed[:2],step])


@pytest.mark.parametrize("direction,intent", [(1,"forward"),(-1,"reverse")])
def test_replan_keeps_direction_for_small_change_of_c1_origin(direction, intent):
    """Tư thế sau lần khựng. Cần giữ đích gốc kể cả với độ lệch ngang 0,42 mm."""
    from dataclasses import replace
    from autopark.domain.types import Bounds, Obstacle
    from autopark.planning import cand_maneuver_arcs as arcs
    from autopark.planning.route_intent import route_matches
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config
    cfg = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    cfg = replace(cfg,max_steer=math.atan(cfg.wheelbase/.92))
    bounds = Bounds(-1.8,-1.5,2.2,1.5)
    start = Pose(-.1793675,-.033575,.01989675)
    goal = Pose(*start.to_world(direction*.39176355,-.00042166),start.yaw-.00014492)
    boxes = [Obstacle(str(i),*start.to_world(direction*.49,i*.295),.20,.15,start.yaw) for i in (-1,1)]
    result = arcs.plan(start,goal,cfg,boxes,bounds,params=arcs.ArcParams(intent))
    assert result.ok and route_matches(intent,result.trajectory)
    assert max(abs(p.steer) for p in result.trajectory.points)<math.radians(1.)
    assert result.trajectory.end_pose.distance_to(goal)<1e-6
    assert abs(result.trajectory.end_pose.heading_error_to(goal))<1e-6
    other = "forward" if direction<0 else "reverse"
    assert not arcs.plan(start,goal,cfg,boxes,bounds,params=arcs.ArcParams(other)).ok


def test_recovery_waits_for_zero_only_at_original_stop():
    from dataclasses import replace
    from autopark.application.parking_recovery import ReplanTicket
    from autopark.application.pi_parking import AwaitingStandstill
    from autopark.application.vehicle_link import PoseSample
    from autopark.domain.types import ParkingGoal
    start = Pose(.12,.34,0.)
    req = ReplanTicket(("pi",1),1,8,25.,start,ParkingGoal(Pose(.6,.3,0.)),None,"forward",10.)
    car = PiParking.__new__(PiParking)
    car.loop, car.ticket, car.real = None, None, SimpleNamespace(start=start)
    car.after, car.clock, car.idle = 10., lambda:16., lambda:True
    car.io = SimpleNamespace(now=lambda:16.)
    sample = PoseSample(start,15.95,"lidar_c1_localize",False,longitudinal_mps=.002)
    car.source = SimpleNamespace(latest=lambda:sample,config=SimpleNamespace(max_pose_age_s=.25),
                                 closed=False,worker_error=None)
    scans = [display_scan([],10.1+i/10.) for i in range(60)]
    with pytest.raises(AwaitingStandstill):
        car.prepare(scans,[.48,-.04,0.])
    # Pi chỉ kiểm việc đứng yên trên bản đồ đã giữ. Vé lập lại đường
    # còn kiểm riêng vị trí dừng và hạn tại phía yêu cầu.
    assert req.deadline==25. and car.ticket is None
    assert not req.at_capture(sample,16.,.25)
    sample = replace(sample,longitudinal_mps=0.)
    assert car.parked_pose() == start and req.at_capture(sample,16.,.25)
    assert not req.at_capture(replace(sample,t=25.02,longitudinal_mps=0.),25.03,.25)
    sample = replace(sample,pose=Pose(.14,.34,0.))
    assert not req.same_stop(sample,16.,.25)
    assert not req.at_capture(sample,16.,.25)
    car.io.now=lambda:25.1
    assert car.parked_pose() is None


@pytest.mark.parametrize("side",[-1,1])
@pytest.mark.parametrize("margin",[.060,.024,.018,.0209])
def test_parallel_reentry_checks_clearance_without_changing_target(side,margin):
    """Khựng khi đã xoay hơn 6°. Giữ đúng mốc chấm và khoảng hở 3 cm."""
    from dataclasses import replace
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.control.tracker import TrackerParams
    from autopark.domain.types import Bounds, Obstacle,Pose
    from autopark.geometry.footprint import check_pose,path_clear
    from autopark.planning.c1_preview import C1Preview
    from autopark.planning.cand_maneuver_arcs import ParallelSetupParams,plan_parallel_setup
    from autopark.storage.scenario_store import CONFIGS_DIR,load_vehicle_config
    measured=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    cfg=replace(measured,max_steer=math.atan(measured.wheelbase/.92))
    start=Pose(0.,0.,0.)
    goal=Pose(-.86555,side*.22183,math.radians(6.14)*side)
    bounds=Bounds(-1.8,-1.5,2.2,1.5)
    boxes=[Obstacle(str(i),*goal.to_world(.10+i*.59,0.),.20,.15,goal.yaw) for i in (-1,1)]
    edge=(.24,side*(.09+margin))
    if margin==.0209:
        # Chỉ còn khoảng trống theo đường chéo ở góc mũi.
        offset=margin/math.sqrt(2)
        edge=(.257+offset,side*(.09+offset))
    boxes.append(Obstacle("khuat",*goal.to_world(*edge),.02,.02,goal.yaw,"unknown"))
    ctl=LidarThrottle()
    preview=C1Preview(measured,boxes,bounds,ctl,.25,preset_tolerance=TrackerParams().preset_tolerance)
    params=ParallelSetupParams(ctl.launch_stop_reserve_m+ctl.stop_band,preview,time_limit=3.,tolerance_xy=.05)
    result=plan_parallel_setup(start,goal,cfg,boxes,bounds,params=params)
    assert check_pose(cfg,goal,boxes,bounds).min_clearance == pytest.approx(margin)
    if margin < .02:
        assert result.status == "NO_PATH"
        return
    assert result.ok
    path=result.trajectory
    assert path.goal == goal and path.n_cusps == 1
    assert goal.distance_to(path.end_pose) == pytest.approx(.01 if margin < .03 else 0.,abs=1e-8)
    assert abs(goal.heading_error_to(path.end_pose)) < 1e-8
    if margin==.0209:
        dx,dy=goal.to_body(path.end_pose.x,path.end_pose.y)
        assert abs(dx)==pytest.approx(abs(dy)) and dx<0 and dy*side<0
    assert path_clear(cfg,[p.pose for p in path.points],boxes,bounds,.03)
    assert preview.first_conflict(path) is None
    if margin < .03:
        strict=replace(params,tolerance_xy=.01)
        assert not plan_parallel_setup(start,goal,cfg,boxes,bounds,params=strict).ok


@pytest.mark.parametrize("direction",[-1,1])
def test_early_stall_requires_new_stationary_scans_and_previous_motion(direction):
    from autopark.control import ControlStop
    from autopark.control.lidar_throttle import LidarThrottle
    drive = LidarThrottle.parking((direction,))
    def tick(t, velocity, *, stamp=None, left=.50):
        stamp=t if stamp is None else stamp
        return drive.update(.1*direction,velocity*direction,left,t,stationary=velocity==0.,
                            speed_sample_t=stamp,launch_sample_t=stamp,raw_pose=Pose(direction*(.532-left),0.,0.))
    # Khởi hành có thể cần vài vòng. Chưa lăn thì không chốt khựng sớm.
    for t in (0.,.1,.2,.3):
        tick(t,0.,left=.532)
    for t, left in ((.4,.524),(.5,.516),(.6,.508)):
        tick(t,.08,left=left)
    assert drive.leg_moved
    tick(.7,0.)
    tick(.8,0.)
    # Giữ nguyên cùng mẫu trên ba nhịp không được tính thành ba vòng.
    for t in (.82,.84,.86):
        tick(t,0.,stamp=.8)
    # Vẫn đang bò. Cửa sổ đứng yên phải tính lại từ đầu.
    tick(.90,.004)
    tick(1.,0.)
    tick(1.1,0.)
    with pytest.raises(ControlStop) as stop:
        tick(1.2,0.)
    assert stop.value.code=="C1_NO_PROGRESS" and "nhiều vòng" in str(stop.value)


@pytest.mark.parametrize("change",["reverse","progress","braking","gap","neutral","no_pose","slide","yaw"])
def test_stall_window_does_not_mask_other_events(change):
    from autopark.control import ControlStop
    from autopark.control.lidar_throttle import LidarThrottle
    drive=LidarThrottle.parking((-1,))
    def tick(t,v=0.,left=.5):
        pose=Pose(left,0.,0.)
        if t==.5:
            pose={"no_pose":None,"slide":Pose(left,.006,0.),"yaw":Pose(left,0.,.03)}.get(change,pose)
        return drive.update(-.10,v,left,t,stationary=v==0.,speed_sample_t=t,launch_sample_t=t,
                            raw_pose=pose,neutral_feedback=change=="neutral" and t==.5)
    for t,left in ((0.,.516),(.1,.508),(.2,.50)):
        tick(t,-.08,left)
    assert drive.leg_moved
    tick(.3)
    tick(.4)
    assert drive._stall_window[2] == 2
    if change=="reverse":
        with pytest.raises(ControlStop) as error:
            tick(.5,.029)
        assert error.value.code=="C1_WRONG_DIRECTION"
    else:
        tick(.61 if change=="gap" else .5,left={"progress":.49,"braking":.16}.get(change,.5))


def test_superseded_goal_cancels_lease_and_never_replays_stale_actions():
    clock=[10.]
    wire=PiConsole(lambda:clock[0])
    def submit(op,**kwargs):
        clock[0]+=.01
        wire.accept(dict(op=op,proof=wire.challenge(),**kwargs))
    submit("plan",request_id="A",goal=[.42,0.,0.])
    assert wire.action()["request_id"]=="A"
    permit=wire.lease()
    submit("start",request_id="A",ticket="a")
    submit("plan",request_id="B",goal=[-.7,.1,.2])
    assert not permit() and wire.action()["request_id"]=="B"
    second=wire.lease()
    submit("plan",request_id="A",goal=[.42,0.,0.])
    assert wire.action() is None and second() and not permit()
    with pytest.raises(ValueError):
        submit("plan",request_id="B",goal=[.42,0.,0.])
    assert not second()


def test_review_bound_to_exact_path_and_challenge():
    from autopark.transport.pi_console import plan_digest
    conn=PiConsole()
    a={"goal":[0.,.2,.1],"legs":[[1,[[0.,0.],[.2,.1]]]]}
    b={"goal":a["goal"],"legs":[[-1,[[0.,0.],[-.2,.1]]]]}
    key=plan_digest("A","one",a)
    assert len({key,plan_digest("A","one",b),plan_digest("A","two",a),plan_digest("B","one",a)})==4
    conn.accept(dict(op="pulse",proof=conn.challenge(None),review=key))
    assert not conn.reviewed(key)
    conn.accept(dict(op="pulse",proof=conn.challenge(key),review=plan_digest("A","one",b)))
    assert not conn.reviewed(key)
    conn.accept(dict(op="pulse",proof=conn.challenge(key),review=key))
    assert conn.reviewed(key)
    conn.stop()
    assert not conn.reviewed(key)


def test_goal_replacement_while_planning_discards_old_worker():
    from autopark.bootstrap.pi_parking import serve
    from threading import Event
    from time import monotonic
    import json
    link=PiConsole()
    release=Event()
    discarded,accepted,requests=[],[],[]
    def prepare(frames,goal,**kwargs):
        requests.append(goal[0])
        def compute():
            assert release.wait(2.)
            return goal[0],SimpleNamespace(close=lambda:discarded.append(goal[0]))
        return compute
    def accept(real,session,**kwargs):
        assert kwargs["permitted"]()
        accepted.append(real)
    car=SimpleNamespace(io=SimpleNamespace(connected=True,hello=SimpleNamespace(boot_id=1),poll=lambda **kw:None,latest=lambda:None),
                        after=0.,loop=None,boot=1,source=None,locked=False,session=None,ticket=None,replan=None,
                        prepare=prepare,accept_plan=accept,idle=lambda:True,ready=lambda:False)
    scans=SimpleNamespace(stop=Event(),window=lambda after,t:[display_scan([],t-5.8),display_scan([],t)])
    steps=[]
    def write(data):
        msg=json.loads(data)
        steps.append(msg)
        assert len(steps)<40
        packet=dict(op="pulse",proof=msg["proof"])
        if len(steps)==1:
            packet.update(op="plan",request_id="A",goal=[.45,0.,0.])
        elif len(steps)==3:
            packet.update(op="plan",request_id="B",goal=[-.5,.1,.3])
        link.accept(packet)
        if len(steps)==12:
            # Worker A trả kết quả sau hơn 200 ms. Màn hình đã
            # gửi B và vẫn giữ liên lạc trong suốt thời gian này.
            release.set()
        if accepted:
            link.closed.set()
    serve(car,scans,link,SimpleNamespace(write=write,flush=lambda:None))
    assert requests==[.45,-.5] and discarded==[.45] and accepted==[-.5]
    assert steps[-1]["request_id"]=="B"


@pytest.mark.parametrize("side",[-1,1])
@pytest.mark.parametrize("orientation",[0.,1.21])
def test_off_axis_pair_changes_curvature_without_changing_goal(side,orientation):
    """Cùng mục tiêu tương đối, đổi cả hướng phòng lẫn phía ô."""
    from dataclasses import replace
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.control.tracker import TrackerParams
    from autopark.domain.types import Bounds, Obstacle
    from autopark.geometry.footprint import path_clear
    from autopark.planning.c1_preview import C1Preview
    from autopark.planning.cand_maneuver_arcs import ArcParams,plan
    from autopark.storage.scenario_store import CONFIGS_DIR,load_vehicle_config
    measured=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    cfg=replace(measured,max_steer=math.atan(measured.wheelbase/.92))
    start=Pose(.2,-.16,orientation)
    goal=Pose(*start.to_world(.423,-.013*side),orientation+math.radians(3.1)*side)
    bounds=Bounds(-2.,-2.,2.,2.)
    obs=[Obstacle("goc",*start.to_world(.49,-.20*side),.12,.02,orientation)]
    preview=C1Preview(measured,obs,bounds,LidarThrottle(),.25,preset_tolerance=TrackerParams().preset_tolerance)
    base=plan(start,goal,cfg,obs,bounds,params=ArcParams("aligned"))
    assert base.ok and preview.first_conflict(base.trajectory)
    result=plan(start,goal,cfg,obs,bounds,params=ArcParams("aligned",preview=preview))
    assert result.ok and preview.first_conflict(result.trajectory) is None
    traj=result.trajectory
    assert traj.goal==goal and traj.end_pose.distance_to(goal)<1e-6
    assert abs(traj.end_pose.heading_error_to(goal))<1e-6
    assert len({round(abs(pt.steer),6) for pt in traj.points})==2
    assert all(pt.direction==1 and abs(pt.steer)<=cfg.max_steer for pt in traj.points)
    assert path_clear(cfg,[p.pose for p in traj.points],obs,bounds,0.)


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("rolling", [False, True])
@pytest.mark.parametrize("crossing", ["heading","lateral"])
def test_reverse_launch_stays_aligned_across_deadband(side, rolling, crossing):
    """C1 dao động quanh 2° hoặc 1 cm khi chuẩn bị lùi sau đổi chiều."""
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.control.tracker import TrackerParams, TrajectoryTracker
    from autopark.domain.types import VehicleState
    from autopark.planning.trajectory import Trajectory, TrajectoryPoint
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config
    from autopark.simulation.vehicle import integrate_bicycle

    cfg = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    nominal = side*math.radians(9.565)
    origin = Pose(0.,0.,0.)
    lead = [TrajectoryPoint(Pose(-.4,0.,0.),1,0.,0.,0.,0),
            TrajectoryPoint(origin,1,0.,.4,0.,0)]
    arc = [TrajectoryPoint(integrate_bicycle(origin,-.1,nominal,i*.1,cfg.wheelbase),
                           -1,nominal,.4+.01*i,.108,1) for i in range(129)]
    path = Trajectory(lead+arc,arc[-1].pose,[(0,1),(2,130)],rolling_turns=rolling)
    ctl = LidarThrottle.parking((1,-1))
    params = TrackerParams(reverse_load_reserve_m=ctl.launch_stop_reserve_m)
    tracker = TrajectoryTracker(path,cfg,params)
    tracker.segment,tracker.index = 1,2
    tracker.reverse_gains=(.63,.95)
    steer = nominal
    angles=[]
    for i in range(35):
        sign = 1 if i//5%2==0 else -1
        angle = (2.+sign*.005) if crossing=="heading" else 1.
        offset = (.01+sign*.00005) if crossing=="lateral" else .0016
        pose = Pose(0.,-side*offset,side*math.radians(angle))
        tracker.turn_sample = (i//5*.1,pose,0.,steer,None)
        out = tracker.update(VehicleState(pose,0.,steer,i*.02))
        assert out.heading_error==pytest.approx(-side*math.radians(angle))
        assert out.lateral_error==pytest.approx(-side*offset)
        angles.append(math.degrees(side*out.target_steer))
        steer=out.target_steer
    assert max(angles)-min(angles) < .2, angles
    assert out.phase=="TRACK" and out.target_speed<0.


@pytest.mark.parametrize("degrees",[89.999,90.,90.001,103.,115.])
@pytest.mark.parametrize("direction",[-1,1])
@pytest.mark.parametrize("side",[-1,1])
def test_tangents_past_right_angle_in_rotated_map(degrees,direction,side):
    """Giữ cùng đường hình học khi phản chiếu và xoay qua biên ±π."""
    from dataclasses import replace
    from autopark.domain.types import Bounds, Obstacle
    from autopark.geometry.footprint import path_clear
    from autopark.planning import portfolio
    from autopark.planning.cand_maneuver_arcs import plan_tangent_bend, ParkingArcParams
    from autopark.storage.scenario_store import CONFIGS_DIR,load_vehicle_config
    measured=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    cfg=replace(measured,max_steer=math.atan(measured.wheelbase/.92))
    a=math.radians(degrees)
    start=Pose(.12,-.05,2.65*side)
    lead,tail,radius=.18,.35,1.20
    x=direction*(lead+radius*math.sin(a)+tail*math.cos(a))
    y=side*(radius*(1-math.cos(a))+tail*math.sin(a))
    goal=Pose(*start.to_world(x,y),start.yaw+side*direction*a)
    bounds=Bounds(-4.,-4.,4.,4.)
    params=ParkingArcParams(.22,entry_direction=direction)
    result=plan_tangent_bend(start,goal,cfg,[],bounds,params)
    assert result.ok, result.message
    tr=result.trajectory
    assert tr.end_pose.distance_to(goal)<1e-6 and abs(tr.end_pose.heading_error_to(goal))<1e-6
    assert all(pt.direction==direction and abs(pt.steer)<=cfg.max_steer+1e-9 for pt in tr.points)
    assert not plan_tangent_bend(start,goal,cfg,[],bounds,replace(params,entry_direction=-direction)).ok
    assert path_clear(cfg,[p.pose for p in tr.points],[],bounds,0.)
    box=Obstacle("chan",goal.x,goal.y,.20,.18,goal.yaw)
    assert not plan_tangent_bend(start,goal,cfg,[box],bounds,params).ok
    p=portfolio.PortfolioParams(prefer_aligned=True,prefer_reverse_corner=True,
                                min_planning_radius_m=.92,verify=False,max_cusps=0)
    choice=portfolio.plan(start,goal,measured,[],bounds,p)
    assert choice.ok and choice.trajectory.rolling_turns and not choice.trajectory.n_cusps


def test_planning_timeslice_is_local_and_respects_deadline(monkeypatch):
    """Thời gian nhường CPU vẫn nằm trong ngân sách, không chạm vòng lái."""
    from autopark.domain import computation as c
    now, waits = [0.], []
    def release(delay):
        waits.append(delay)
        now[0] += delay
    monkeypatch.setattr(c,"time",SimpleNamespace(perf_counter=lambda:now[0],sleep=release))
    budget=c.ComputationControl()
    with c.planning_timeslice():
        nested = budget.with_timeout(.020)
        now[0]=.007
        nested.check()
        assert not waits
        now[0]=.011
        nested.check()
        assert len(waits)==1
        now[0]=.01999
        with pytest.raises(c.ComputationTimedOut):
            budget.with_timeout(.00001).check()
    now[0]=.050
    budget.check()
    assert len(waits)==2


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("degrees", [15., 17., 20.])
def test_straight_runout_reserves_braking_and_preserves_original_target(direction, side, degrees):
    """Góc hộp sát đích. Cả hai chiều và hai bên dùng chung hàm nối."""
    from dataclasses import replace
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.control.tracker import TrackerParams
    from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Scenario
    from autopark.geometry.footprint import path_clear
    from autopark.planning import cand_maneuver_arcs as arcs
    from autopark.planning.c1_preview import C1Preview
    from autopark.planning.slot_finder import wide_limits
    from autopark.simulation.rollout import rollout
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config

    cfg = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    model = replace(cfg, max_steer=math.atan(cfg.wheelbase/1.17))
    bounds = Bounds(-3., -3., 3., 3.)
    start = Pose(.12, -.08, 2.98)
    a = math.radians(degrees)
    x, y = direction*.56*math.sin(a)/a, side*.56*(1-math.cos(a))/a
    goal = Pose(*start.to_world(x,y), start.yaw+direction*side*a)
    overhang = cfg.rear_overhang if direction < 0 else cfg.wheelbase+cfg.front_overhang
    corner = goal.to_world(direction*(.054+overhang), -side*.101)
    obs = [Obstacle("goc", *corner, .04, .02, start.yaw)]
    ctl = LidarThrottle()
    preview = C1Preview(cfg, obs, bounds, ctl, .25, preset_tolerance=TrackerParams().preset_tolerance)
    params = arcs.SetupParams(ctl.launch_stop_reserve_m+ctl.stop_band,preview,tolerance_xy=.05)
    assert not preview.straight_finish_clear(goal, direction, boosted=True)
    result = arcs.plan_straight_runout(start, goal, model, obs, bounds, params)
    assert result.ok, result.message
    tr = result.trajectory
    assert tr.goal == goal and tr.end_pose.distance_to(goal) <= .01000001
    # Cùng độ lệch cho phép, giữ khoảng dọc khi có lối sát góc hộp.
    dx, dy = goal.to_body(tr.end_pose.x, tr.end_pose.y)
    assert abs(dx) < abs(dy)
    assert abs(tr.end_pose.heading_error_to(goal)) < 1e-8
    assert [tr.points[i].direction for i,_ in tr.segments] == [-direction,direction]
    assert all(tr.points[j].s-tr.points[i].s > params.min_leg_m for i,j in tr.segments)
    assert preview.first_conflict(tr) is None and preview.straight_finish_clear(tr.end_pose, direction)
    assert path_clear(cfg, [p.pose for p in tr.points], obs, bounds, preview.limits.margin_m)
    last = max(p.s for p in tr.points if abs(p.steer) > .0005)
    assert tr.length-last >= preview.straight_runout()-1e-6
    assert tr.terminal_brake.max_lead_m+tr.end_pose.distance_to(goal) <= .05000001
    scene = Scenario("C1",bounds,start,ParkingGoal(goal),obs,maneuver=wide_limits(bounds))
    rep = rollout(scene,cfg,tr).report
    assert rep.completed and rep.position_error <= .05 and abs(rep.heading_error) <= math.radians(5)
    # Không mở đường khi hộp che đích hoặc vị trí xuất phát.
    for pose in (goal,start):
        blocked = obs+[Obstacle("chan",pose.x,pose.y,.18,.18,pose.yaw)]
        assert not arcs.plan_straight_runout(start,goal,model,blocked,bounds,params).ok


@pytest.mark.parametrize("direction", [-1, 1])
def test_terminal_brake_only_releases_throttle_on_final_straight(direction):
    from autopark.control.tracker import TrajectoryTracker, TrackerParams
    from autopark.domain.types import VehicleState
    from autopark.planning.trajectory import TrajectoryPoint, Trajectory, TerminalBrake
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config

    cfg = load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    params = TrackerParams(stop_distance=.025, hold_final_stop=True, braking_latency_s=.25,
                           preset_steer=False)
    def command(remaining=.037, speed=.11, steer=0., future_turn=False, earlier_leg=False):
        pts=[TrajectoryPoint(Pose(direction*i/100,0.,0.),direction,
                             steer if i==49 and future_turn else 0.,i/100,.07,0) for i in range(51)]
        segments=[(0,50)]
        if earlier_leg:
            pts.extend([TrajectoryPoint(pts[50].pose,-direction,0.,.5,0.,1),
                        TrajectoryPoint(Pose(0.,0.,0.),-direction,0.,1.,0.,1)])
            segments.append((51,52))
        tr=Trajectory(pts,pts[-1].pose,segments,terminal_brake=TerminalBrake(.25,.04))
        tracker=TrajectoryTracker(tr,cfg,params)
        pose=Pose(direction*(.50-remaining),0.,0.)
        state=VehicleState(pose,direction*speed,0. if future_turn else steer,.2)
        tracker.turn_sample=(state.t,pose,state.speed,state.steer,None)
        return tracker, tracker.update(state)
    tracker, out=command()
    assert out.target_speed == 0. and not out.done and tracker._holding_stop
    for kwargs in (dict(remaining=.045),dict(speed=.05),dict(steer=.12),
                   dict(steer=.12,future_turn=True),dict(earlier_leg=True)):
        _, out=command(**kwargs)
        assert out.target_speed*direction>0. and not out.done


@pytest.mark.parametrize("end", ["start","goal"])
def test_exclude_impossible_clearance_before_enumeration(end):
    """Không dựng hàng loạt cung nếu hai đầu không đủ lề ưu tiên."""
    from autopark.domain.types import Bounds, Obstacle
    from autopark.geometry.footprint import check_pose, path_clear
    from autopark.planning import cand_maneuver_arcs as arcs
    from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config

    cfg=load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json")
    bounds=Bounds(-2.,-1.,2.,1.)
    start,goal=Pose(0.,0.,0.), Pose(.75,0.,0.)
    x = -cfg.rear_overhang-.035-.01 if end=="start" else goal.x+cfg.wheelbase+cfg.front_overhang+.035+.01
    obs=[Obstacle("sat",x,0.,.02,.04,0.)]
    endpoint=start if end=="start" else goal
    assert check_pose(cfg,endpoint,obs,bounds).min_clearance==pytest.approx(.035)
    def candidates():
        raise AssertionError("Không thể đạt khoảng hở 4 cm")
        yield
    params=arcs.ParkingArcParams(.22)
    assert not arcs._checked_entry(start,goal,cfg,obs,bounds,params,candidates(),clearance=.04).ok
    result=arcs._checked_entry(start,goal,cfg,obs,bounds,params,[(0.,[(.75,0.)])],clearance=.03)
    assert result.ok and path_clear(cfg,[p.pose for p in result.trajectory.points],obs,bounds,.03)
    crossing=obs+[Obstacle("giua",.4,0.,.02,.2,0.)]
    assert not arcs._checked_entry(start,goal,cfg,crossing,bounds,params,[(0.,[(.75,0.)])]).ok


@pytest.mark.parametrize("failure", [None, "loop", "close"])
def test_full_gc_deferred_only_during_pi_control(monkeypatch, failure):
    import gc
    from autopark.application import pi_parking

    saved = gc.get_threshold()
    limits = list(saved)
    monkeypatch.setattr(pi_parking.gc, "get_threshold", lambda: tuple(limits))
    monkeypatch.setattr(pi_parking.gc, "set_threshold", lambda *values: limits.__setitem__(slice(None), values))
    monkeypatch.setattr(pi_parking.gc, "isenabled", lambda: True)
    car = PiParking.__new__(PiParking)
    car._gc_settings = None
    car.clock = lambda: 1.
    car.receipt = {"neutral_confirmed": True}
    def check(stage):
        assert tuple(limits[:2]) == saved[:2] and limits[2] > saved[2]
        if failure == stage:
            raise RuntimeError("Lỗi mô phỏng")
    car.loop = SimpleNamespace(finish=lambda: check("loop"))
    car.session = SimpleNamespace(run_link=SimpleNamespace(close=lambda: check("close")))
    car._defer_full_collection()
    car._defer_full_collection()
    if failure:
        with pytest.raises(RuntimeError, match="Lỗi mô phỏng"):
            car.finish()
    else:
        car.finish()
    assert car.loop is None and tuple(limits) == saved
    assert car._gc_settings is None


def test_pi_waits_for_tracking_window_before_accepting_start():
    from collections import deque
    from autopark.application.fsd_localization import FsdPoseSource

    src = FsdPoseSource.__new__(FsdPoseSource)
    src._latencies = deque(maxlen=20)
    src._late_at = None
    src.perf = lambda: 5.
    src.full_start_window = True
    health = []
    estimator = SimpleNamespace(history=[], armed=False, health=lambda *a, **kw:(health, []))
    track = SimpleNamespace(a_window="track")
    estimator.history = [track]*5
    assert src._start_health(estimator, [])[0]
    estimator.history = [SimpleNamespace(a_window="init")]+[track]*19
    assert src._start_health(estimator, [])[0]
    estimator.history.append(track)
    assert not src._start_health(estimator, [])[0]
    health.append("Vượt ngưỡng trễ")
    assert src._start_health(estimator, [])[0] == health
    health.clear()
    estimator.history = [track]*5
    src.full_start_window=False
    assert not src._start_health(estimator, [])[0]
