"""Vòng kín C1 tổng hợp và ESP32 giả. Không dùng cổng nối tiếp của máy."""
from dataclasses import replace
from types import SimpleNamespace
import math

import numpy as np
import pytest

from autopark.application.session import SessionState
from autopark.control.parking_progress import on_return_straight
from autopark.domain.types import Pose
from autopark.planning.trajectory import build_trajectory
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG, Rig


def path_for(rig, sign, count):
    legs = [(1,range(41)),(-1,range(40,4,-1)),(1,range(5,43))][:count]
    points = [(Pose(*rig.start.to_world(sign*i/100., 0.),rig.start.yaw), sign*d, 0.)
              for d, steps in legs for i in steps]
    return build_trajectory(points,rig.session.scenario.goal.pose,CFG,.12,.08)


@pytest.mark.parametrize("sign", [1,-1])
@pytest.mark.parametrize("count,fault", [(2,None),(3,None),(2,"silent"),(2,"obstacle"),(2,"stop")])
def test_fixed_map_across_cusps(sign,count,fault):
    r = Rig((.05 if count==2 else .42)*sign)
    try:
        link,s = r.link,r.session
        link.local_pi = link.parking_demo = True
        permitted = True
        link.start_permitted = lambda: permitted
        approved = s.trajectory = path_for(r,sign,count)
        original = tuple(approved.points)
        fixed = r.source.estimator.lmap
        assert not fixed.states.flags.writeable
        assert r.source.estimator.landmarks is None
        s.start_run()
        second = None
        for i in range(850):
            r.port.advance(20)
            if second is None and link._active_leg == 1:
                second = i
                if fault=="stop":
                    permitted = False
                elif fault=="obstacle":
                    # Vật mới ở phía chặng thứ hai. Không có trên bản đồ gốc.
                    x = -.18 if sign==1 else .34
                    r.scanner.extra_segments = np.array([[*r.truth.to_world(x,-.09), *r.truth.to_world(x,.09)]])
            if i%5 == 0 and not (second is not None and fault=="silent"):
                r.scan()
            s.advance(.02)
            assert r.source.estimator.lmap is fixed and s.trajectory is approved
            if not s.simulating:
                break
        assert second is not None, s.stop_reason
        assert tuple(approved.points)==original
        assert r.fw.state == State.DISARMED
        # Bo giả hạ ga theo dốc sau DISARM, không được tăng lại hay đổi dấu.
        for _ in range(20):
            previous = r.fw.effort_permille
            r.port.advance(10)
            assert previous*r.fw.effort_permille >= 0
            assert abs(r.fw.effort_permille) <= abs(previous)
        assert r.fw.effort_permille == 0
        if fault:
            assert s.state != SessionState.COMPLETED
            codes = {event.code for event in s.safety_events}
            wanted = {"stop":{"FSD_UI_TIMEOUT"},"silent":{"STALE_POSE","POSE_LOST"},
                      "obstacle":{"C1_OBSTACLE","C1_LOOKAHEAD"}}
            assert codes & wanted[fault], (codes,s.stop_reason)
        else:
            assert s.state == SessionState.COMPLETED, s.stop_reason
            assert r.truth.distance_to(s.scenario.goal.pose) <= s.scenario.goal.tolerance_xy
            assert {row["segment"] for row in link.command_rows if row["phase"]=="TRACK"} == set(range(count))
            last = 0
            zeros = switches = 0
            for effort in r.efforts:
                if not effort:
                    zeros += 1
                    continue
                if last*effort < 0:
                    assert zeros >= 20
                    switches += 1
                zeros,last = 0,effort
            assert switches == count-1
    finally:
        r.close()


def test_stopped_short_only_joins_the_overlapping_straight():
    r = Rig(.05)
    try:
        path = path_for(r,1,2)
        pose = Pose(*r.start.to_world(.345,0),r.start.yaw)
        assert on_return_straight(pose,path,0,.2252)
        assert not on_return_straight(pose,path,0,.30)
        assert not on_return_straight(replace(pose,y=pose.y+.012),path,0,.2252)
        assert not on_return_straight(replace(pose,yaw=pose.yaw+math.radians(2)),path,0,.2252)
        a,_ = path.segments[1]
        altered = list(path.points)
        altered[a+2] = replace(altered[a+2],steer=.2)
        bend = SimpleNamespace(points=altered, segments=path.segments, n_cusps=1)
        assert not on_return_straight(pose,bend,0,.2252)
    finally:
        r.close()


@pytest.mark.parametrize("fault", [None, "not_neutral", "expired", "wrong_pose", "moving"])
def test_direction_check_at_cusp_only_accepts_confirmed_stationary_sample(fault):
    from autopark.application.fsd_vehicle_link import FsdVehicleLink
    from autopark.application.vehicle_link import PoseSample
    from autopark.control import ControlStop
    from autopark.control.direction_check import DirectionCheck, RawC1, WAIT
    from autopark.control.lidar_throttle import LidarThrottle

    p = Pose(.4,0.,0.)
    a,b,c = RawC1(1.,p,.025),RawC1(1.1,p,-.015),RawC1(1.2,p,0.)
    guard = DirectionCheck(1)
    for prev, current in [(a,b),(b,c)]:
        result,guard = guard.step(prev,current,now=current.stamp+.01,deadline=1.35,
                                  phase="TRACK",moved=True,stationary=current is c,
                                  target_mps=.04,imu_ok=True,gyro_rad=0.)
        assert result == WAIT
    link = SimpleNamespace(local_pi=True,calibrating=False,reverse_trial=False,
        throttle=LidarThrottle.parking((1,-1)),_direction_check=guard,_brake_settle=None,
        _leg_directions=(1,-1),_active_leg=0,_waiting_stamp=None,_pose_fault=None,
        _speed_sample_t=c.stamp,_confirmed_neutral=lambda: fault!="not_neutral",
        params=SimpleNamespace(pose_age_limit_s=.25),
        _raw_observation=PoseSample(Pose(.45,0.,0.) if fault=="wrong_pose" else p,
                                    c.stamp,"lidar_c1_localize",False,longitudinal_mps=0.))
    out = SimpleNamespace(phase="STOP_AT_CUSP",done=False,segment=1,target_speed=0.)
    obs = SimpleNamespace(speed=.01 if fault=="moving" else 0.)
    if fault:
        with pytest.raises(ControlStop):
            FsdVehicleLink._wait_for_direction(link,out,obs,1.34 if fault=="expired" else 1.22)
    else:
        assert not FsdVehicleLink._wait_for_direction(link,out,obs,1.22)
        assert link._direction_check is link._direction_last is None
        assert out.target_speed == 0.
