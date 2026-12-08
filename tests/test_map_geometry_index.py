"""Indexed/cached preprocessing must preserve the original geometry predicates."""
import heapq
import math
import random
from dataclasses import replace

import pytest
from shapely.geometry import Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from autopark.domain.computation import (
    ComputationCancelled, ComputationControl, ComputationTimedOut, computation_scope,
)
from autopark.domain.types import Bounds, Obstacle, Pose
from autopark.geometry import footprint as fp
from autopark.planning import heuristic as hg
from autopark.planning.cand_lattice_macro import _GridHeuristic


def _full_scan(body, obstacles, bounds):
    """Original exact oracle, deliberately independent of all new caches."""
    hits, clearance = [], math.inf
    for obs in obstacles:
        polygon = Polygon(obs.corners())
        if body.intersects(polygon):
            hits.append(obs.id)
            clearance = 0.0
        else:
            clearance = min(clearance, body.distance(polygon))
    boundary = box(bounds.xmin, bounds.ymin, bounds.xmax, bounds.ymax)
    inside = boundary.contains(body)
    clearance = min(clearance, body.distance(boundary.exterior)) if inside else 0.0
    return fp.CollisionResult(bool(hits), hits, not inside, clearance)


def _old_blocked(bounds, obstacles, res, inflate, analytic):
    nx, ny = max(1, math.ceil(bounds.width / res)), max(1, math.ceil(bounds.height / res))
    buffered = unary_union([Polygon(o.corners()).buffer(inflate) for o in obstacles])
    result = bytearray(nx * ny)
    for i in range(nx):
        x = bounds.xmin + (i + 0.5) * res
        for j in range(ny):
            y = bounds.ymin + (j + 0.5) * res
            blocked = not (bounds.xmin + inflate <= x <= bounds.xmax - inflate
                           and bounds.ymin + inflate <= y <= bounds.ymax - inflate)
            if not blocked and analytic:
                for obs in obstacles:
                    c, s = math.cos(obs.yaw), math.sin(obs.yaw)
                    dx, dy = x - obs.cx, y - obs.cy
                    ax = max(abs(c * dx + s * dy) - obs.width / 2.0, 0.0)
                    ay = max(abs(-s * dx + c * dy) - obs.height / 2.0, 0.0)
                    if ax * ax + ay * ay <= inflate * inflate:
                        blocked = True
                        break
            elif not blocked:
                blocked = buffered.intersects(Point(x, y))
            result[i * ny + j] = blocked
    return bytes(result)


def _old_distances(blocked, goal, bounds, res):
    nx, ny = max(1, math.ceil(bounds.width / res)), max(1, math.ceil(bounds.height / res))
    gi = min(max(int((goal.x - bounds.xmin) / res), 0), nx - 1)
    gj = min(max(int((goal.y - bounds.ymin) / res), 0), ny - 1)
    dist = [[math.inf] * ny for _ in range(nx)]
    dist[gi][gj] = 0.0
    heap = [(0.0, gi, gj)]
    while heap:
        d, i, j = heapq.heappop(heap)
        if d > dist[i][j]:
            continue
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                ni, nj = i + di, j + dj
                if (di == dj == 0) or not (0 <= ni < nx and 0 <= nj < ny):
                    continue
                step = res * math.sqrt(2.0) if di and dj else res
                if blocked[ni * ny + nj]:
                    step *= 4.0
                nd = d + step
                if nd < dist[ni][nj]:
                    dist[ni][nj] = nd
                    heapq.heappush(heap, (nd, ni, nj))
    return tuple(value for column in dist for value in column)


def _obstacles(count=36):
    rng = random.Random(1208)
    return [Obstacle(str(i), rng.uniform(-0.4, 2.4), rng.uniform(-0.3, 2.1),
                     rng.uniform(0.001, 0.4), rng.uniform(0.001, 0.3),
                     rng.uniform(-math.pi, math.pi), "unknown" if i % 3 else "box")
            for i in range(count)]


@pytest.mark.parametrize("margin", [0.0, 0.015, 0.06])
def test_index_matches_full_scan_for_rotations_clearances_and_sweeps(cfg, margin):
    obstacles, bounds = _obstacles(), Bounds(-0.4, -0.3, 2.4, 2.1)
    rng = random.Random(42)
    for _ in range(24):
        a = Pose(rng.uniform(-0.4, 2.4), rng.uniform(-0.3, 2.1), rng.uniform(-math.pi, math.pi))
        b = Pose(a.x + rng.uniform(-0.3, 0.3), a.y + rng.uniform(-0.3, 0.3),
                 a.yaw + rng.uniform(-0.5, 0.5))
        assert fp.check_pose(cfg, a, obstacles, bounds, margin) == _full_scan(
            fp.body_polygon(cfg, a, margin), obstacles, bounds)
        assert fp.check_motion(cfg, a, b, obstacles, bounds, margin) == _full_scan(
            fp.swept_polygon(cfg, a, b, margin), obstacles, bounds)


