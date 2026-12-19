"""Đa giác thân xe, vật cản, vùng sa bàn và kiểm tra va chạm.

Kiểm tra toàn bộ thân xe kể cả phần nhô đầu/đuôi (tài liệu mục 8.4). Với chuyển
động giữa hai mẫu, dùng bao lồi của hai footprint làm xấp xỉ vùng quét; xấp xỉ
này đúng khi bước chuyển động nhỏ so với kích thước xe (bước vật lý 5 ms ở
tốc độ < 0,5 m/s cho dịch chuyển < 2,5 mm).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from threading import RLock
from typing import NamedTuple

from shapely import STRtree
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

from autopark.domain.computation import checkpoint
from autopark.domain.types import Bounds, Obstacle, ParkingSlot, Pose, VehicleConfig


def body_corners(cfg: VehicleConfig, pose: Pose) -> list[tuple[float, float]]:
    """Bốn góc thân xe trong hệ bản đồ: sau-trái, sau-phải, trước-phải, trước-trái."""
    rear = -cfg.rear_overhang
    front = cfg.wheelbase + cfg.front_overhang
    half = cfg.width / 2
    local = [(rear, half), (rear, -half), (front, -half), (front, half)]
    return [pose.to_world(px, py) for px, py in local]


def body_fits_slot(cfg: VehicleConfig, pose: Pose, slot: ParkingSlot) -> bool:
    """Cả bốn góc của thân xe phải ở trong hình chữ nhật của ô C1 đã chọn."""
    center = Pose(slot.cx, slot.cy, slot.yaw)
    corners = (center.to_body(x, y) for x, y in body_corners(cfg, pose))
    return all(abs(x) <= slot.length / 2 and abs(y) <= slot.width / 2 for x, y in corners)


def body_polygon(cfg: VehicleConfig, pose: Pose, margin: float = 0.0) -> Polygon:
    poly = Polygon(body_corners(cfg, pose))
    if margin > 0:
        # join_style=2 (mitre) giữ góc vuông khi nới thân xe
        poly = poly.buffer(margin, join_style=2)
    return poly


@lru_cache(maxsize=1024)
def obstacle_polygon(obs: Obstacle) -> Polygon:
    # Obstacle là dataclass frozen; sửa vị trí/kích thước tạo khóa mới.
    # Shapely 2 dùng geometry bất biến. Cache có giới hạn, dùng chung giữa các lượt mô phỏng.
    return Polygon(obs.corners())


@lru_cache(maxsize=128)
def bounds_polygon(bounds: Bounds) -> Polygon:
    return box(bounds.xmin, bounds.ymin, bounds.xmax, bounds.ymax)


@dataclass(frozen=True, slots=True)
class _SceneGeometry:
    obstacles: tuple[Obstacle, ...]
    polygons: tuple[Polygon, ...]
    tree: STRtree


def _build_scene_geometry(obstacles: tuple[Obstacle, ...]) -> _SceneGeometry:
    # Retain the whole scene, even when it exceeds obstacle_polygon's LRU.
    # Frozen obstacle values (including geometry and IDs), never list identity,
    # form the key: replacing/reordering/appending obstacles cannot go stale.
    polygons = []
    for i, obs in enumerate(obstacles):
        if i % 64 == 0:
            checkpoint()
        polygons.append(obstacle_polygon(obs))
    checkpoint()
    tree = STRtree(polygons)
    tree.geometries.flags.writeable = False
    checkpoint()
    return _SceneGeometry(obstacles, tuple(polygons), tree)


class _SceneCacheInfo(NamedTuple):
    hits: int
    misses: int
    maxsize: int
    currsize: int


class _SceneCache:
    """LRU tám cảnh: so giá trị tuple, tránh băm lại hàng nghìn vật cản ở mỗi bước.

    Vật cản bất biến nên tuple so nhanh khi cùng phần tử, vẫn nhận thay/xóa/đảo thứ tự.
    Dựng cây ngoài khóa; kết quả bị hủy không được giữ, clear vô hiệu lượt dựng đang chạy.
    """

    def __init__(self):
        self._entries = []
        self._lock = RLock()
        self._generation = self._hits = self._misses = 0

    def __call__(self, obstacles):
        with self._lock:
            for index in range(len(self._entries) - 1, -1, -1):
                scene = self._entries[index]
                if scene.obstacles == obstacles:
                    self._entries.append(self._entries.pop(index))
                    self._hits += 1
                    return scene
            self._misses += 1
            generation = self._generation
        scene = _build_scene_geometry(obstacles)
        with self._lock:
            if generation != self._generation:
                return scene
            # Một worker khác có thể đã dựng cùng cảnh trong lúc nhả khóa.
            for index in range(len(self._entries) - 1, -1, -1):
                if self._entries[index].obstacles == obstacles:
                    self._entries.append(self._entries.pop(index))
                    return self._entries[-1]
            self._entries.append(scene)
            if len(self._entries) > 8:
                self._entries.pop(0)
        return scene

    def cache_clear(self):
        with self._lock:
            self._entries.clear()
            self._generation += 1
            self._hits = self._misses = 0

    def cache_info(self):
        with self._lock:
            return _SceneCacheInfo(self._hits, self._misses, 8, len(self._entries))


_scene_geometry = _SceneCache()


def scene_geometry(obstacles: Sequence[Obstacle]) -> _SceneGeometry:
    """Immutable, bounded scene cache shared by exact checks and rasterization.

    Only obstacle geometry is cached here; vehicle dimensions, margins and
    bounds are evaluated by callers on every check.
    """
    checkpoint()  # A cache hit must still observe cancellation/deadlines.
    return _scene_geometry(tuple(obstacles))


@dataclass(frozen=True)
class CollisionResult:
    collides: bool
    obstacle_ids: list[str] = field(default_factory=list)
    out_of_bounds: bool = False
    min_clearance: float = math.inf   # m, tới vật cản hoặc mép sa bàn gần nhất; 0 khi đang chạm

    @property
    def ok(self) -> bool:
        return not self.collides and not self.out_of_bounds

    def describe(self) -> str:
        parts = []
        if self.obstacle_ids:
            parts.append("va chạm " + ", ".join(self.obstacle_ids))
        if self.out_of_bounds:
            parts.append("ra ngoài sa bàn")
        if not parts:
            return f"hở {self.min_clearance * 100:.1f} cm"
        return "; ".join(parts)


def _evaluate(body: Polygon, obstacles: list[Obstacle], bounds: Bounds) -> CollisionResult:
    scene = scene_geometry(obstacles)
    # The index only prunes disjoint envelopes; GEOS still tests exact polygons,
    # including boundary contact. Restore input order (and duplicate IDs).
    hits = scene.tree.query(body, predicate="intersects")
    hit_ids = [scene.obstacles[int(i)].id for i in sorted(hits)]
    checkpoint()
    bp = bounds_polygon(bounds)
    inside = bp.contains(body)
    if hit_ids or not inside:
        clearance = 0.0
    else:
        clearance = body.distance(bp.exterior)
        if scene.polygons:
            nearest = scene.tree.nearest(body)
            clearance = min(clearance, body.distance(scene.polygons[int(nearest)]))
    checkpoint()
    return CollisionResult(
        collides=bool(hit_ids),
        obstacle_ids=hit_ids,
        out_of_bounds=not inside,
        min_clearance=clearance,
    )


def check_pose(cfg: VehicleConfig, pose: Pose, obstacles: list[Obstacle],
               bounds: Bounds, margin: float = 0.0) -> CollisionResult:
    """Kiểm tra một tư thế: thân xe (đã nới `margin`) có chạm vật cản hoặc ra ngoài không."""
    return _evaluate(body_polygon(cfg, pose, margin), obstacles, bounds)


def _sweep_padding(a, b, radius):
    angle = abs(math.atan2(math.sin(b.yaw-a.yaw), math.cos(b.yaw-a.yaw)))
    return radius*(1-math.cos(angle/2)) + a.distance_to(b)/2*math.tan(angle/4)


def swept_polygon(cfg: VehicleConfig, pose_a: Pose, pose_b: Pose, margin: float = 0.0) -> Polygon:
    """Xấp xỉ vùng thân xe quét giữa hai tư thế bằng bao lồi của hai footprint."""
    a = body_polygon(cfg, pose_a, margin)
    b = body_polygon(cfg, pose_b, margin)
    hull = unary_union([a, b]).convex_hull
    # Bao lồi hai đầu có thể bỏ sót góc thân xe quét ra ngoài khi quay.
    # Nới theo độ võng cung của góc thân và tâm trục sau (cung xe đạp).
    radius = math.hypot(max(cfg.rear_overhang, cfg.wheelbase + cfg.front_overhang) + margin,
                        cfg.width / 2 + margin)
    padding = _sweep_padding(pose_a, pose_b, radius)
    return hull.buffer(padding, quad_segs=16) if padding > 1e-12 else hull


def check_motion(cfg: VehicleConfig, pose_a: Pose, pose_b: Pose, obstacles: list[Obstacle],
                 bounds: Bounds, margin: float = 0.0) -> CollisionResult:
    """Kiểm tra chuyển động giữa hai mẫu liên tiếp (không chỉ hai điểm đầu/cuối)."""
    return _evaluate(swept_polygon(cfg, pose_a, pose_b, margin), obstacles, bounds)


def path_clear(cfg: VehicleConfig, poses: Sequence[Pose], obstacles: Sequence[Obstacle],
               bounds: Bounds, clearance: float = 0.) -> bool:
    """Loại các đoạn chắc chắn trống bằng bao ngoài. Đoạn sát biên vẫn kiểm từng cặp."""
    if len(poses) < 2:
        return True
    scene = scene_geometry(obstacles)
    radius = math.hypot(max(cfg.rear_overhang, cfg.wheelbase+cfg.front_overhang), cfg.width/2)
    # Mỗi nhóm gồm tám bước và dùng lại tư thế cuối làm đầu nhóm sau.
    for begin in range(0, len(poses)-1, 8):
        checkpoint()
        group = poses[begin:begin+9]
        corners = [p for pose in group for p in body_corners(cfg, pose)]
        # Bao lồi hai thân nằm trong hộp bao các góc. Nới hộp theo
        # đúng độ võng lớn nhất của swept_polygon và khoảng hở cần giữ.
        pad = max(_sweep_padding(a, b, radius) for a,b in zip(group, group[1:]))
        delta = pad + clearance + 1e-9
        xx, yy = zip(*corners)
        left, right = min(xx)-delta, max(xx)+delta
        bottom, top = min(yy)-delta, max(yy)+delta
        if (bounds.xmin < left and right < bounds.xmax and bounds.ymin < bottom and top < bounds.ymax
                and not len(scene.tree.query(box(left, bottom, right, top)))):
            continue
        for a, b in zip(group, group[1:]):
            check = check_motion(cfg, a, b, obstacles, bounds)
            if not check.ok or check.min_clearance < clearance:
                return False
    return True
