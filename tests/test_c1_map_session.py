"""Kiểm hệ tọa độ và các dấu giờ của đường đã duyệt bằng dữ liệu ngoại tuyến."""
from dataclasses import replace
import math
from types import SimpleNamespace as NS

import pytest

from autopark.application import pi_parking as service
from autopark.application.lidar_real_parking import RealLidarMap
from autopark.application.vehicle_link import PoseSample
from autopark.control.parking_progress import can_join_next_leg
from autopark.domain.sensors import SourceStamp
from autopark.domain.types import Pose
from autopark.simulation.vehicle import integrate_bicycle
from tests.test_fsd_c1_drive import CFG


def test_second_goal_uses_original_map_and_current_parked_pose(monkeypatch):
    first = Pose(0.,0.,0.)
    current = Pose(.3,.02,math.pi/2)
    car = service.PiParking.__new__(service.PiParking)
    car.real = RealLidarMap(object(), object(), first, ["reference"])
    car.cfg,car.clock,car.io,car.idle = CFG,lambda:10.,NS(now=lambda:10.),lambda:True
    car.loop = car.session = car.profile = car.capture_root = None
    car.key,car.ticket = "mock","old"
    sample = PoseSample(current,9.96,"lidar_c1_localize",False,longitudinal_mps=0.)
    hints = []
    source = car.source = NS(closed=False,worker_error=None,latest=lambda:sample,
                             config=NS(max_pose_age_s=.25),set_hint=hints.append)
    scans = [NS(stamp=SourceStamp("pi_lidar",9.96,True,"lidar"))]
    monkeypatch.setattr(service,"build_real_map",lambda *a,**k:pytest.fail("unexpected rebuild"))
    monkeypatch.setattr(service,"plan_session",lambda real,cfg,dest,*a,**k:NS(goal=dest))
    run = car.prepare(scans,(.4,0.,0.))
    assert car.ticket is None
    real,session = run()
    assert real.states is car.real.states and real.start == current and car.real.start == first
    assert (session.goal.x,session.goal.y) == pytest.approx((.3,.42))
    ticket = car.accept_plan(real,session,permitted=lambda:True)
    assert ticket and ticket!="old" and car.source is source and hints==[current]
    sample = replace(sample,t=9.)
    with pytest.raises(service.AwaitingStandstill):
        car.prepare(scans,(.4,0.,0.))
    assert car.ticket is None and car.source is source


def test_measured_reverse_entry_near_three_wheelbases():
    # Lượt 13:48:04, 19/12. Tư thế cuối đo tương đối với nút đổi chiều.
    # Còn 0,62918 m sau khi chiếu, thiếu 0,82 mm so với 3 lần trục cơ sở.
    pose = Pose(-.03587490824,-.02104958242,.08930532214)
    origin = Pose(0.,0.,0.)
    angle = .19204801724
    points = [NS(pose=origin,direction=1,segment=0,s=0.,steer=0.)]
    for i in range(57):
        distance=.665056*i/56
        p=integrate_bicycle(origin,-.10,angle,distance/.10,CFG.wheelbase)
        points.append(NS(pose=p,direction=-1,segment=1,s=distance,steer=angle))
    path = NS(points=points,segments=((0,0),(1,len(points)-1)),n_cusps=1)
    assert can_join_next_leg(pose,path,0,CFG,(.63,.95),.2252)
    assert not can_join_next_leg(pose,path,0,CFG,(.32,.95),.2252)
    assert not can_join_next_leg(replace(pose,y=-.04),path,0,CFG,(.63,.95),.2252)
    assert not can_join_next_leg(pose,path,0,CFG,(.63,.95),.64)


@pytest.mark.parametrize("mode",["drawing","stale","hidden","dead_link","no_scan"])
def test_pi_view_live_stop_uses_arrival_not_draw_completion(monkeypatch,mode):
    from autopark.ui import pi_fsd
    stop=[]
    monkeypatch.setattr(pi_fsd.time,"monotonic",lambda: 10.)
    view=NS(active=True,pending=None,stop_id=None,received=9.99,scan_at=9.6,scan_received_at=9.6,
            _opened=8.,isVisible=lambda:mode!="hidden",isMinimized=lambda:False,
            _draw_latest=lambda t:None,disable=lambda:None,stop=lambda:stop.append(True),
            receive=lambda *args:None,view=NS(evidence=None))
    scan = (9.6 if mode=="stale" else 9.99,[[0.,1.]]) if mode!="no_scan" else None
    view.client = NS(closed=False,take=lambda visible: ((9.6 if mode=="dead_link" else 9.99,{}),scan))
    pi_fsd.PiView.watch(view)
    assert bool(stop) == (mode!="drawing")
