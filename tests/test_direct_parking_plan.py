"""Measured-vehicle long parking approaches: fewer cusps and shorter verified routes."""
import math

import pytest

from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.geometry.footprint import check_motion
from autopark.planning import cand_direct, portfolio
from autopark.planning.slot_finder import DEFAULT_VEHICLE, wide_limits
from autopark.simulation.rollout import rollout
from autopark.storage.scenario_store import load_vehicle_config


@pytest.mark.parametrize("start,goal,direction,max_length", [
    (Pose(.5, .5, 0), Pose(2.4, 1.5, math.pi / 2), 1, 2.30),
    (Pose(.5, .5, math.pi), Pose(2.2, 1.0, math.pi), -1, 1.80),
])
def test_measured_car_direct_approaches_are_short_and_closed_loop(start, goal, direction, max_length):
    cfg = load_vehicle_config(DEFAULT_VEHICLE)
    bounds = Bounds(0, 0, 3.5, 2.5)
    scenario = Scenario("direct measured", bounds, start, ParkingGoal(goal), [], maneuver=wide_limits(bounds))
    attempts = []
    result = portfolio.plan(start, goal, cfg, [], bounds, attempts=attempts,
                            params=portfolio.PortfolioParams(time_limit=8, verify_scenario=scenario))
    assert result.ok, result.message
    assert attempts[0].rung == "nối trực tiếp" and attempts[0].tracked
    traj = result.trajectory
    assert traj.n_cusps == 0 and traj.length < max_length
    assert {p.direction for p in traj.points} == {direction}
    assert max(abs(p.steer) for p in traj.points) <= .85 * cfg.max_steer + 1e-9
    assert all(check_motion(cfg, a.pose, b.pose, [], bounds).ok for a, b in zip(traj.points, traj.points[1:]))
    report = rollout(scenario, cfg, traj).report
    assert report.completed and not report.collided
    assert report.position_error <= scenario.goal.tolerance_xy and abs(report.heading_error) <= scenario.goal.tolerance_yaw


def test_direct_path_never_crosses_wall():
    cfg = load_vehicle_config(DEFAULT_VEHICLE)
    bounds = Bounds(0, 0, 3, 2)
    start, goal = Pose(.5, 1, 0), Pose(2.3, 1, 0)
    obstacles = [Obstacle("wall", 1.5, 1, .04, 2.0, 0, "wall")]
    result = cand_direct.plan(start, goal, cfg, obstacles, bounds, cand_direct.DirectParams(time_limit=2))
    assert result.status == "NO_PATH" and result.trajectory is None
