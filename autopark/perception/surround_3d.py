"""Cảnh 3D quanh xe từ bốn camera (thêm 26/11/2026), chỉ để hiển thị, không dùng để lái.

```
4 ảnh camera
└── dán lên mặt hình bát quanh xe (đáy = sàn phẳng, thành cong dần lên)
    └── nhìn bát từ một camera ảo (xoay, phóng to)
        └── vẽ chồng: thân xe, điểm LiDAR, ô đỗ, đường đi
```

Cách tính: khi đổi góc nhìn, dựng một **bảng tra** (mỗi pixel màn hình → điểm trên bát → pixel của từng camera và trọng
số trộn). Mỗi khung hình chỉ cần `cv2.remap` theo bảng, vài mili giây. Camera lấy từ `surround_view.display_cameras`:
đủ ngoại tham đã đo thì dùng, không thì xem thử bằng gá giả định.

Giới hạn: mặt bát giả định mọi thứ nằm trên sàn hoặc trên thành bát, nên vật cao sát xe bị kéo méo (như camera 360° của ô
tô). Đúng tỷ lệ chỉ khi có ngoại tham đo bằng bốn tờ ChArUco.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
import math

import cv2
import numpy as np

from . import bev
from .fisheye_calib import LIVE_SIZE

SKY_TOP = np.array([46, 33, 24], np.float32)        # BGR: nền trên (tối)
SKY_BOTTOM = np.array([24, 19, 14], np.float32)
BODY_HEIGHT_M = 0.11
FLOOR_FEATHER = 0.10                                # mép ảnh nhìn từ trên trộn dần sang ảnh camera (tỉ lệ bề rộng)
LIDAR_HEIGHT_M = 0.16                               # khi cấu hình gá chưa ghi chiều cao


@dataclass(frozen=True)
class Bowl:
    """Mặt bát quanh tâm thân xe: sàn phẳng tới `floor_radius_m`, rồi thành bát.

    Thành bát (29/11/2026): z = wall_height·(1 − e^(−(r − floor_radius)/wall_length)), cao dần nhưng không quá
    `wall_height_m`. Camera gá cao ≈ 6–7 cm và chúc 30° nên chỉ thấy tới đường chân trời: phần thành bát cao hơn camera
    không bao giờ có ảnh (trước đây z = curvature·(r − R)² vượt lên vài mét, thành các mảng tối lớn). `wall_height_m=None`
    thì dùng lại dạng parabol cũ. Đáy 0,45 m ≈ 1,5 lần chiều dài xe (trước là 0,9 m, vật trong khoảng đó bị dán bẹp xuống
    sàn) và nằm trong vùng ảnh nhìn từ trên (±0,5 m) để mặt sàn lấy ảnh BEV đã lấp vùng mù."""

    center_xy: tuple[float, float] = (0.1, 0.0)
    floor_radius_m: float = 0.45
    curvature: float = 0.9
    rim_radius_m: float = 2.5
    wall_height_m: float | None = 0.05
    wall_length_m: float = 0.5

    def height(self, r: np.ndarray) -> np.ndarray:
        extra = np.clip(r - self.floor_radius_m, 0.0, None)
        if self.wall_height_m is None:
            return self.curvature * extra * extra
        return self.wall_height_m * (1.0 - np.exp(-extra / self.wall_length_m))


@dataclass(frozen=True)
class View:
    """Camera ảo nhìn về `target`: phương vị (0 = đứng trước xe, 90 = bên trái, 180 = sau xe), góc ngẩng, khoảng cách."""

    azimuth_deg: float = 210.0
    elevation_deg: float = 35.0
    distance_m: float = 1.0
    fov_deg: float = 60.0
    width: int = 960
    height: int = 600
    target: tuple[float, float, float] = (0.1, 0.0, 0.03)

    def clamped(self) -> "View":
        return replace(self, azimuth_deg=self.azimuth_deg % 360.0,
                       elevation_deg=min(max(self.elevation_deg, MIN_ELEVATION_DEG), 89.5),
                       distance_m=min(max(self.distance_m, 0.5), 2.2))

    def scaled(self, factor: float) -> "View":
        return replace(self, width=max(32, int(self.width * factor)), height=max(20, int(self.height * factor)))

    def basis(self):
        """(vị trí camera, trục phải, trục xuống, trục nhìn) trong hệ xe."""
        # Giữ hợp đồng trả mảng độc lập: caller sửa kết quả không làm hỏng lần chiếu sau.
        return tuple(vector.copy() for vector in self._basis_vectors)

    @cached_property
    def _basis_vectors(self):
        """View bất biến: tính cơ sở một lần; replace(View, ...) tự có cache riêng."""
        az, el = math.radians(self.azimuth_deg), math.radians(self.elevation_deg)
        target = np.asarray(self.target, np.float64)
        position = target + self.distance_m * np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az),
                                                        math.sin(el)])
        forward = target - position
        forward /= np.linalg.norm(forward)
        up = np.array([0.0, 0.0, 1.0]) if abs(forward[2]) < 0.98 else np.array([math.cos(az + math.pi),
                                                                               math.sin(az + math.pi), 0.0])
        right = np.cross(forward, up)
        right /= np.linalg.norm(right)
        down = np.cross(forward, right)
        for vector in (position, right, down, forward):
            vector.flags.writeable = False
        return position, right, down, forward

    @property
    def focal_px(self) -> float:
        return (self.width / 2) / math.tan(math.radians(self.fov_deg) / 2)

    def project(self, points: np.ndarray):
        """Điểm (N, 3) hệ xe → (u, v, nhìn thấy?) trên ảnh của camera ảo."""
        position, right, down, forward = self._basis_vectors
        rel = np.asarray(points, np.float64).reshape(-1, 3) - position
        z = rel @ forward
        ok = z > 1e-3
        with np.errstate(divide="ignore", invalid="ignore"):
            u = self.width / 2 - 0.5 + self.focal_px * (rel @ right) / z
            v = self.height / 2 - 0.5 + self.focal_px * (rel @ down) / z
        return u, v, ok


def fog_range(bowl: "Bowl") -> tuple[float, float]:
    """Bán kính bắt đầu / hết chìm vào nền: ngoài ảnh nhìn từ trên (±0,5 m) camera chỉ còn thấy sàn rất xiên và các
    hình nêm không ai thấy, nên cho mờ hẳn trước ≈ 1 m."""
    return bowl.floor_radius_m, bowl.floor_radius_m + 0.55


MIN_ELEVATION_DEG = 12.0         # thấp hơn thì phần lớn khung hình là trời/thành bát mà camera không thấy
MIN_CAMERA_HEIGHT_M = 0.03       # camera ảo không xuống thấp hơn mặt đất chừng này
BOWL_CLEARANCE_M = 0.05          # và luôn ở trong lòng bát, cao hơn thành bát tại chỗ đứng chừng này


def limit_view(view: View, bowl: Bowl) -> View:
    """Giới hạn góc nhìn: camera ảo không xuống dưới đất và không chui ra sau thành bát.

    Kéo xuống quá giới hạn thì góc ngẩng dừng ở mức thấp nhất còn hợp lệ (tìm bằng chia đôi)."""
    view = view.clamped()

    def ok(elevation: float) -> bool:
        position = replace(view, elevation_deg=elevation).basis()[0]
        r = math.hypot(position[0] - bowl.center_xy[0], position[1] - bowl.center_xy[1])
        floor = MIN_CAMERA_HEIGHT_M if r <= bowl.floor_radius_m else float(bowl.height(r)) + BOWL_CLEARANCE_M
        return position[2] >= max(floor, MIN_CAMERA_HEIGHT_M)

    if ok(view.elevation_deg):
        return view
    lo, hi = view.elevation_deg, 89.5
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if ok(mid) else (mid, hi)
    return replace(view, elevation_deg=hi)


PRESETS: dict[str, tuple[str, View]] = {
    "sau_trai": ("Sau trái", View(azimuth_deg=150.0)),
    "sau": ("Phía sau", View(azimuth_deg=180.0)),
    "sau_phai": ("Sau phải", View(azimuth_deg=210.0)),
    "truoc": ("Phía trước", View(azimuth_deg=0.0, elevation_deg=30.0)),
    "tren": ("Từ trên", View(azimuth_deg=180.0, elevation_deg=89.5, distance_m=1.4)),
}


def _ray_hits(view: View, bowl: Bowl, width: int, height: int, steps: int = 32, refine: int = 8):
    position, right, down, forward = view.basis()
    f = view.focal_px * width / view.width
    us = (np.arange(width, dtype=np.float32) - (width / 2 - 0.5)) / f
    vs = (np.arange(height, dtype=np.float32) - (height / 2 - 0.5)) / f
    gu, gv = np.meshgrid(us, vs)
    rays = (forward[None, None, :] + gu[..., None] * right[None, None, :] + gv[..., None] * down[None, None, :])
    rays = (rays / np.linalg.norm(rays, axis=2, keepdims=True)).astype(np.float32).reshape(-1, 3)
    origin = position.astype(np.float32)
    cx, cy = bowl.center_xy
    points = np.zeros_like(rays)
    hit = np.zeros(len(rays), bool)

    # 1) Tia rơi xuống sàn phẳng (trong bán kính sàn): giao điểm tính thẳng.
    with np.errstate(divide="ignore", invalid="ignore"):
        t_floor = np.where(rays[:, 2] < -1e-6, -origin[2] / rays[:, 2], np.inf)
    p_floor = origin + np.where(np.isfinite(t_floor), t_floor, 0.0)[:, None] * rays
    floor = np.isfinite(t_floor) & (np.hypot(p_floor[:, 0] - cx, p_floor[:, 1] - cy) <= bowl.floor_radius_m)
    points[floor] = p_floor[floor]
    points[floor, 2] = 0.0
    hit[floor] = True

    # 2) Tia còn lại: dò từng bước tới khi chạm thành bát rồi chia đôi cho chính xác.
    rest = np.flatnonzero(~floor)
    if len(rest):
        d = rays[rest]

        def surface(t):
            q = origin + t[:, None] * d
            r = np.hypot(q[:, 0] - cx, q[:, 1] - cy)
            return q[:, 2] - bowl.height(r)

        far = 2.0 * (view.distance_m + bowl.rim_radius_m)
        lo = np.zeros(len(rest), np.float32)
        hi = np.zeros(len(rest), np.float32)
        found = np.zeros(len(rest), bool)
        previous = 0.0
        for t in np.linspace(0.0, far, steps + 1, dtype=np.float32)[1:]:
            crossed = (surface(np.full(len(rest), t, np.float32)) <= 0) & ~found
            lo[crossed], hi[crossed] = previous, t
            found |= crossed
            previous = t
        for _ in range(refine):
            mid = 0.5 * (lo + hi)
            below = surface(mid) <= 0
            hi = np.where(below, mid, hi)
            lo = np.where(below, lo, mid)
        q = origin + (0.5 * (lo + hi))[:, None] * d
        rq = np.hypot(q[:, 0] - cx, q[:, 1] - cy)
        q[:, 2] = bowl.height(rq)                      # đặt đúng lên mặt bát (bỏ sai số chia đôi)
        ok = found & (rq <= bowl.rim_radius_m)
        points[rest[ok]] = q[ok]
        hit[rest[ok]] = True
    return points.reshape(height, width, 3), hit.reshape(height, width)


def bowl_points(view: View, bowl: Bowl, subsample: int = 2):
    """Giao tia của từng pixel camera ảo với mặt bát: điểm (H, W, 3) hệ xe và mặt nạ trúng bát.

    Tính ở độ phân giải giảm `subsample` lần rồi nội suy điểm lên (mặt bát trơn nên sai số nhỏ, chỉ ở mép bát)."""
    if subsample <= 1:
        return _ray_hits(view, bowl, view.width, view.height)
    w, h = max(8, view.width // subsample), max(8, view.height // subsample)
    points, hit = _ray_hits(view, bowl, w, h)
    big = cv2.resize(points, (view.width, view.height), interpolation=cv2.INTER_LINEAR)
    big_hit = cv2.resize(hit.astype(np.uint8), (view.width, view.height), interpolation=cv2.INTER_NEAREST) > 0
    return big, big_hit


@dataclass
class _CameraMap:
    map_pixels: np.ndarray
    map_fractions: np.ndarray
    weights: np.ndarray


def _camera_map(camera, points: np.ndarray, usable: np.ndarray, preview: bool) -> _CameraMap:
    calibration = camera.calibration
    h, w = usable.shape
    flat = points.reshape(-1, 3).astype(np.float64)
    u, v, valid = calibration.intrinsics.project(calibration.extrinsics.vehicle_to_camera(flat))
    u, v, valid = (a.reshape(h, w) for a in (u, v, valid))
    mount = np.asarray(calibration.extrinsics.translation)
    dx, dy = points[..., 0] - mount[0], points[..., 1] - mount[1]
    valid &= usable
    axis = calibration.extrinsics.rotation[:, 2]
    rel = points - mount
    valid &= (rel @ axis) > 0 if preview else valid           # gá giả định: không nhìn xuyên thân xe
    map_x = np.where(valid, u, -1).astype(np.float32)
    map_y = np.where(valid, v, -1).astype(np.float32)
    if camera.roi is not None:
        roi = (camera.roi > 0).astype(np.uint8) * 255
        valid &= cv2.remap(roi, map_x, map_y, cv2.INTER_NEAREST) == 255
    width, height = LIVE_SIZE
    edge = np.minimum.reduce((u, v, width - 1 - u, height - 1 - v))
    weights = np.clip(edge / 64, 0.04, 1) ** 2 / (1 + (dx * dx + dy * dy) / 0.16)
    maps = cv2.convertMaps(map_x, map_y, cv2.CV_16SC2)
    return _CameraMap(maps[0], maps[1], np.where(valid, weights, 0).astype(np.float32))


@dataclass(frozen=True)
class Overlays:
    """Những gì vẽ chồng lên cảnh, đều trong hệ xe (gốc tâm trục sau, x trước, y trái)."""

    lidar_xy: np.ndarray | None = None                 # (N, 2) điểm LiDAR
    lidar_z: float = LIDAR_HEIGHT_M
    slots: tuple = ()                                  # mỗi ô: danh sách góc (x, y) trên sàn
    path_xy: np.ndarray | None = None                  # (N, 2) đường đi trên sàn
    walls: object | None = None                        # tấm đứng ước lượng từ LiDAR (bản CPU cảnh bám xe)


class Surround3DRenderer:
    """Dựng cảnh 3D: `set_view` dựng lại bảng tra, `render` ghép một khung hình."""

    def __init__(self, cameras: dict | None = None, *, is_preview: bool | None = None, notice: str | None = None,
                 bowl: Bowl | None = None, body: bev.EgoBox | None = None, view: View | None = None):
        from .surround_view import BODY, display_cameras
        if cameras is None:
            cameras, preview, message = display_cameras()
            is_preview = preview if is_preview is None else is_preview
            notice = message if notice is None else notice
        self.cameras = cameras
        self.is_preview = bool(is_preview)
        self.notice = notice or ""
        self.body = body or BODY
        center = ((self.body.x_min + self.body.x_max) / 2, (self.body.y_min + self.body.y_max) / 2)
        self.bowl = bowl or Bowl(center_xy=center)
        self.view: View | None = None
        self._maps: dict[int, _CameraMap] = {}
        self._background: np.ndarray | None = None
        self.set_view(view or PRESETS["sau_phai"][1])

    # ------------------------------------------------------------------ bảng tra
    def set_view(self, view: View) -> None:
        view = limit_view(view, self.bowl)
        center = (self.bowl.center_xy[0], self.bowl.center_xy[1], view.target[2])
        view = replace(view, target=center)
        points, hit = bowl_points(view, self.bowl)
        margin = 0.01
        under_body = ((points[..., 0] >= self.body.x_min - margin) & (points[..., 0] <= self.body.x_max + margin)
                      & (points[..., 1] >= self.body.y_min - margin) & (points[..., 1] <= self.body.y_max + margin)
                      & (points[..., 2] < 0.02))
        usable = hit & ~under_body
        self._maps = {port: _camera_map(cam, points, usable, self.is_preview) for port, cam in self.cameras.items()}
        rows = np.linspace(0.0, 1.0, view.height, dtype=np.float32)[:, None, None]
        sky = SKY_TOP * (1 - rows) + SKY_BOTTOM * rows
        background = np.broadcast_to(sky, (view.height, view.width, 3)).copy()
        floor = hit & (points[..., 2] < 1e-3)
        background[hit & ~floor] = (36, 30, 26)                          # thành bát chưa có ảnh
        background[floor] = (30, 26, 22)                                 # sàn chưa có ảnh
        self._background = background.astype(np.uint8)
        self._floor_grid = self._grid_lines(view)
        low = hit & (points[..., 2] < 0.012)            # sàn và chân thành bát (thấp, gần như sàn)
        self._floor_points = np.where(low[..., None], points[..., :2], np.nan).astype(np.float32)
        self._hit = hit
        radius = np.hypot(points[..., 0] - self.bowl.center_xy[0], points[..., 1] - self.bowl.center_xy[1])
        r0, r1 = fog_range(self.bowl)                 # như bản GPU: xa thì chìm vào nền
        t = np.clip((radius - r0) / (r1 - r0), 0.0, 1.0)
        self._fog = np.where(hit, t * t * (3 - 2 * t), 0.0).astype(np.float32)
        self._floor_cache = None
        self.view = view

    def _grid_lines(self, view: View) -> list:
        """Lưới 10 cm trên sàn (đường mờ) để thấy tỷ lệ khi chưa có ảnh."""
        lines = []
        cx, cy = self.bowl.center_xy
        r = self.bowl.floor_radius_m
        for k in np.arange(-r, r + 1e-9, 0.1):
            half = math.sqrt(max(r * r - k * k, 0.0))
            for a, b in (((cx + k, cy - half, 0.0), (cx + k, cy + half, 0.0)),
                         ((cx - half, cy + k, 0.0), (cx + half, cy + k, 0.0))):
                seg = np.linspace(a, b, 24)
                u, v, ok = view.project(seg)
                if ok.all():
                    lines.append(np.column_stack([u, v]).astype(np.int32))
        return lines

    # ------------------------------------------------------------------ khung hình
    def _floor_map(self, size: int, width_m: float, center_x: float):
        """Bảng tra điểm sàn của khung hình → điểm ảnh của ảnh nhìn từ trên (cỡ `size`, phủ `width_m`), kèm trọng số
        giảm dần ở mép ảnh đó (ra ngoài thì lấy ảnh camera)."""
        key = (size, width_m, center_x)
        if self._floor_cache is None or self._floor_cache[0] != key:
            x, y = self._floor_points[..., 0], self._floor_points[..., 1]
            u = 0.5 - y / width_m
            v = 0.5 + (center_x - x) / width_m
            edge = np.minimum(np.minimum(u, 1.0 - u), np.minimum(v, 1.0 - v))
            w = np.clip(edge / FLOOR_FEATHER, 0.0, 1.0)
            w = np.where(np.isfinite(w), w * w * (3 - 2 * w), 0.0).astype(np.float32)
            map_x = np.where(w > 0, u * size - 0.5, -1).astype(np.float32)
            map_y = np.where(w > 0, v * size - 0.5, -1).astype(np.float32)
            self._floor_cache = (key, map_x, map_y, w)
        return self._floor_cache[1:]

    def render(self, frames: dict[int, np.ndarray], overlays: Overlays | None = None, floor=None) -> np.ndarray:
        """`floor`: (ảnh nhìn từ trên BGR vuông, bề rộng phủ (m), x tâm (m)) của `surround_view` với draw_car=False.
        Có thì mặt sàn trong vùng đó lấy ảnh này (đã lấp vùng mù, cân màu, LiDAR canh) thay cho ảnh camera."""
        canvas = self._background.copy()
        color = np.zeros(canvas.shape, np.float32)
        total = np.zeros(canvas.shape[:2], np.float32)
        width, height = LIVE_SIZE
        for port, cmap in self._maps.items():
            frame = frames.get(port)
            if frame is None or frame.shape != (height, width, 3) or frame.dtype != np.uint8:
                continue
            image = cv2.remap(frame, cmap.map_pixels, cmap.map_fractions, cv2.INTER_LINEAR)
            color += image * cmap.weights[..., None]
            total += cmap.weights
        visible = total > 0
        if not visible.any():
            cv2.polylines(canvas, self._floor_grid, False, (58, 50, 44), 1, cv2.LINE_AA)
        else:                                       # điểm mù trên bát: màu sàn trung bình thay vì mảng tối (như GPU)
            live = [f for f in frames.values() if f is not None and f.ndim == 3]
            fill = np.median(np.vstack([f[f.shape[0] // 2::8, ::8].reshape(-1, 3) for f in live]), axis=0)
            fog_bgr = (SKY_TOP + SKY_BOTTOM) / 2
            canvas[self._hit & ~visible] = (0.15 * fill + 0.85 * fog_bgr).astype(np.uint8)
        canvas[visible] = np.rint(color[visible] / total[visible, None]).astype(np.uint8)
        if floor is not None:
            image, width_m, center_x = floor
            map_x, map_y, w = self._floor_map(image.shape[0], width_m, center_x)
            sampled = cv2.remap(image, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            w3 = w[..., None]
            canvas = (canvas * (1.0 - w3) + sampled * w3 + 0.5).astype(np.uint8)
        if visible.any():
            fog = self._fog[..., None]
            canvas = (canvas * (1.0 - fog) + self._background * fog + 0.5).astype(np.uint8)
        self._draw_overlays(canvas, overlays or Overlays())
        self._draw_body(canvas)
        return canvas

    # ------------------------------------------------------------------ vẽ chồng
    def _floor_polyline(self, canvas, xy, color, thickness, closed):
        xy = np.asarray(xy, np.float64).reshape(-1, 2)
        if len(xy) < 2:
            return
        dense = []
        loop = np.vstack([xy, xy[:1]]) if closed else xy
        for a, b in zip(loop, loop[1:]):
            dense.append(np.linspace(a, b, 12, endpoint=False))
        dense.append(loop[-1:])
        pts = np.vstack(dense)
        u, v, ok = self.view.project(np.column_stack([pts, np.full(len(pts), 0.002)]))
        if ok.all():
            cv2.polylines(canvas, [np.column_stack([u, v]).astype(np.int32)], False, color, thickness, cv2.LINE_AA)

    def _draw_overlays(self, canvas, overlays: Overlays) -> None:
        for corners in overlays.slots:
            self._floor_polyline(canvas, corners, (214, 240, 140), 2, True)
        if overlays.path_xy is not None:
            self._floor_polyline(canvas, overlays.path_xy, (107, 183, 239), 2, False)
        if overlays.walls is not None and not overlays.walls.empty:
            # Vẽ khung tấm đứng cam (cao giả định) khác với điểm đo vàng ở mặt quét.
            for edge in overlays.walls.top_edges:
                a, b = edge
                low_a, low_b = a.copy(), b.copy()
                low_a[2] = low_b[2] = 0.0
                xyz = np.array([a, b, low_b, low_a])
                u, v, ok = self.view.project(xyz)
                if ok.all() and np.isfinite(u).all() and np.isfinite(v).all():
                    uv = np.column_stack((u, v)).clip(-100000, 100000).astype(np.int32)
                    cv2.polylines(canvas, [uv], True, (67, 138, 255), 1, cv2.LINE_AA)
        if overlays.lidar_xy is not None and len(overlays.lidar_xy):
            xy = np.asarray(overlays.lidar_xy, np.float64).reshape(-1, 2)
            pts = np.column_stack([xy, np.full(len(xy), overlays.lidar_z)])
            u, v, ok = self.view.project(pts)
            inside = ok & (u >= 0) & (u < canvas.shape[1]) & (v >= 0) & (v < canvas.shape[0])
            for x, y in zip(u[inside].astype(int), v[inside].astype(int)):
                cv2.circle(canvas, (x, y), 2, (102, 209, 255), -1, cv2.LINE_AA)

    def _draw_body(self, canvas) -> None:
        b, h = self.body, BODY_HEIGHT_M
        corners = np.array([[x, y, z] for z in (0.0, h) for x, y in
                            ((b.x_min, b.y_min), (b.x_max, b.y_min), (b.x_max, b.y_max), (b.x_min, b.y_max))])
        u, v, ok = self.view.project(corners)
        if not ok.all():
            return
        pix = np.column_stack([u, v]).astype(np.int32)
        position = self.view.basis()[0]
        faces = [((0, 1, 2, 3), (40, 34, 30)), ((4, 5, 6, 7), (212, 196, 176)),
                 ((0, 1, 5, 4), (150, 132, 112)), ((1, 2, 6, 5), (176, 158, 136)),
                 ((2, 3, 7, 6), (150, 132, 112)), ((3, 0, 4, 7), (120, 104, 88))]
        depth = [np.linalg.norm(corners[list(f)].mean(axis=0) - position) for f, _ in faces]
        for i in np.argsort(depth)[::-1]:
            idx, color = faces[i]
            cv2.fillConvexPoly(canvas, pix[list(idx)], color, cv2.LINE_AA)
            cv2.polylines(canvas, [pix[list(idx)]], True, (235, 228, 214), 1, cv2.LINE_AA)
        # mũi tên chỉ đầu xe trên nóc
        tail = np.array([[b.x_min + 0.06, 0.0, h + 0.001], [b.x_max - 0.03, 0.0, h + 0.001]])
        tu, tv, tok = self.view.project(tail)
        if tok.all():
            cv2.arrowedLine(canvas, (int(tu[0]), int(tv[0])), (int(tu[1]), int(tv[1])), (36, 30, 26), 2,
                            cv2.LINE_AA, tipLength=0.3)


# ---------------------------------------------------------------------------------------------- cảnh mẫu tổng hợp
@dataclass(frozen=True)
class DemoScene:
    """Sa bàn mẫu: sàn xi măng có vân và ron, vạch sơn trắng, ba xe đang đỗ màu trung tính, một bức tường phía sau.

    Mỗi xe đỗ: (hộp, màu thân BGR). Thân có dải kính tối ở phần trên như xe thật."""

    boxes: tuple = (
        (bev.SyntheticBox(-0.25, 0.05, 0.42, 0.56, 0.11), (70, 66, 62)),      # xám than
        (bev.SyntheticBox(0.25, 0.55, 0.42, 0.56, 0.11), (196, 190, 184)),    # bạc
        (bev.SyntheticBox(0.55, 0.85, -0.62, -0.48, 0.11), (92, 64, 44)),     # xanh than
    )
    walls: tuple = ((bev.SyntheticBox(-0.95, -0.85, -1.2, 1.2, 0.32), (150, 156, 160)),)
    lines: tuple = ((0.075, 0.30, 0.175, 0.80), (0.075, 0.30, 0.225, 0.80))    # (x0, y0, x1, y1) mép ô đỗ trống
    marker: tuple = (0.55, -0.05, 0.65, 0.05)                                   # ô sơn đỏ trên sàn (kiểm vị trí)


def _hash(x, y, cell):
    """Nhiễu hạt cố định theo vị trí (0..1), ô cỡ `cell` mét."""
    ix, iy = np.floor(x / cell), np.floor(y / cell)
    return np.modf(np.abs(np.sin(ix * 12.9898 + iy * 78.233) * 43758.5453))[0]


def _floor_color(x, y, scene: DemoScene) -> np.ndarray:
    """Sàn xi măng: nền xám ấm, loang nhẹ, hạt mịn, ron 0,5 m; vạch sơn trắng và ô đỏ đánh dấu."""
    stain = 0.5 + 0.25 * np.sin(x * 3.1 + 1.3) * np.sin(y * 2.7 - 0.4) + 0.15 * np.sin(x * 7.3 + y * 5.1)
    grain = _hash(x, y, 0.004) - 0.5
    value = 112 + 18 * stain + 10 * grain
    color = np.stack([value - 4, value, value + 3], axis=-1).astype(np.float32)          # BGR, hơi ấm
    joint = (np.abs(((x + 0.25) % 0.5) - 0.25) > 0.247) | (np.abs(((y + 0.25) % 0.5) - 0.25) > 0.247)
    color[joint] *= 0.82
    paint = np.array((226, 228, 230), np.float32)
    for x0, y0, x1, y1 in scene.lines:                                          # vạch trắng dày 1,2 cm
        for xl in (x0, x1):
            color[(np.abs(x - xl) < 0.006) & (y >= y0) & (y <= y1)] = paint
        color[(np.abs(y - y0) < 0.006) & (x >= x0) & (x <= x1)] = paint
    x0, y0, x1, y1 = scene.marker
    color[(x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)] = (40, 40, 230)
    return color


def demo_frames(cameras: dict, scene: DemoScene | None = None, far_m: float = 6.0) -> dict[int, np.ndarray]:
    """Ảnh giả của bốn camera nhìn sa bàn mẫu (tia qua từng pixel → hộp hay sàn), để xem thử khi chưa có Pi."""
    scene = scene or DemoScene()
    out = {}
    for port, camera in cameras.items():
        calib = camera.calibration
        intr = calib.intrinsics
        u, v = np.meshgrid(np.arange(intr.width, dtype=np.float64), np.arange(intr.height, dtype=np.float64))
        rays = intr.unproject(u.ravel(), v.ravel()) @ calib.extrinsics.rotation.T
        o = np.asarray(calib.extrinsics.translation, np.float64)
        ok = np.all(np.isfinite(rays), axis=1)
        d = np.where(ok[:, None], rays, np.array([0.0, 0.0, 1.0]))
        with np.errstate(divide="ignore", invalid="ignore"):
            t_floor = np.where(d[:, 2] < -1e-9, -o[2] / d[:, 2], np.inf)
        t_floor = np.where(t_floor <= far_m, t_floor, np.inf)
        img = np.empty((len(d), 3), np.float32)
        img[:] = (58, 46, 38)                                                  # xa / trời
        floor = np.isfinite(t_floor)
        p = o + t_floor[floor, None] * d[floor]
        img[floor] = _floor_color(p[:, 0], p[:, 1], scene)
        t_best = np.where(floor, t_floor, np.inf)
        for kind, items in (("car", scene.boxes), ("wall", scene.walls)):
            for box, color in items:
                t_box = bev._box_hit(o, d, box)
                nearer = t_box < t_best
                if not nearer.any():
                    continue
                q = o + t_box[nearer, None] * d[nearer]
                top = np.abs(q[:, 2] - box.height) < 1e-3
                side_x = (np.abs(q[:, 0] - box.x_min) < 1e-3) | (np.abs(q[:, 0] - box.x_max) < 1e-3)
                shade = np.where(top, 1.08, np.where(side_x, 0.78, 0.92))
                c = np.array(color, np.float32)[None, :] * shade[:, None]
                if kind == "car":                                    # dải kính tối ở phần trên thân
                    rel = q[:, 2] / box.height
                    glass = (rel > 0.62) & (rel < 0.93) & ~top
                    c[glass] = (44, 38, 34)
                    c[top] = np.array(color, np.float32) * 1.05
                img[nearer] = np.clip(c, 0, 255)
                t_best = np.where(nearer, t_box, t_best)
        img[~ok] = (0, 0, 0)
        out[port] = img.reshape(intr.height, intr.width, 3).astype(np.uint8)
    return out


def scan_to_vehicle(scan, mount) -> np.ndarray:
    """Bản quét LiDAR (góc theo quy ước dự án) → điểm (N, 2) hệ xe theo gá `mount` (x_m, y_m, yaw_deg)."""
    angles = np.asarray(scan.angles_rad, np.float64)
    ranges = np.asarray(scan.ranges_m, np.float64)
    good = np.isfinite(ranges) & (ranges > 0.02)
    a = angles[good] + math.radians(mount.yaw_deg)
    r = ranges[good]
    return np.column_stack([mount.x_m + r * np.cos(a), mount.y_m + r * np.sin(a)])
