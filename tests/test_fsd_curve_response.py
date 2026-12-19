"""Đối chứng trên dữ liệu C1 trước khi khựng ở cung lùi lúc 09:15."""
import math
from types import SimpleNamespace

import pytest

from autopark.application.session import SessionState
from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.steering_response import SteeringResponse
from autopark.domain.types import Pose, VehicleState
from autopark.simulation.vehicle import integrate_bicycle
from tests.test_c1_pose_handoff import rig
from tests.test_fsd_c1_drive import CFG
from tests.test_reverse_curve_control import turn, launch, tick


@pytest.mark.parametrize("gain", [.63, .72, .85, 1.])
@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("direction", [-1, 1])
def test_learns_curvature_instead_of_fixing_one_gain(gain, side, direction):
    response = SteeringResponse(CFG.wheelbase)
    nominal = side * math.radians(10.75)
    actual = math.atan(gain * math.tan(nominal))
    pose = Pose(0., 0., math.pi - .02)
    for i in range(100):
        state = VehicleState(pose, direction*.1, nominal, i*.02)
        ff = response.correct(state, nominal, direction)
        pose = integrate_bicycle(pose, direction*.1, actual, .02, CFG.wheelbase)
    assert response.gain == pytest.approx(gain, abs=.015)
    assert math.tan(ff)*gain == pytest.approx(math.tan(nominal), abs=.005)
    stopped = VehicleState(pose, 0., nominal, 2.)
    assert response.correct(stopped, nominal, direction) == nominal
    response.reset()
    assert response.gain == 1.


def test_raw_0915_falling_speed_keeps_old_limits():
    # Tâm trục sau trước ngoại suy, mỗi dòng đúng một vòng C1.
    poses = [(4.84112, -473.944, -28.534, -10.164),
             (4.94150, -482.613, -27.350, -10.774),
             (5.03924, -490.383, -25.905, -11.216),
             (5.13969, -496.318, -25.339, -11.593),
             (5.23763, -499.829, -24.982, -11.845)]
    ctl = LidarThrottle.parking((-1, 1, -1))
    ctl.update(-.03, 0., .843, 4.7, stationary=True, speed_sample_t=4.65, launch_sample_t=4.65)
    for i, ((stamp, x, y, yaw), speed) in enumerate(zip(poses, [.07793,.08254,.08406,.08173,.0726])):
        now = stamp + .06
        u = ctl.update(-.1, -speed, .4, now, stationary=False, speed_sample_t=stamp, launch_sample_t=stamp)
        a = math.radians(20.)
        p = Pose(x/1000, y/1000, math.radians(yaw))
        baseline = u + (.1-speed)/.04 * (5/6)**2 * (3-2*5/6) * (-.66-u)
        v = ctl.reverse_curve_fraction(u, -.1, -speed, a, .4, now, stamp, raw_pose=p)
        if i < 3:
            assert v == pytest.approx(baseline)
        else:
            assert -.66 <= v < baseline
            assert 0. < ctl.curve_drop_mps <= .02
    stale = ctl.update(-.1, -speed, .4, stamp+.153, stationary=False, speed_sample_t=stamp)
    assert ctl.reverse_curve_fraction(stale,-.1,-speed,a,.4,stamp+.153,stamp,
                                      previous=v,raw_pose=p) == stale
    assert abs(stale) <= .52


@pytest.mark.parametrize("problem", ["jump", "side", "repeat", "reverse", "creep", "missing", "gap"])
def test_noise_or_age_does_not_trigger_fast_signal(problem):
    ctl = LidarThrottle.parking((-1, 1, -1))
    for i, x in enumerate([0., -.009, -.017, -.022]):
        stamp, pose = i/10, Pose(x,0.,0.)
        if i == 3:
            stamp = {"repeat": .2, "gap": .4}.get(problem, stamp)
            pose = {"side": Pose(x,.01,0.), "jump": Pose(-.07,0.,0.), "reverse": Pose(-.016,0.,0.),
                    "creep": Pose(-.018,0.,0.), "missing": None}.get(problem, pose)
        assert ctl._curve_drop(stamp,pose,.085) == 0.


