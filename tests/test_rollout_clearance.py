"""Đối chiếu từng bước với kiểm tra đa giác đầy đủ, không kết nối phần cứng."""
import math
from random import Random

import pytest

from autopark.domain.types import Bounds, ManeuverLimits, Obstacle, ParkingGoal, Pose, Scenario, VehicleState
from autopark.geometry.footprint import check_pose
from autopark.planning.maneuver import maneuver_bounds, runtime_problem
from autopark.simulation.rollout import _RolloutWorld
from autopark.simulation.world import SimWorld


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("yaw", [0., 1.11, math.pi-.005])
@pytest.mark.parametrize("turn", [-.34, 0., .34])
def test_rollout_bounds_each_step_and_detects_same_collision(cfg, direction, yaw, turn):
    pose = Pose(.05, .08, yaw)
    # Tường chắn mỏng, đặt vuông góc hướng xuất phát, đủ dài cho cả cung.
    obs = [Obstacle(str(i), *pose.to_world(.34*direction, 0.), .001, 1.6, yaw) for i in range(2)]
    sc = Scenario("vách", Bounds(-1., -1., 1., 1.), pose, ParkingGoal(pose), obs)
    full = SimWorld(sc, cfg, .02)
    fast = _RolloutWorld(sc, cfg, .02)
    for _ in range(200):
        a = full.step(.18*direction, turn)
        b = fast.step(.18*direction, turn)
        assert a.state == b.state and a.stopped_by_collision == b.stopped_by_collision
        assert 0 <= b.collision.min_clearance <= a.collision.min_clearance + 1e-10
        if a.stopped_by_collision:
            assert a.collision == b.collision and b.collision.obstacle_ids == ["0", "1"]
            return
    pytest.fail("Chưa thử được bước chạm tường")


def test_rollout_keeps_obstacles_independent_from_edits(cfg):
    origin = Pose(0., 0., 0.)
    sc = Scenario("biên", Bounds(-.5, -.4, .5, .4), origin, ParkingGoal(origin))
    world = _RolloutWorld(sc, cfg, .02)
    sc.obstacles.append(Obstacle("mới", .27, 0., .01, .2))
    for _ in range(160):
        result = world.step(.20, 0.)
        if result.stopped_by_collision:
            break
    assert result.collision.out_of_bounds and not result.collision.obstacle_ids
    world.reset()
    assert not world.collided and world.state.pose == origin
    assert SimWorld(sc, cfg, .02).scenario.obstacles == sc.obstacles


def test_maneuver_braking_bounds_match_full_polygon(cfg):
    rng = Random(20261217)
    pose = Pose(0., 0., 0.)
    sc = Scenario("vùng hãm", Bounds(-1., -1., 1., 1.), pose, ParkingGoal(pose),
                  maneuver=ManeuverLimits())
    curvature = math.tan(cfg.max_steer)/cfg.wheelbase
    ratio = math.hypot(1+curvature*cfg.width/2, curvature*max(cfg.rear_overhang,cfg.wheelbase+cfg.front_overhang))
    for _ in range(500):
        p = Pose(rng.uniform(-.8,.8), rng.uniform(-.8,.8), rng.uniform(-math.pi, math.pi))
        speed = rng.uniform(-.25, .25)
        v = abs(speed)
        limit = max(v, min(cfg.max_speed, v+cfg.max_accel*.005))
        margin = ((v+limit)*.005/2+limit**2/(2*cfg.max_decel))*ratio
        reference = check_pose(cfg,p,[],maneuver_bounds(sc),margin).ok
        actual = runtime_problem(sc,cfg,VehicleState(p,speed,0.,0.),0.,.005)
        assert reference == (actual is None)
