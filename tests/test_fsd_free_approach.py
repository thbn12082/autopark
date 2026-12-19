"""Đích FSD kéo tự do khi chưa có bảng ga, không truy cập thiết bị thật."""
import math
import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.planning import cand_maneuver_arcs as arcs, portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG
from tests.test_reverse_load_1039 import EarlyLoadRig


def _options(scene):
    return portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True,
                                     verify_scenario=scene)


def _check_path(path, goal):
    control = LidarThrottle()
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5
    for a, b in path.segments:
        assert path.points[b].s - path.points[a].s > control.launch_stop_reserve_m + control.stop_band


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("x,y,deg", [(.5, .09, 0.), (.47, .133, 0.), (.55, .10, 3.)])
def test_short_lateral_offset_leaves_straight_takeoff(side, x, y, deg):
    a = Pose(0., 0., .4)
    goal = Pose(*a.to_world(x, y*side), a.yaw+math.radians(deg*side))
    b = Bounds(-2., -2., 2., 2.)
    scene = Scenario("Lệch dưới một bề rộng xe", b, a, ParkingGoal(goal), maneuver=wide_limits(b))
    result = portfolio.plan(a, goal, CFG, [], b, _options(scene))
    assert result.ok, result.message
    path = result.trajectory
    _check_path(path, goal)
    for i, j in path.segments:
        if path.points[i].direction == 1:
            assert all(p.steer == 0. for p in path.points[i:j] if p.s-path.points[i].s < .06)
            assert max(abs(p.steer) for p in path.points[i:j]) <= math.radians(16.)


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("x,y,angle", [(-.432750, .359268, -54.896), (.42, .18, 25.), (-.31, -.24, 31.)])
def test_no_tiny_first_gear_on_dragged_goals(x, y, angle, side):
    origin = Pose(.08, -.21, .68)
    goal = Pose(*origin.to_world(x, side*y), origin.yaw+side*math.radians(angle))
    bounds = Bounds(-2., -2., 2., 2.)
    scene = Scenario("Kéo đích", bounds, origin, ParkingGoal(goal), maneuver=wide_limits(bounds))
    result = portfolio.plan(origin, goal, CFG, [], bounds, _options(scene))
    assert result.ok, result.message
    _check_path(result.trajectory, goal)


def test_free_curve_checks_vehicle_sweep():
    from autopark.geometry.footprint import check_motion, check_pose
    origin = Pose(0., 0., 0.)
    target = Pose(.42, .18, math.radians(25.))
    params = arcs.ParkingArcParams(LidarThrottle().launch_stop_reserve_m)
    bounds = Bounds(-2., -2., 2., 2.)
    wall = Obstacle("Vách phía sau", -.19, 0., .05, 2., 0.)
    direct = arcs.plan_rolling_connection(origin, target, CFG, [], bounds, params)
    assert direct.ok and direct.trajectory.points[0].direction == -1
    # Vách sau chặn lùi lấy đà, vẫn có thể tiến qua đích rồi lùi chỉnh.
    detour = arcs.plan_rolling_connection(origin, target, CFG, [wall], bounds, params)
    assert detour.ok and detour.trajectory.points[0].direction == 1
    _check_path(detour.trajectory, target)
    pts = detour.trajectory.points
    assert all(check_motion(CFG, a.pose, b.pose, [wall], bounds).ok for a, b in zip(pts, pts[1:]))
    # Hai tư thế đầu và cuối đều hợp lệ nhưng không còn chỗ đổi chiều.
    walls = [wall, Obstacle("Vách phía trước", .79, 0., .05, 2., 0.)]
    assert all(check_pose(CFG, p, walls, bounds).ok for p in (origin, target))
    assert not arcs.plan_rolling_connection(origin, target, CFG, walls, bounds, params).ok


@pytest.mark.parametrize("side", [-1, 1])
def test_213206_unfitted_loaded_drive(side):
    # Tư thế tương đối từ nhật ký lúc 21:32:06, kể cả ảnh đối xứng.
    # Đường cũ mở đầu bằng chặng tiến 38 mm và không qua nổi điểm đổi chiều.
    rig = EarlyLoadRig(.12)
    try:
        session = rig.session
        target = Pose(*rig.start.to_world(-.432749815, side*.359267653),
                      rig.start.yaw-side*math.radians(54.89608159))
        scene = session.scenario
        scene.goal = ParkingGoal(target)
        scene.maneuver = wide_limits(scene.bounds)
        session.planner_params = _options(scene)
        result = session.plan_sync()
        assert result.ok, result.message
        _check_path(session.trajectory, target)
        assert session.route_intent is None and rig.link.drive_profile is None
        rig.link.parking_demo = True
        rig.link._segment_launch = False
        reports = []
        rig.link.on_trial_end = lambda report, *_: reports.append(report)
        session.start_run()
        for i in range(3000):
            rig.port.advance(20)
            if i % 5 == 0:
                rig.scan(process=False)
            if i % 5 == 2:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        rig.port.advance(200)
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert rig.truth.distance_to(target) <= scene.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(target)) <= scene.goal.tolerance_yaw
        assert reports[0]["disarm_ack"] and rig.fw.state == State.DISARMED
        assert rig.fw.effort_permille == 0
    finally:
        rig.close()
