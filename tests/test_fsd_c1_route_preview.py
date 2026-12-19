"""Hình học và tốc độ tại hai lượt FSD ngày 18/12. Không mở cổng thiết bị."""
import math
from dataclasses import replace
from pathlib import Path

import pytest

from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.tracker import TrackerParams, TrajectoryTracker
from autopark.domain.types import VehicleState
from autopark.domain.types import Bounds, Obstacle, Pose
from autopark.planning.c1_preview import C1Preview
from autopark.planning.cand_maneuver_arcs import ParkingArcParams, plan_bend_with_setup, plan_single_bend
from autopark.planning.trajectory import Trajectory, TrajectoryPoint
from autopark.storage.scenario_store import load_vehicle_config


@pytest.fixture
def vehicle():
    return load_vehicle_config(Path("configs/vehicle_measured.json"))


@pytest.mark.parametrize("sign", [-1, 1])
def test_mot_cung_khong_tra_lai_o_giua_va_khong_cat_toc_dot_ngot(vehicle, sign):
    # Đích lúc 08:22:42 và ảnh đối xứng. Trước đây có 7 cm thẳng chen giữa.
    start = Pose(0., 0., 0.)
    goal = Pose(sign*.3565108694, .05, sign*math.radians(17))
    params = ParkingArcParams(.2252, entry_direction=sign)
    plan = plan_single_bend(start, goal, vehicle, [], Bounds(-2,-2,2,2), params)
    assert plan.ok
    path = plan.trajectory
    assert path.n_cusps == 0
    assert path.end_pose.distance_to(goal) < 1e-6
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-6
    assert all(pt.direction == sign for pt in path.points)
    assert len({round(pt.steer, 7) for pt in path.points if pt.steer}) == 1
    assert all(pt.steer for pt in path.points if .03 < pt.s < .33)
    mid = [pt.v for pt in path.points if .21 < path.length-pt.s < .315]
    assert any(.07 < v < .1 for v in mid)
    assert all(0 <= a-b < .01 for a,b in zip(mid, mid[1:]))
    assert all(pt.v <= .07+1e-8 for pt in path.points if path.length-pt.s <= .20)


@pytest.mark.parametrize("direction", [-1, 1])
def test_du_bao_ca_vung_dung_sau_diem_doi_chieu(vehicle, direction):
    pose = Pose(0., 0., 0.)
    points = [TrajectoryPoint(pose, d, 0., s, .1, seg) for seg,d in enumerate((-direction, direction))
              for s in (seg*.4, (seg+1)*.4)]
    path = Trajectory(points, pose, [(0,1),(2,3)])
    edge = vehicle.wheelbase + vehicle.front_overhang if direction > 0 else -vehicle.rear_overhang
    for gap, blocked in [(.24, True), (.36, False)]:
        obstacles = [Obstacle('c1',edge+direction*gap,0.,.01,.01)]
        preview = C1Preview(vehicle, obstacles, Bounds(-2,-2,2,2), LidarThrottle(), .25)
        message = preview.first_conflict(path)
        if blocked:
            assert message and "chặng 2" in message
        else:
            assert message is None


def test_giu_luc_trong_tran_thuong_khi_toc_do_loc_tre_hai_vong():
    # Trích 08:10:54, chưa vào vùng hãm. Mẫu lọc vẫn trên tốc độ đặt.
    rows = [
        (297.450805, -.459942, -.032008, -7.302485, -.117790, .453096),
        (297.551382, -.469699, -.032234, -7.834646, -.118758, .440069),
        (297.651540, -.479443, -.031181, -8.458431, -.109979, .430759),
        (297.754555, -.487028, -.029696, -8.858662, -.100468, .424237),
    ]
    ctl = LidarThrottle.parking((-1,))
    for t,x,y,deg,v,left in rows:
        pose = Pose(x, y, math.radians(deg))
        sent = ctl.update(-.10, v, left, t+.06, speed_sample_t=t, launch_sample_t=t,
                          stationary=False, turn_steer=math.radians(18.5), raw_pose=pose)
    assert .50 < -sent <= ctl.throttle_cap
    assert 0. < ctl.turn_extra <= .025
    same = ctl.update(-.10, v, left, t+.08, speed_sample_t=t, launch_sample_t=t,
                      stationary=False, turn_steer=math.radians(18.5), raw_pose=pose)
    assert same == pytest.approx(sent)
    assert ctl.update(0., 0., left, t+.1, speed_sample_t=t, stationary=True) == 0.
    assert ctl.turn_extra == 0.


