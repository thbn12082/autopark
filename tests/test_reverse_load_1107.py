"""Kiểm đường từng bị hụt lực ngày 17/12, dùng bo giả và C1 tổng hợp."""
import math

import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose
from autopark.planning import cand_maneuver_arcs as arcs, portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG
from tests.test_reverse_load_1039 import EarlyLoadRig


def setup_goal(start, side):
    # Đích trong hệ trục sau sau khi xe dừng ở lượt 11:07.
    return Pose(*start.to_world(.177368, side*.345486),
                start.yaw - side*math.radians(58.08675))


@pytest.mark.parametrize("side", [-1, 1])
def test_setup_reserves_straight_and_keeps_goal(side):
    start = Pose(.05, .08, -.2)
    goal = setup_goal(start, side)
    reserve = LidarThrottle().launch_stop_reserve_m
    bounds = Bounds(-2., -2., 2., 2.)
    params = arcs.ArcParams("reverse_entry", min_leg_m=reserve)
    result = arcs.plan_forward_setup(start, goal, CFG, [], bounds, params)
    assert result.ok
    tr = result.trajectory
    assert [tr.points[a].direction for a, _ in tr.segments] == [1, -1]
    assert tr.end_pose.distance_to(goal) < 1e-5 and abs(tr.end_pose.heading_error_to(goal)) < 1e-5
    for i, tail in enumerate((reserve, reserve + .06)):
        leg = tr.segment_points(i)
        assert leg[-1].s - max(p.s for p in leg if abs(p.steer) > 1e-6) >= tail - 1e-6
    wall = Obstacle("chắn đầu xe", *start.to_world(.38, 0.), .06, 1., start.yaw)
    assert not arcs.plan_forward_setup(start, goal, CFG, [wall], bounds, params).ok
    assert not arcs.plan_forward_setup(start, goal, CFG, [], bounds,
                                       arcs.ArcParams("reverse", min_leg_m=reserve)).ok


@pytest.mark.parametrize("direction", [-1, 1])
def test_turn_torque_only_while_rolling(direction):
    def sample(angle):
        ctl = LidarThrottle.parking((direction,))
        def send(t, stamp, left, speed):
            return direction * ctl.update(direction*.1, direction*speed, left, t,
                                          stationary=speed == 0, speed_sample_t=stamp,
                                          launch_sample_t=stamp, turn_steer=math.radians(angle))
        send(.04, 0., .8, 0.)
        send(.14, .1, .79, .1)
        send(.24, .2, .78, .095)
        u = send(.34, .3, .77, .09)
        assert send(.36, .3, .769, .09) == pytest.approx(u)
        end = send(.44, .4, .02, .09)
        assert end == 0. and ctl.rolling_correction == 0.
        return u
    assert 0. < sample(0.) < sample(16.) <= .52


@pytest.mark.parametrize("side", [-1, 1])
def test_real_goal_from_1107_with_early_steering_load(side):
    rig = EarlyLoadRig(.12)
    try:
        session = rig.session
        goal = setup_goal(rig.start, side)
        scene = session.scenario
        scene.maneuver = wide_limits(scene.bounds)
        scene.goal = ParkingGoal(goal)
        session.planner_params = portfolio.PortfolioParams(prefer_reverse_corner=True)
        session.set_case_requirements("reverse_entry", scene.goal)
        result = session.plan_sync()
        assert result.ok, result.message
        path = session.trajectory
        assert path.n_cusps == 1 and path.reverse_corner_reserve_m > 0
        rig.link._segment_launch = False
        rig.link.parking_demo = True
        reports = []
        rig.link.on_trial_end = lambda report, *_: reports.append(report)
        session.start_run()
        for n in range(2400):
            rig.port.advance(20)
            if n % 5 == 0:
                rig.scan(process=False)
            if n % 5 == 2:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        rig.port.advance(200)
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert rig.truth.distance_to(goal) <= scene.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(goal)) <= scene.goal.tolerance_yaw
        assert reports[0]["disarm_ack"] and rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        applied = [row for row in reports[0]["control_trace"] if row["curve"] != "off"]
        assert applied and any(row["wide_extra"] > 0 for row in applied)
        assert all(-.66 <= row["fraction"] < 0 and 0 < row["validity_ms"] <= 100 for row in applied)
    finally:
        rig.close()