def test_0915_wait_never_uses_queued_or_expired_scan(rig, monkeypatch):
    src = rig.source
    stamp = src.latest().t
    monkeypatch.setattr(src, "threaded", True)
    assert src.active_successor(stamp,.12,.15) is None
    monkeypatch.setattr(src, "_processing_t", stamp - src._io_offset - .1)
    monkeypatch.setattr(src, "_processing_done", object())
    assert src.active_successor(stamp,.12,.15) is None
    monkeypatch.setattr(src, "_processing_t", stamp - src._io_offset + .1)
    rig.port.advance(230)
    assert src.active_successor(stamp,.12,.15) is None


@pytest.mark.parametrize("age,delay", [(119, 3), (145, 6)])
def test_assist_age_checked_at_dispatch(turn, monkeypatch, age, delay):
    launch(turn)
    stamp = turn.clock() - .099
    tick(turn, stamp)
    turn.port.advance(age - 99)
    old = turn.link.throttle.reverse_curve_fraction

    def delayed(*args, **kwargs):
        value = old(*args, **kwargs)
        turn.port.advance(delay)
        return value

    monkeypatch.setattr(turn.link.throttle, "reverse_curve_fraction", delayed)
    count = turn.io.stats.commands_sent
    with pytest.raises(ControlStop) as err:
        tick(turn, stamp)
    assert err.value.code == "STALE_POSE"
    assert turn.io.stats.commands_sent == count


@pytest.mark.parametrize("delay,successor,allow", [(2,True,True), (2,False,False), (33,True,False)])
def test_giu_lenh_cu_khi_vuot_moc_120_trong_luc_tinh(turn, monkeypatch, delay, successor, allow):
    launch(turn)
    link = turn.link
    stamp = turn.clock()-.099
    first = tick(turn, stamp)
    expiry = link._command_expires_at
    link._last_sweep = (SimpleNamespace(segment=0,target_steer=math.radians(22)), None)
    monkeypatch.setattr(link.pose_source,"has_successor",lambda t,limit: successor and t==stamp)
    turn.port.advance(20)
    original = link.throttle.reverse_curve_fraction
    def delayed(*args,**kwargs):
        value = original(*args, **kwargs)
        turn.port.advance(delay)
        return value
    monkeypatch.setattr(link.throttle,"reverse_curve_fraction",delayed)
    if allow:
        row = tick(turn, stamp)
        assert row["curve"] == "hold"
        assert abs(row["fraction"]) <= abs(first["fraction"])
        assert turn.clock()+row["validity_ms"]/1000 <= expiry+1e-9
        assert link._command_expires_at <= expiry+1e-9
    else:
        old = turn.io.stats.commands_sent
        with pytest.raises(ControlStop) as err:
            tick(turn,stamp)
        assert err.value.code == "STALE_POSE"
        assert turn.io.stats.commands_sent == old


@pytest.mark.parametrize("age,delay", [(151,6), (151,9), (119,12), (120,11)])
def test_coalesce_before_observe(rig, monkeypatch, age, delay):
    r, src, link = rig, rig.source, rig.link
    stamp = src.latest().t
    steps = 6 if age >= 140 else 5
    for _ in range(steps):
        r.port.advance(20)
        r.session.advance(.02)
    r.port.advance(age-20*steps)
    link._curve_fraction = -.60
    expiry = link._command_expires_at
    snapshot = src._snapshot
    calls = []

    def publish(step):
        def wait(timeout):
            assert delay / 1000 <= timeout <= (.010001 if age >= 140 else .020001)
            assert r.io.now() + timeout <= expiry - .020 + 1e-9
            assert src._lock.acquire(False)
            src._lock.release()
            calls.append(timeout)
            r.port.advance(delay)
            snapshot(step)
            return True

        monkeypatch.setattr(src, "threaded", True)
        monkeypatch.setattr(src._processing_done, "wait", wait)
        r.session.advance(.02)

    monkeypatch.setattr(src, "_snapshot", publish)
    src.on_scan(src.last_scan, t_perf=stamp + .1 - src._io_offset)
    assert src.pump() == 1
    assert len(calls) == 1
    assert link._speed_sample_t == pytest.approx(stamp + .1)
    assert link.command_rows[-1]["kind"] == "TRACK"
    assert r.session.state == SessionState.RUNNING