def test_het_cung_van_con_quang_troi_truoc_diem_doi_chieu(vehicle):
    # Hình học lượt 08:07:04, vật ở bên phải đường sau khi trả lái.
    from autopark.simulation.vehicle import integrate_bicycle

    pose = Pose(-.1793675, -.0335752, math.radians(1.14))
    points = []
    s = 0.
    for length, steer in ((.099, 0.), (.376, -math.atan(vehicle.wheelbase/.92)), (.2, 0.)):
        for _ in range(20):
            points.append(TrajectoryPoint(pose, 1, steer, s, .1, 0))
            pose = integrate_bicycle(pose, length/20, steer, 1., vehicle.wheelbase)
            s += length/20
    points.append(TrajectoryPoint(pose, 1, 0., s, 0., 0))
    path = Trajectory(points, pose, [(0,len(points)-1)])
    preview = C1Preview(vehicle, [Obstacle("c1",.75,-.34,.02,.04)], Bounds(-2,-2,2,2),
                        LidarThrottle(), .25)
    assert preview.first_conflict(path) is not None


@pytest.mark.parametrize("entry", [-1, 1])
@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("dx,dy,deg", [(.6460476, .3950076, 30.188832), (0., 1.32, 90.)])
def test_lay_cho_mot_lan_giu_dung_dich_va_huong(vehicle, entry, side, dx, dy, deg):
    # Tư thế C1 lúc 08:44 và đích ngang hông, kể cả khi hệ xe xoay qua ±π.
    cfg = replace(vehicle, max_steer=math.atan(vehicle.wheelbase/.92))
    start = Pose(.02, -.05, 2.93)
    goal = Pose(*start.to_world(entry*dx, side*dy), start.yaw+entry*side*math.radians(deg))
    bounds = Bounds(-3,-3,3,3)
    params = ParkingArcParams(.2252, entry_direction=entry, max_cusps=1)
    plan = plan_bend_with_setup(start, goal, cfg, [], bounds, params)
    assert plan.ok
    tr = plan.trajectory
    assert [tr.points[i].direction for i,j in tr.segments] == [-entry, entry]
    assert tr.end_pose.distance_to(goal) < 1e-6
    assert abs(tr.end_pose.heading_error_to(goal)) < 1e-6
    assert all(tr.points[j].s-tr.points[i].s > params.min_leg_m for i,j in tr.segments)
    assert all(p.steer == 0 for p in tr.segment_points(0))
    assert len({p.steer for p in tr.segment_points(1) if p.steer}) == 1
    assert tr.points[-1].steer == 0.
    if dx:
        assert tr.length < 1.47
    assert not plan_bend_with_setup(start, goal, cfg, [], bounds, replace(params, max_cusps=0)).ok
    assert not plan_bend_with_setup(start, goal, cfg, [], bounds, replace(params, entry_direction=-entry)).ok
    # Vật cản ở đầu lấy đà, dù ô đích trống vẫn phải bỏ phương án này.
    obstacle = Obstacle("c1", *start.to_world(-entry*.34, 0.), .02, .04)
    assert not plan_bend_with_setup(start, goal, cfg, [obstacle], bounds, params).ok


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("previous,requested", [(17.95,5.72), (-15.94,-.13), (0.,11.78), (12.,-12.)])
def test_lenh_lai_fsd_khong_nhay_qua_mot_buoc_servo(vehicle, direction, previous, requested):
    # Các bước lệnh đã gặp khi ra cua hoặc chuyển hướng ở 50 Hz.
    points = [TrajectoryPoint(Pose(direction*i*.1,0.,0.),direction,math.radians(requested),i*.1,.1,0)
              for i in range(6)]
    path = Trajectory(points, points[-1].pose, [(0,5)])
    tracker = TrajectoryTracker(path,vehicle,TrackerParams(reverse_load_reserve_m=.20))
    tracker.presetting = False
    tracker._last_steer = (1., math.radians(previous))
    pose = points[0].pose
    tracker.turn_sample = (1.02, pose, direction*.1, math.radians(previous), lambda *_: None)
    out = tracker.update(VehicleState(pose, direction*.1, math.radians(previous), 1.02))
    step = out.target_steer-math.radians(previous)
    assert 0 < abs(step) <= vehicle.max_steer_rate*.02 + 1e-9
    assert step*(requested-previous) > 0.