def test_touching_ids_order_duplicates_and_bounds_semantics():
    body, bounds = box(0, 0, 1, 1), Bounds(0, 0, 3, 3)
    obstacles = [Obstacle("z", 1.5, 0.5, 1, 1, kind="unknown"),
                 Obstacle("a", 0.5, 1.5, 1, 1), Obstacle("z", 0.5, 0.5, 0.1, 0.1)]
    result = fp._evaluate(body, obstacles, bounds)
    assert result == _full_scan(body, obstacles, bounds)
    assert result.obstacle_ids == ["z", "a", "z"]
    assert result.min_clearance == 0.0
    assert fp._evaluate(body, [], bounds) == _full_scan(body, [], bounds)
    # A positive gap must not be swallowed by an envelope tolerance.
    separated = [replace(obstacles[0], cx=math.nextafter(1.5, math.inf))]
    assert not fp._evaluate(body, separated, Bounds(-2, -2, 3, 3)).collides


def test_scene_over_1024_keeps_polygons_and_uses_index(monkeypatch, cfg):
    obstacles = [Obstacle(f"large-{i}", 2 + i % 35 * 0.22, 2 + i // 35 * 0.23,
                          0.08, 0.05, (i % 5) * 0.3, "unknown") for i in range(1100)]
    fp._scene_geometry.cache_clear()
    original_polygon, original_distance = fp.obstacle_polygon, BaseGeometry.distance
    builds = distances = 0

    def polygon(obs):
        nonlocal builds
        builds += 1
        return original_polygon(obs)

    def distance(body, other):
        nonlocal distances
        distances += 1
        return original_distance(body, other)

    monkeypatch.setattr(fp, "obstacle_polygon", polygon)
    scene = fp.scene_geometry(obstacles)
    original_polygon.cache_clear()  # Even eviction of every per-obstacle entry is harmless.
    assert fp.scene_geometry(list(obstacles)) is scene
    monkeypatch.setattr(BaseGeometry, "distance", distance)
    result = fp.check_pose(cfg, Pose(1.4, 2.0, 0), obstacles, Bounds(-10, -10, 12, 12))
    assert result.ok
    assert 0 < result.min_clearance < 1.0
    assert distances <= 2  # Exact nearest obstacle plus boundary, never all 1100 distances.
    assert builds == 1100
    bounds, pose = Bounds(-10, -10, 12, 12), Pose(1.4, 2.0, 0)
    assert result == _full_scan(fp.body_polygon(cfg, pose), obstacles, bounds)
    end = Pose(2.2, 2.1, 0.4)
    assert fp.check_motion(cfg, pose, end, obstacles, bounds, 0.02) == _full_scan(
        fp.swept_polygon(cfg, pose, end, 0.02), obstacles, bounds)
    assert builds == 1100


def test_scene_vehicle_margin_and_bounds_edits_cannot_reuse_stale_results(cfg):
    obstacles = [Obstacle("same-id", 1.0, 0.5, 0.2, 0.1, kind="unknown")]
    scene = fp.scene_geometry(obstacles)
    bounds, pose = Bounds(-1, -1, 2, 2), Pose(0.5, 0.5, 0)
    for changes in ({"cx": 0.7}, {"cy": 0.6}, {"width": 0.8}, {"height": 0.8},
                    {"yaw": math.pi / 3}, {"id": "edited"}, {"kind": "box"}):
        obstacles[0] = replace(scene.obstacles[0], **changes)
        assert fp.scene_geometry(obstacles) is not scene
        for vehicle, margin, area in ((cfg, 0.0, bounds), (replace(cfg, width=0.7), 0.04, bounds),
                                      (cfg, 0.06, replace(bounds, xmax=0.75))):
            body = fp.body_polygon(vehicle, pose, margin)
            assert fp.check_pose(vehicle, pose, obstacles, area, margin) == _full_scan(body, obstacles, area)
    obstacles[:] = scene.obstacles
    restored = fp.scene_geometry(obstacles)  # Earlier versions may have been LRU-evicted.
    obstacles.append(Obstacle("added", 0.6, 0.5, 0.1, 0.1))
    assert fp.check_pose(cfg, pose, obstacles, bounds).obstacle_ids == ["added"]
    obstacles.pop()
    assert fp.scene_geometry(obstacles) is restored
    assert fp.check_pose(cfg, pose, obstacles, bounds).ok


@pytest.mark.parametrize("analytic", [False, True])
@pytest.mark.parametrize("inflate", [-0.02, 0.0, 0.035, 0.1])
def test_raster_and_distances_match_original_predicates(analytic, inflate):
    bounds, obstacles, res = Bounds(-0.3, -0.2, 2.1, 1.9), _obstacles(12), 0.07
    goal = Pose(1.8, 1.7, 0.3)
    blocked = _old_blocked(bounds, obstacles, res, inflate, analytic)
    assert hg.blocked_grid(bounds, obstacles, res, inflate, analytic=analytic) == blocked
    expected = _old_distances(blocked, goal, bounds, res)
    assert hg.grid_distances(goal, bounds, obstacles, res, inflate, analytic=analytic) == expected
    grid = _GridHeuristic(goal, bounds, obstacles, res, inflate) if analytic else hg.HolonomicHeuristic(
        goal, bounds, obstacles, res, inflate)
    actual = grid.dist if analytic else tuple(v for column in grid.dist for v in column)
    assert actual == expected
    assert grid(20, 20) == math.hypot(goal.x - 20, goal.y - 20)


