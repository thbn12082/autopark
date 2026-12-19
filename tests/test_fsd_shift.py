"""Đích dịch ngang do người lái kéo, không phụ thuộc tên tình huống hoặc bảng ga."""
import math
from dataclasses import replace

import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.geometry.footprint import check_motion
from autopark.planning import cand_maneuver_arcs as arcs, portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG
from tests.test_reverse_load_1039 import EarlyLoadRig

ROOM = Bounds(-2., -2., 2., 2.)
RESERVE = LidarThrottle().launch_stop_reserve_m
PARAMS = arcs.ParkingArcParams(RESERVE, max_cusps=2)


def _target(a, x, y, angle):
    return Pose(*a.to_world(x, y), a.yaw+math.radians(angle))


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("dx,dy,angle", [
    (.327477526, .354331559, 0.), (.29, .25, 3.), (.21, .33, -3.),
    (-.29, .29, 0.), (-.18, .25, 4.), (0., .19, 0.),
])
def test_parallel_shift_exact_goal_and_room(side, dx, dy, angle):
    start = Pose(.07, -.04, 2.72)
    goal = _target(start, dx, side*dy, side*angle)
    result = arcs.plan_shift(start, goal, CFG, [], ROOM, PARAMS)
    assert result.ok, result.message
    path = result.trajectory
    assert path.n_cusps == 2
    assert path.end_pose.distance_to(goal) < 1e-6
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-6
    for n in range(3):
        pts = path.segment_points(n)
        assert pts[-1].s-pts[0].s > RESERVE+.025
        if pts[0].direction < 0:
            assert max(abs(pt.steer) for pt in pts) <= math.radians(11)+1e-8
            assert all(pt.steer == 0. for pt in pts if pts[-1].s-pt.s < RESERVE)
        assert max(abs(pt.steer) for pt in pts) <= math.radians(16)+1e-8


def test_no_shift_through_wall_or_with_constrained_gears():
    a = Pose(0., 0., 0.)
    g = _target(a, .33, .35, 0.)
    wall = Obstacle("Ngăn đường dịch ngang", 0., .18, 3.9, .01)
    assert not arcs.plan_shift(a, g, CFG, [wall], ROOM, PARAMS).ok
    for n in (0, 1):
        assert not arcs.plan_shift(a, g, CFG, [], ROOM, replace(PARAMS, max_cusps=n)).ok
    assert not arcs.plan_shift(a, g, CFG, [], Bounds(-.21, -.21, .64, .56), PARAMS).ok


@pytest.mark.parametrize("side", [-1, 1])
def test_tight_sideways_goal_needs_room_to_unwind(side):
    # Đích lúc 22:41:37. Chỉ cho đổi chiều trong khoảng hở dọc của bản đồ.
    start = Pose(0., 0., 0.)
    target = Pose(.23, side*.60, 0.)
    bounds = Bounds(-.71, -1., .635, 1.)
    options = replace(PARAMS, max_cusps=5, time_limit=2.)
    result = arcs.plan_shift(start, target, CFG, [], bounds, options)
    assert result.ok, result.message
    path = result.trajectory
    assert path.n_cusps == 5 and path.end_pose.distance_to(target) < 1e-5
    assert abs(path.end_pose.heading_error_to(target)) < 1e-5
    for a, b in path.segments:
        points = path.points[a:b+1]
        if points[0].direction > 0:
            assert all(p.steer == 0. for p in points if p.s-points[0].s < .06)
        assert all(p.steer == 0. for p in points if points[-1].s-p.s < .09)
        assert max(abs(p.steer) for p in points) <= math.radians(16.)
    assert not arcs.plan_shift(start, target, CFG, [], bounds, replace(options, max_cusps=4)).ok


@pytest.mark.parametrize("side", [-1, 1])
def test_user_shift_no_table_under_load(side, request):
    # Khe đầu/cuối giới hạn việc lấy đà, không thể dùng một cung chữ S dài.
    rig = EarlyLoadRig(.12)
    try:
        a = rig.start
        g = _target(a, .327477526, side*.354331559, 0.)
        walls = [Obstacle("Vách phía đầu", *a.to_world(.965, 0.), .02, 2.4, a.yaw),
                 Obstacle("Vách phía sau", *a.to_world(-.63, 0.), .02, 2.4, a.yaw)]
        sc = Scenario("Dịch ngang", ROOM, a, ParkingGoal(g), walls, maneuver=wide_limits(ROOM))
        options = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True,
                                             verify_scenario=sc)
        result = portfolio.plan(a, g, CFG, walls, ROOM, params=options)
        assert result.ok, result.message
        path = result.trajectory
        assert path.n_cusps == 2
        assert max(abs(pt.steer) for pt in path.points) <= math.radians(16)
        s = rig.session
        s.scenario.maneuver = wide_limits(s.scenario.bounds)
        s.scenario.goal = sc.goal
        s.trajectory = path
        assert rig.link.drive_profile is None and s.route_intent is None
        rig.link.parking_demo = True
        rig.link._segment_launch = False
        reports = []
        rig.link.on_trial_end = lambda result, *_: reports.append(result)
        prev = rig.truth
        s.start_run()
        for i in range(3400):
            rig.port.advance(20)
            assert check_motion(CFG, prev, rig.truth, walls, ROOM).ok
            prev = rig.truth
            if i % 5 == 0:
                rig.scan(process=False)
            if i % 5 == 2:
                rig.source.pump()
            s.advance(.02)
            if not s.simulating:
                break
        rig.port.advance(200)
        assert s.state == SessionState.COMPLETED, s.stop_reason
        assert rig.truth.distance_to(g) <= sc.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(g)) <= sc.goal.tolerance_yaw
        assert reports[0]["disarm_ack"] and rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        request.node.user_properties.extend([("error_cm", 100*rig.truth.distance_to(g)),
                                            ("error_deg", math.degrees(rig.truth.heading_error_to(g)))])
    finally:
        rig.close()
