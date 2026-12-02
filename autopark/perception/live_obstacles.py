"""Khối đứng từ LiDAR cho cảnh 3D bám xe (thêm 30/11/2026), chỉ để hiển thị, không dùng để lái.

```
điểm LiDAR (hệ xe)
├── xếp theo góc quanh tâm C1, nối điểm gần nhau thành chuỗi
│   └── mỗi đoạn dựng một tấm đứng cao `height` (mặc định 20 cm) → camera dán ảnh lên tấm
└── bảng che theo từng camera: theo mỗi hướng, khoảng cách tới vật gần nhất
    └── điểm sàn nằm SAU vật (nhìn từ camera) không lấy ảnh camera đó → hết vệt vật bị kéo đổ xuống sàn
```

Giả định: vật LiDAR thấy (mặt quét 16 cm) cao hơn camera (≈ 6–7 cm), nên che hết phần sàn phía sau nó. Chiều cao thật
của vật chưa đo: mọi tấm cao như nhau. Mặt sau và mặt trên vật không camera nào thấy nên để màu trơn.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

WALL_HEIGHT_M = 0.20
MAX_GAP_M = 0.08              # hai điểm liền nhau (theo góc) xa hơn thế này thì thuộc hai vật khác nhau
LONE_HALF_WIDTH_M = 0.012     # điểm lẻ: tấm hẹp quay về phía C1
MAX_RANGE_M = 2.4             # ngoài thành bát thì bỏ
OCCLUSION_BINS = 720          # 0,5° mỗi ô
FAR_M = 99.0                  # hướng không có vật
SCAN_SECTORS = 72             # 5° mỗi dải, chỉ để mô tả mức phủ điểm đo
MAX_LINK_ANGLE_DEG = 12.0     # không nối tấm đứng qua khoảng trống góc lớn


@dataclass(frozen=True)
class ScanEvidence:
    """Điểm đo ở mặt quét C1; hướng không có điểm dùng được là CHƯA BIẾT, không phải ô trống."""

    points: np.ndarray
    covered: np.ndarray
    source_id: str
    usable_beams: int
    total_beams: int

    @property
    def unknown_sectors(self) -> int:
        return int(len(self.covered) - np.count_nonzero(self.covered))


def scan_evidence(scan, origin_xy, yaw_rad: float = 0.0, *, body=None,
                  max_range: float = MAX_RANGE_M, sectors: int = SCAN_SECTORS) -> ScanEvidence:
    """Giữ điểm hữu hạn, dương, trong tầm hiển thị và ngoài thân xe; không suy đoán tia không phản hồi."""
    n = len(scan.angles_rad)
    source = scan.stamp.source_id
    covered = np.zeros(sectors, bool)
    if not scan.stamp.valid:
        return ScanEvidence(np.zeros((0, 2), np.float64), covered, source, 0, n)
    angles = np.asarray(scan.angles_rad, np.float64) + yaw_rad
    ranges = np.asarray(scan.ranges_m, np.float64)
    good = np.isfinite(angles) & np.isfinite(ranges) & (ranges > 0.0) & (ranges <= max_range)
    a, r = angles[good], ranges[good]
    points = np.asarray(origin_xy, np.float64) + np.column_stack((r * np.cos(a), r * np.sin(a)))
    outside = _outside_body(points, body)
    points = points[outside]
    idx = (np.floor((a[outside] / (2 * math.pi)) % 1.0 * sectors).astype(np.int64)) % sectors
    covered[idx] = True
    return ScanEvidence(points, covered, source, len(points), n)


MAP_MATCHED, MAP_NEW, MAP_UNCERTAIN = 0, 1, 2


def classify_map_returns(lmap, points_xy, *, threshold_m: float = 0.10) -> np.ndarray:
    """Phân loại điểm LiDAR theo *bản đồ*: chỉ gọi vật mới nếu rơi vào ô FREE đã biết
    và xa vật đã ghi. UNKNOWN/ngoài lưới không được coi là trống hay là thay đổi đã xác nhận."""
    from autopark.perception.costmap import FREE, OCCUPIED

    points = np.asarray(points_xy, np.float64).reshape(-1, 2)
    out = np.full(len(points), MAP_UNCERTAIN, dtype=np.uint8)
    finite = np.flatnonzero(np.all(np.isfinite(points), axis=1))
    if not len(finite):
        return out
    p = points[finite]
    cols = np.floor((p[:, 0] - lmap.grid.x_min) / lmap.res).astype(np.int64)
    rows = np.floor((p[:, 1] - lmap.grid.y_min) / lmap.res).astype(np.int64)
    inside = (rows >= 0) & (rows < lmap.states.shape[0]) & (cols >= 0) & (cols < lmap.states.shape[1])
    if not inside.any():
        return out
    inds = finite[inside]
    cells = lmap.states[rows[inside], cols[inside]]
    d, _, _, distance_valid = lmap.distance_at(points[inds, 0], points[inds, 1])
    out[inds[(cells == OCCUPIED) | ((cells == FREE) & distance_valid & (d <= threshold_m))]] = MAP_MATCHED
    out[inds[(cells == FREE) & distance_valid & (d > threshold_m)]] = MAP_NEW
    return out


@dataclass(frozen=True)
class Walls:
    """Tam giác các tấm đứng (N, 3) và các đoạn mép trên (M, 2, 3) để vẽ viền."""

    triangles: np.ndarray
    top_edges: np.ndarray

    @property
    def empty(self) -> bool:
        return len(self.triangles) == 0


def _outside_body(points: np.ndarray, body, margin: float = 0.02) -> np.ndarray:
    if body is None:
        return np.ones(len(points), bool)
    x, y = points[:, 0], points[:, 1]
    inside = ((x > body.x_min - margin) & (x < body.x_max + margin)
              & (y > body.y_min - margin) & (y < body.y_max + margin))
    return ~inside


def obstacle_walls(points_xy, origin_xy, *, height: float = WALL_HEIGHT_M, max_gap: float = MAX_GAP_M,
                   max_range: float = MAX_RANGE_M, body=None) -> Walls:
    """Điểm LiDAR (N, 2) hệ xe → các tấm đứng nối điểm liền nhau. `origin_xy` là tâm quay C1 trong hệ xe."""
    pts = np.asarray(points_xy, np.float64).reshape(-1, 2)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    origin = np.asarray(origin_xy, np.float64)
    rel = pts - origin
    keep = (np.hypot(rel[:, 0], rel[:, 1]) <= max_range) & _outside_body(pts, body)
    pts, rel = pts[keep], rel[keep]
    if len(pts) == 0:
        return Walls(np.zeros((0, 3), np.float32), np.zeros((0, 2, 3), np.float32))
    angles = np.arctan2(rel[:, 1], rel[:, 0])
    order = np.argsort(angles)
    angles = angles[order]
    pts = pts[order]
    nxt = np.roll(pts, -1, axis=0)
    gaps = np.hypot(*(nxt - pts).T)
    angle_gaps = (np.roll(angles, -1) - angles) % (2 * math.pi)
    linked = (gaps <= max_gap) & (angle_gaps <= math.radians(MAX_LINK_ANGLE_DEG))
    if len(pts) == 1:
        linked[:] = False
    segments = [(pts[i], nxt[i]) for i in np.flatnonzero(linked)]
    # điểm không nối với điểm nào (cả trước lẫn sau): tấm hẹp vuông góc tia C1
    prev_linked = np.roll(linked, 1)
    for i in np.flatnonzero(~linked & ~prev_linked):
        d = pts[i] - origin
        n = np.hypot(*d)
        side = np.array([-d[1], d[0]]) / max(n, 1e-9) * LONE_HALF_WIDTH_M
        segments.append((pts[i] - side, pts[i] + side))
    tris, edges = [], []
    for a, b in segments:
        a0, b0 = (a[0], a[1], 0.0), (b[0], b[1], 0.0)
        a1, b1 = (a[0], a[1], height), (b[0], b[1], height)
        tris.extend((a0, b0, b1, a0, b1, a1))
        edges.append((a1, b1))
    return Walls(np.asarray(tris, np.float32).reshape(-1, 3), np.asarray(edges, np.float32).reshape(-1, 2, 3))


def occlusion_ranges(camera_xy, points_xy, *, bins: int = OCCLUSION_BINS, spread: int = 1, body=None) -> np.ndarray:
    """Bảng (số camera, `bins`): theo mỗi hướng quanh camera (ô 0 = trục +x, ngược chiều kim đồng hồ), khoảng cách mặt
    phẳng từ camera tới điểm LiDAR gần nhất; không có vật = `FAR_M`. `spread` nới thêm ô hai bên (che kín khe giữa tia)."""
    cams = np.asarray(camera_xy, np.float64).reshape(-1, 2)
    table = np.full((len(cams), bins), FAR_M, np.float32)
    pts = np.asarray(points_xy, np.float64).reshape(-1, 2)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    pts = pts[_outside_body(pts, body)]
    if len(pts) == 0:
        return table
    for k, cam in enumerate(cams):
        d = pts - cam
        dist = np.hypot(d[:, 0], d[:, 1]).astype(np.float32)
        idx = (np.floor((np.arctan2(d[:, 1], d[:, 0]) / (2 * math.pi)) % 1.0 * bins).astype(np.int64)) % bins
        for off in range(-spread, spread + 1):
            np.minimum.at(table[k], (idx + off) % bins, dist)
    return table


def occluded(table: np.ndarray, camera_xy, points_xy, *, margin: float = 0.04) -> np.ndarray:
    """Tra bảng như shader: (số camera, N) True khi điểm nằm sau vật gần nhất theo hướng đó (dùng cho test, bản CPU)."""
    cams = np.asarray(camera_xy, np.float64).reshape(-1, 2)
    pts = np.asarray(points_xy, np.float64).reshape(-1, 2)
    bins = table.shape[1]
    out = np.zeros((len(cams), len(pts)), bool)
    for k, cam in enumerate(cams):
        d = pts - cam
        idx = (np.floor((np.arctan2(d[:, 1], d[:, 0]) / (2 * math.pi)) % 1.0 * bins).astype(np.int64)) % bins
        out[k] = np.hypot(d[:, 0], d[:, 1]) > table[k, idx] + margin
    return out


class MotionDirection:
    """Xe đang tiến hay lùi, từ tư thế xe theo odometry LiDAR (hệ odometry). Đổi chiều chỉ khi đã đi đủ `threshold_m`
    theo chiều mới trong `window_s` giây, để rung nhẹ khi đứng yên không làm camera ảo nhảy qua lại."""

    def __init__(self, *, window_s: float = 0.6, threshold_m: float = 0.03):
        self.window_s, self.threshold_m = window_s, threshold_m
        self.history: list[tuple[float, np.ndarray]] = []
        self.epoch = None
        self.reversing = False

    def update(self, t: float, vehicle_pose, epoch=None) -> bool:
        if epoch != self.epoch:
            self.history.clear()
            self.epoch = epoch
        pose = np.asarray(vehicle_pose, np.float64)
        self.history.append((t, pose))
        while len(self.history) > 2 and t - self.history[0][0] > self.window_s:
            self.history.pop(0)
        t0, p0 = self.history[0]
        if t - t0 > 0:
            d = pose[:2] - p0[:2]
            forward = math.cos(p0[2]) * d[0] + math.sin(p0[2]) * d[1]
            if forward < -self.threshold_m:
                self.reversing = True
            elif forward > self.threshold_m:
                self.reversing = False
        return self.reversing