def test_analytic_circle_and_shapely_buffer_keep_distinct_corner_semantics():
    theta, radius = math.pi / 64, 0.09999
    obs = Obstacle("corner", -radius * math.cos(theta) - 0.1,
                   -radius * math.sin(theta) - 0.1, 0.2, 0.2)
    bounds = Bounds(-0.5, -0.5, 0.5, 0.5)
    assert hg.blocked_grid(bounds, [obs], 1.0, 0.1, analytic=True) == b"\x01"
    assert hg.blocked_grid(bounds, [obs], 1.0, 0.1) == b"\x00"


@pytest.mark.parametrize("analytic", [False, True])
def test_raster_includes_tangent_centres_and_small_inflation_changes(analytic):
    bounds = Bounds(-0.5, -0.5, 0.5, 0.5)
    obs = Obstacle("unknown-edge", -0.375, 0, 0.25, 0.25, kind="unknown")
    # The only centre is exactly 0.25 m from the rectangle's right edge.
    assert hg.blocked_grid(bounds, [obs], 1, 0.25, analytic=analytic) == b"\x01"
    assert hg.blocked_grid(bounds, [obs], 1, 0.249999, analytic=analytic) == b"\x00"
    obs = replace(obs, cx=-0.125)  # Exact contact with an uninflated rectangle.
    assert hg.blocked_grid(bounds, [obs], 1, 0.0, analytic=analytic) == b"\x01"


@pytest.mark.parametrize("analytic", [False, True])
def test_grid_cache_reuse_and_exact_invalidation(analytic):
    bounds, obstacles, goal = Bounds(0, 0, 2, 2), _obstacles(3), Pose(1.3, 1.4, 0)
    initial = hg.grid_distances(goal, bounds, obstacles, 0.1, 0.03, analytic=analytic)
    assert hg.grid_distances(replace(goal, yaw=1.2), bounds, list(obstacles), 0.1, 0.03,
                             analytic=analytic) is initial
    assert isinstance(initial, tuple)
    for area, obs, res, inflate, target in (
        (bounds, [replace(obstacles[0], cx=1.1), *obstacles[1:]], 0.1, 0.03, goal),
        (replace(bounds, xmin=-0.1), obstacles, 0.1, 0.03, goal),
        (bounds, obstacles, 0.12, 0.03, goal),
        (bounds, obstacles, 0.1, 0.030001, goal),
        (bounds, obstacles, 0.1, 0.1, goal),
        (bounds, obstacles, 0.1, 0.03, Pose(-1, 3, 0)),
        (bounds, [], 0.1, 0.03, goal),
    ):
        blocked = _old_blocked(area, obs, res, inflate, analytic)
        assert hg.grid_distances(target, area, obs, res, inflate, analytic=analytic) == _old_distances(
            blocked, target, area, res)


@pytest.mark.parametrize("operation", ["scene", "raster", "analytic", "distance"])
@pytest.mark.parametrize("error", [ComputationCancelled, ComputationTimedOut])
def test_interrupted_preprocessing_never_caches_partial_results(monkeypatch, operation, error):
    obstacles, bounds = _obstacles(140), Bounds(0, 0, 2, 2)
    if operation == "scene":
        module, cache = fp, fp._scene_geometry
        build = lambda: fp.scene_geometry(obstacles)
    elif operation == "distance":
        module, cache = hg, hg._distance_grid
        build = lambda: hg._distance_grid(bytes(400), 20, 0.1, 10, 10)
    else:
        module, cache = hg, hg._blocked_grid
        build = lambda: hg.blocked_grid(bounds, obstacles, 0.1, 0.03, analytic=operation == "analytic")
    cache.cache_clear()
    checks = 0

    def interrupt():
        nonlocal checks
        checks += 1
        if checks == 4:
            raise error()

    with monkeypatch.context() as patch:
        patch.setattr(module, "checkpoint", interrupt)
        with pytest.raises(error):
            build()
    assert cache.cache_info().currsize == 0
    assert build() is not None
    assert cache.cache_info().currsize == 1


def test_cache_hits_remain_cancellable():
    obstacles, bounds, goal = _obstacles(2), Bounds(0, 0, 2, 2), Pose(1, 1, 0)
    calls = (lambda: fp.scene_geometry(obstacles),
             lambda: hg.grid_distances(goal, bounds, obstacles, 0.1, 0.03),
             lambda: hg.grid_distances(goal, bounds, obstacles, 0.1, 0.03, analytic=True))
    for call in calls:
        call()
        control = ComputationControl()
        with computation_scope(control):
            control.cancel()
            with pytest.raises(ComputationCancelled):
                call()