@pytest.mark.parametrize("fault", ["ready","matching","lost","timeout","opposite","denied","short","stale","blocked"])
def test_drop_repeated_pi_correction_on_dispatch_boundary(turn, monkeypatch, fault):
    """Bỏ hẳn lệnh vượt 120 ms giữa lúc tính bù tải, không cấp lại hạn."""
    from autopark.application.vehicle_link import PoseSample, WaitingForPose

    link = turn.link
    monkeypatch.setattr(link,"local_pi",True)
    monkeypatch.setattr(link,"start_permitted",lambda: fault!="denied")
    monkeypatch.setattr(link,"_running",True)
    stamp = turn.clock()-.119
    link._last_sweep = (SimpleNamespace(segment=0), None)
    link._speed_sample_t = link._curve_sample = stamp
    link._last_tracking_fraction = -.512
    expiry = turn.clock() + (.03 if fault=="short" else .08)
    link._command_expires_at = expiry
    point=Pose(0.,0.,0.)
    out=SimpleNamespace(phase="TRACK",target_speed=-.10,target_steer=.22,done=False,
                        segment=0,index=1,lateral_error=0.,heading_error=0.,distance_to_end=.48)
    obs=VehicleState(point,-.08,.22,turn.clock())
    new=PoseSample(point,stamp+.10,"lidar_c1_localize",False,
                   longitudinal_mps=.08 if fault=="opposite" else -.08)
    latest=[None if fault in ("lost","matching","timeout") else new]
    if fault=="stale":
        latest[0]=PoseSample(point,stamp,"lidar_c1_localize",False,longitudinal_mps=-.08)
    monkeypatch.setattr(link.pose_source,"latest",lambda:latest[0])
    def wait(timeout):
        assert 0 < timeout <= .020001
        turn.port.advance(22 if fault=="timeout" else 3)
        latest[0]=new
    active=(SimpleNamespace(wait=wait),stamp+.10) if fault in ("matching","timeout") else None
    monkeypatch.setattr(link.pose_source,"active_successor",lambda *args:active)
    def corridor():
        if fault=="blocked":
            raise ControlStop("C1_OBSTACLE","Vật cản mới")
    monkeypatch.setattr(link,"_check_wait_corridor",corridor)
    monkeypatch.setattr(link,"_curve_window",lambda *_:False)
    def delayed(*args,**kwargs):
        link.throttle._pi=(stamp,.48,.10,.08,.002)
        turn.port.advance(3)
        return -.515
    monkeypatch.setattr(link.throttle,"update",delayed)
    before=turn.io.stats.commands_sent
    if fault in ("matching","ready"):
        with pytest.raises(WaitingForPose):
            link._send_target(turn.clock(),out,obs)
        assert link._waiting_stamp==stamp
        assert link.command_rows[-1]["kind"]=="C1_RESAMPLE" and not link.command_rows[-1]["sent"]
    else:
        with pytest.raises(ControlStop) as err:
            link._send_target(turn.clock(),out,obs)
        assert err.value.code==("C1_OBSTACLE" if fault=="blocked" else "STALE_POSE")
    assert link._command_expires_at==expiry
    assert turn.io.stats.commands_sent==before
    if fault in ("ready","matching"):
        # Chỉ vòng mới được tạo lệnh khác. Kiểm gói đã đi qua cổng
        # giả, kể cả khi mẫu tới trong vài ms cuối của lần tính trước.
        monkeypatch.setattr(link.pose_source,"has_successor",lambda t,limit:t==stamp)
        monkeypatch.setattr(link,"_waiting_feedback",lambda:None)
        monkeypatch.setattr(link.throttle,"update",lambda *a,**kw:-.46)
        row=tick(turn,new.t,speed=-.08,remaining=.47,angle=12.)
        assert row["sample_t_io"]==new.t and row["fraction"]==-.46
        assert link._waiting_stamp is None and turn.io.stats.commands_sent==before+1


@pytest.mark.parametrize("delta,ttl,expected",[(.1,.027,True),(.1,.1,False),(.1,-.01,False),
                                                (0.,.027,False),(-.1,.027,False),(.2,.027,False)])
def test_early_control_requires_new_pose_and_short_live_command(turn,monkeypatch,delta,ttl,expected):
    from autopark.application.vehicle_link import PoseSample
    link=turn.link
    monkeypatch.setattr(link,"local_pi",True)
    monkeypatch.setattr(link,"_running",True)
    now=turn.clock()
    link._command_expires_at=now+ttl
    link._speed_sample_t=now-.14
    link._last_sweep=(object(),object())
    sample=PoseSample(Pose(0.,0.,0.),link._speed_sample_t+delta,"lidar_c1_localize",False,
                      longitudinal_mps=-.08)
    monkeypatch.setattr(link.pose_source,"latest",lambda:sample)
    assert link.fresh_pose_due(.020) is expected
    assert link._command_expires_at==now+ttl


