"""The narrow-corridor shortcut only changes solver order, never acceptance."""
from dataclasses import replace
from types import SimpleNamespace
import math

import pytest

from autopark.domain.types import Obstacle, Pose
from autopark.evaluation.maneuver_cases import build_cases
from autopark.planning import portfolio
from autopark.simulation.rollout import rollout


def doorway(name='door_forward_offset_left'):
    return next(c for c in build_cases() if c.case_id == name)


@pytest.mark.parametrize('name', ['door_forward_offset_left', 'door_forward_offset_right'])
def test_narrow_offset_door_uses_fine_planner_without_wasting_other_rungs(name):
    case = doorway(name)
    sc, cfg = case.scenario, case.vehicle
    attempts = []
    result = portfolio.plan(sc.start, sc.goal.pose, cfg, sc.obstacles, sc.bounds,
        params=portfolio.PortfolioParams(time_limit=2, verify_scenario=sc,
            accept_xy=sc.goal.tolerance_xy, accept_yaw=sc.goal.tolerance_yaw,
            max_path_length=sc.maneuver.max_path_length_m, max_cusps=sc.maneuver.max_cusps), attempts=attempts)
    assert result.ok, result.message
    assert len(attempts) == 1 and attempts[0].rung == 'lưới mịn'
    assert attempts[0].status == 'OK'
    assert result.margin_used == .012  # Existing fine-rung margin, not reduced for speed.
    report = rollout(sc, cfg, result.trajectory).report
    assert report.completed and not report.collided
    assert report.position_error <= sc.goal.tolerance_xy
    assert abs(report.heading_error) <= sc.goal.tolerance_yaw


def test_order_hint_requires_short_aligned_clear_body_corridor():
    case = doorway(); s, cfg = case.scenario, case.vehicle
    hint = portfolio._near_straight_corridor
    assert hint(s.start, s.goal.pose, cfg, s.obstacles, s.bounds)
    assert hint(s.goal.pose, s.start, cfg, s.obstacles, s.bounds)  # reverse
    assert not hint(s.start, s.goal.pose, cfg, [], s.bounds)
    assert not hint(s.start, replace(s.goal.pose, yaw=.2), cfg, s.obstacles, s.bounds)
    assert not hint(s.start, replace(s.goal.pose, y=.8), cfg, s.obstacles, s.bounds)
    assert not hint(s.start, Pose(1.2, s.start.y, 0), cfg, s.obstacles, s.bounds)
    wall = Obstacle('blocked', .73, .75, .06, 1., 0., 'wall')
    assert not hint(s.start, s.goal.pose, cfg, [wall], s.bounds)


def test_custom_ladder_is_not_reordered_for_a_narrow_corridor():
    case = doorway(); s, cfg = case.scenario, case.vehicle
    ladder = portfolio.default_ladder()
    attempts = []
    portfolio.plan(s.start, s.goal.pose, cfg, s.obstacles, s.bounds,
                   params=portfolio.PortfolioParams(time_limit=.1, ladder=ladder), attempts=attempts)
    assert attempts and attempts[0].rung == ladder[0].name


@pytest.mark.parametrize('failure', [dict(completed=False, path_finished=False), dict(collided=True),
                                   dict(position_error=.031), dict(heading_error=math.radians(5.1))])
def test_fine_first_never_accepts_collision_incomplete_or_outside_tolerance(monkeypatch, failure):
    case = doorway(); s, cfg = case.scenario, case.vehicle
    report = dict(completed=True, path_finished=True, collided=False,
                  position_error=.01, heading_error=0., describe=lambda: 'rejected verification')
    report.update(failure)
    monkeypatch.setattr(portfolio, 'rollout', lambda *a, **kw: SimpleNamespace(report=SimpleNamespace(**report)))
    result = portfolio.plan(s.start, s.goal.pose, cfg, s.obstacles, s.bounds,
                            params=portfolio.PortfolioParams(time_limit=.3, verify_scenario=s,
                                accept_xy=s.goal.tolerance_xy, accept_yaw=s.goal.tolerance_yaw))
    assert not result.ok
