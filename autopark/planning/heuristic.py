"""Khoảng cách trên lưới vật cản dùng bởi bộ Hybrid A* trong portfolio."""
from __future__ import annotations

import heapq
import math
from collections.abc import Sequence
from functools import lru_cache

import numpy as np
from shapely import intersects_xy

from autopark.domain.computation import checkpoint
from autopark.domain.types import Bounds, Obstacle, Pose
from autopark.geometry.footprint import scene_geometry

try:
    from autopark.planning import _kernels
except ImportError:
    _kernels = None


def _raster_windows(xs, ys, extent):
    """Conservative envelope windows, tiled to keep vector work interruptible."""
    xmin, ymin, xmax, ymax = extent
    # One guard cell prevents floating-point envelope rounding from excluding
    # a tangent centre. The original exact predicate still decides occupancy.
    i0 = max(0, int(np.searchsorted(xs, xmin, side="left")) - 1)
    i1 = min(len(xs), int(np.searchsorted(xs, xmax, side="right")) + 1)
    j0 = max(0, int(np.searchsorted(ys, ymin, side="left")) - 1)
    j1 = min(len(ys), int(np.searchsorted(ys, ymax, side="right")) + 1)
    for i in range(i0, i1, 64):
        for j in range(j0, j1, 64):
            checkpoint()
            yield slice(i, min(i + 64, i1)), slice(j, min(j + 64, j1))


@lru_cache(maxsize=16)
def _blocked_grid(bounds: Bounds, obstacles: tuple[Obstacle, ...], res: float,
                  inflate: float, analytic: bool) -> bytes:
    """Cache complete, immutable occupancy by exact scene/grid/inflation values.

    Macro's circular point-to-rectangle inflation and Holonomic's polygonal
    Shapely buffer are deliberately separate predicates, as before.
    """
    checkpoint()
    nx = max(1, int(math.ceil(bounds.width / res)))
    ny = max(1, int(math.ceil(bounds.height / res)))
    xs = bounds.xmin + (np.arange(nx, dtype=float) + 0.5) * res
    ys = bounds.ymin + (np.arange(ny, dtype=float) + 0.5) * res
    blocked = ((xs[:, None] < bounds.xmin + inflate)
               | (xs[:, None] > bounds.xmax - inflate)
               | (ys[None, :] < bounds.ymin + inflate)
               | (ys[None, :] > bounds.ymax - inflate))
    if analytic:
        for obs in obstacles:
            checkpoint()
            c, s = math.cos(obs.yaw), math.sin(obs.yaw)
            hx, hy = obs.width / 2.0, obs.height / 2.0
            ex = abs(c) * hx + abs(s) * hy + abs(inflate)
            ey = abs(s) * hx + abs(c) * hy + abs(inflate)
            extent = (obs.cx - ex, obs.cy - ey, obs.cx + ex, obs.cy + ey)
            for ix, iy in _raster_windows(xs, ys, extent):
                dx, dy = xs[ix, None] - obs.cx, ys[None, iy] - obs.cy
                ax = np.maximum(np.abs(c * dx + s * dy) - hx, 0.0)
                ay = np.maximum(np.abs(-s * dx + c * dy) - hy, 0.0)
                blocked[ix, iy] |= ax * ax + ay * ay <= inflate * inflate
    else:
        for poly in scene_geometry(obstacles).polygons:
            checkpoint()
            # Match Polygon.buffer's original defaults, including corner arcs.
            inflated = poly.buffer(inflate)
            if inflated.is_empty:
                continue
            for ix, iy in _raster_windows(xs, ys, inflated.bounds):
                blocked[ix, iy] |= intersects_xy(inflated, xs[ix, None], ys[None, iy])
    checkpoint()
    return blocked.tobytes()


def blocked_grid(bounds: Bounds, obstacles: Sequence[Obstacle], res: float,
                 inflate: float, *, analytic: bool = False) -> bytes:
    checkpoint()
    blocked = _blocked_grid(bounds, tuple(obstacles), res, inflate, analytic)
    checkpoint()
    return blocked


@lru_cache(maxsize=32)
def _distance_grid(blocked: bytes, ny: int, res: float, gi: int, gj: int) -> tuple[float, ...]:
    """Same 8-neighbour Dijkstra and blocked-cell cost as both original grids."""
    if _kernels is not None:
        return _kernels.distances(blocked, ny, res, gi, gj, checkpoint)
    nx = len(blocked) // ny
    dist = [math.inf] * len(blocked)
    dist[gi * ny + gj] = 0.0
    heap = [(0.0, gi * ny + gj)]
    diag = res * math.sqrt(2.0)
    push, pop = heapq.heappush, heapq.heappop
    while heap:
        checkpoint()
        d, idx = pop(heap)
        if d > dist[idx]:
            continue
        i, j = divmod(idx, ny)
        for di in (-1, 0, 1):
            ni = i + di
            if ni < 0 or ni >= nx:
                continue
            for dj in (-1, 0, 1):
                if di == 0 and dj == 0:
                    continue
                nj = j + dj
                if nj < 0 or nj >= ny:
                    continue
                nidx = ni * ny + nj
                step = diag if (di and dj) else res
                if blocked[nidx]:
                    step *= 4.0
                nd = d + step
                if nd < dist[nidx]:
                    dist[nidx] = nd
                    push(heap, (nd, nidx))
    checkpoint()
    return tuple(dist)


def grid_distances(goal: Pose, bounds: Bounds, obstacles: Sequence[Obstacle],
                   res: float, inflate: float, *, analytic: bool = False) -> tuple[float, ...]:
    blocked = blocked_grid(bounds, obstacles, res, inflate, analytic=analytic)
    nx = max(1, int(math.ceil(bounds.width / res)))
    ny = max(1, int(math.ceil(bounds.height / res)))
    gi = min(max(int((goal.x - bounds.xmin) / res), 0), nx - 1)
    gj = min(max(int((goal.y - bounds.ymin) / res), 0), ny - 1)
    # Distances depend only on occupancy, resolution and the clamped goal cell;
    # this also reuses work across stages/goals when those inputs are identical.
    dist = _distance_grid(blocked, ny, res, gi, gj)
    checkpoint()
    return dist


class HolonomicHeuristic:
    """Khoảng cách 2D tới đích trên lưới có vật cản (Dijkstra từ đích, 8 hướng)."""

    def __init__(self, goal: Pose, bounds: Bounds, obstacles: list[Obstacle], res: float, inflate: float):
        self.goal = goal
        self.res = res
        self.xmin, self.ymin = bounds.xmin, bounds.ymin
        self.nx = max(1, int(math.ceil(bounds.width / res)))
        self.ny = max(1, int(math.ceil(bounds.height / res)))
        blocked = blocked_grid(bounds, obstacles, res, inflate)
        dist = grid_distances(goal, bounds, obstacles, res, inflate)
        self.blocked = tuple(tuple(map(bool, blocked[i * self.ny:(i + 1) * self.ny]))
                             for i in range(self.nx))
        self.dist = tuple(dist[i * self.ny:(i + 1) * self.ny] for i in range(self.nx))

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int((x - self.xmin) / self.res), int((y - self.ymin) / self.res)

    def __call__(self, x: float, y: float) -> float:
        i, j = self.cell(x, y)
        if 0 <= i < self.nx and 0 <= j < self.ny and math.isfinite(self.dist[i][j]):
            return self.dist[i][j]
        return math.hypot(self.goal.x - x, self.goal.y - y)