@pytest.mark.parametrize("delta_ms,age_ms,ttl_ms,steer,prior", [
    (110.05,151.29,56.85,12.62,-.578),
    (112.18,152.70,33.34,-13.1,-.586),
])
@pytest.mark.parametrize("condition", ["ready","busy","stale","denied","gap","late","reversing",
                                       "changed_leg","close","blocked","not_pi","expired","used"])
def test_discard_overdue_curve_decision_on_pi(turn,monkeypatch,delta_ms,age_ms,ttl_ms,steer,prior,condition):
    """Khớp hai nhịp dừng khi đang lùi có bù tải. Tất cả gói đều qua bo giả."""
    from autopark.application.vehicle_link import PoseSample, WaitingForPose
    link = turn.link
    monkeypatch.setattr(link,"local_pi",condition!="not_pi")
    monkeypatch.setattr(link,"start_permitted",lambda:condition!="denied")
    monkeypatch.setattr(link,"_running",True)
    angle=math.radians(steer)
    out=SimpleNamespace(phase="TRACK",target_speed=-.12,target_steer=angle,done=False,
                        segment=0,index=1,lateral_error=.001,heading_error=.003,
                        distance_to_end=.18 if condition=="close" else .65)
    point=Pose(0.,0.,0.)
    obs=VehicleState(point,-.092,angle,turn.clock())
    link._last_sweep=(SimpleNamespace(segment=int(condition=="changed_leg"),target_steer=angle),obs)
    stamp=turn.clock()-.148
    link._speed_sample_t=link._curve_sample=stamp
    link._curve_fraction=prior
    link._active_leg=0
    link.throttle._end_launch()
    delay=round(age_ms-148.)
    expiry=turn.clock()+(.006 if condition=="expired" else (ttl_ms+delay)*.001)
    link._command_expires_at=expiry
    new=PoseSample(point,stamp+delta_ms*.001,"lidar_c1_localize",False,longitudinal_mps=-.089)
    if condition=="stale":
        new=PoseSample(point,stamp,"lidar_c1_localize",False,longitudinal_mps=-.089)
    if condition=="gap":
        new=PoseSample(point,stamp+.151,"lidar_c1_localize",False,longitudinal_mps=-.089)
    if condition=="reversing":
        new=PoseSample(point,new.t,"lidar_c1_localize",False,longitudinal_mps=.08)
    monkeypatch.setattr(link.pose_source,"latest",lambda:None if condition=="busy" else new)
    def check():
        if condition=="blocked":
            raise ControlStop("C1_OBSTACLE","Có vật trong hành lang")
        if condition=="late":
            turn.port.advance(25)
    monkeypatch.setattr(link,"_check_wait_corridor",check)
    monkeypatch.setattr(link,"_curve_window",lambda *_:True)
    monkeypatch.setattr(link.throttle,"update",lambda *a,**kw:-.52)
    def curve(*a,**kw):
        turn.port.advance(delay)
        return prior
    monkeypatch.setattr(link.throttle,"reverse_curve_fraction",curve)
    if condition=="used":
        link._waiting_stamp=stamp
    before=turn.io.stats.commands_sent
    if condition=="ready":
        with pytest.raises(WaitingForPose):
            link._send_target(turn.clock(),out,obs)
        assert link._waiting_stamp==stamp and link.command_rows[-1]["kind"]=="C1_RESAMPLE"
        assert not link.command_rows[-1]["sent"]
    else:
        with pytest.raises(ControlStop) as error:
            link._send_target(turn.clock(),out,obs)
        assert error.value.code in ("STALE_POSE","C1_COMMAND_GAP","C1_OBSTACLE")
        if condition=="blocked":
            assert error.value.code=="C1_OBSTACLE"
    assert turn.io.stats.commands_sent==before and link._command_expires_at==expiry
    if condition=="ready":
        monkeypatch.setattr(link.pose_source,"has_successor",lambda t,limit:t==stamp)
        monkeypatch.setattr(link,"_waiting_feedback",lambda:None)
        monkeypatch.setattr(link.throttle,"reverse_curve_fraction",lambda *a,**kw:-.52)
        row=tick(turn,new.t,speed=-.089,target=-.12,angle=steer)
        assert row["sample_t_io"]==new.t and row["fraction"]==-.52
        assert turn.io.stats.commands_sent==before+1 and link._waiting_stamp is None
