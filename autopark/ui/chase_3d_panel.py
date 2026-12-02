"""Thẻ "3D bám xe" (thêm 30/11/2026): cảnh 3D dựng trực tiếp, camera ảo bám sau xe như màn hình ô tô.

```
ảnh 4 camera ─┐
              ├── mặt bát (như thẻ 3D quanh xe)
điểm LiDAR ───┼── tấm đứng cao 20 cm ở chỗ có vật, ảnh camera dán lên (live_obstacles.obstacle_walls)
              └── bảng che: sàn nằm sau vật không lấy ảnh của camera bị che (hết vệt vật đổ xuống sàn)
tư thế odometry ── xe đang lùi thì camera ảo tự quay ra trước nhìn về phía đuôi xe
```

Dùng được ở mọi nơi, không cần quét trước. Giới hạn: mặt trên và mặt sau vật không camera nào thấy (để màu trơn), mọi vật
cao như nhau, vật thấp hơn mặt quét C1 (16 cm) không có tấm đứng. Chỉ để xem, không dùng để lái. Không có OpenGL 3.3 thì
dùng bản CPU với khung tấm đứng và điểm đo nhưng không chiếu texture lên tấm.
"""
from __future__ import annotations

from dataclasses import replace
import math
import time

import numpy as np
from PySide6.QtCore import QTimer

from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.ui.surround_3d_panel import Surround3DPanel

CHASE_TARGET = (0.42, 0.0, 0.03)
CHASE_PRESETS: dict[str, tuple[str, s3.View]] = {
    "bam_sau": ("Bám sau", s3.View(azimuth_deg=180.0, elevation_deg=20.0, distance_m=0.95, fov_deg=64.0,
                                   target=CHASE_TARGET)),
    "bam_cao": ("Bám cao", s3.View(azimuth_deg=180.0, elevation_deg=40.0, distance_m=1.45, fov_deg=60.0,
                                   target=(0.50, 0.0, 0.03))),
    "nhin_lui": ("Nhìn lùi", s3.View(azimuth_deg=0.0, elevation_deg=22.0, distance_m=0.95, fov_deg=64.0,
                                     target=(-0.25, 0.0, 0.03))),
    "tren": ("Từ trên", s3.View(azimuth_deg=180.0, elevation_deg=89.5, distance_m=1.6, target=(0.1, 0.0, 0.03))),
}
ANIM_INTERVAL_MS = 30
ANIM_RATE = 0.18              # mỗi nhịp đi 18 % quãng còn lại tới góc nhìn đích


def blend_view(a: s3.View, b: s3.View, t: float) -> s3.View:
    """Góc nhìn giữa a và b (t = 0..1); phương vị đi theo cung ngắn."""
    daz = (b.azimuth_deg - a.azimuth_deg + 180.0) % 360.0 - 180.0
    target = tuple(x + (y - x) * t for x, y in zip(a.target, b.target))
    return replace(a, azimuth_deg=a.azimuth_deg + daz * t,
                   elevation_deg=a.elevation_deg + (b.elevation_deg - a.elevation_deg) * t,
                   distance_m=a.distance_m + (b.distance_m - a.distance_m) * t,
                   fov_deg=a.fov_deg + (b.fov_deg - a.fov_deg) * t, target=target)


def view_close(a: s3.View, b: s3.View) -> bool:
    daz = abs((b.azimuth_deg - a.azimuth_deg + 180.0) % 360.0 - 180.0)
    return (daz < 0.3 and abs(a.elevation_deg - b.elevation_deg) < 0.3 and abs(a.distance_m - b.distance_m) < 0.005
            and max(abs(x - y) for x, y in zip(a.target, b.target)) < 0.003)


class ChaseLivePanel(Surround3DPanel):
    """Cảnh 3D dựng trực tiếp với camera ảo bám xe. Nhận dữ liệu như `Surround3DPanel.submit`."""

    def __init__(self, parent=None, *, clock=time.monotonic, use_gl: bool | None = None,
                 floor_from_bev: bool | None = None, auto_reverse: bool = True, wall_height_m: float = lo.WALL_HEIGHT_M):
        super().__init__(parent, clock=clock, use_gl=use_gl, floor_from_bev=floor_from_bev,
                         presets=CHASE_PRESETS, default_preset="bam_sau")
        from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY
        self.body, self.lidar_xy = BODY, LIDAR_MOUNT_XY
        self.wall_height_m = wall_height_m
        self.auto_reverse = auto_reverse
        self.motion = lo.MotionDirection()
        self.manual = False                      # người dùng đã kéo tay: không tự đổi góc khi lùi
        self.current_preset = "bam_sau"
        self.walls: lo.Walls | None = None
        self.occlusion: np.ndarray | None = None
        self._anim_target: s3.View | None = None
        self._anim = QTimer(self)
        self._anim.setInterval(ANIM_INTERVAL_MS)
        self._anim.timeout.connect(self._step_animation)
        self.hint.setText("Vàng: điểm đo · cam: khung/tấm cao giả định · kéo/xoay, lăn/zoom · vùng mù chưa biết")
        self.hint.setWordWrap(True)
        self.hint.setMaximumWidth(460)
        if self.gl:
            self.canvas.wall_color = (0.34, 0.38, 0.43)

    # ------------------------------------------------------------------ góc nhìn
    def camera_xy(self) -> np.ndarray:
        """Vị trí (x, y) 4 camera theo đúng thứ tự widget GPU dùng (cổng tăng dần)."""
        cameras = self._gl_cameras if self.gl else {}
        if not cameras:
            from autopark.perception.surround_view import display_cameras
            cameras = display_cameras()[0]
        ordered = [cam for _, cam in sorted(cameras.items())[:4]]
        return np.array([np.asarray(c.calibration.extrinsics.translation, np.float64)[:2] for c in ordered])

    def use_preset(self, key: str) -> None:
        self.manual = False
        self.current_preset = key
        self.preset_buttons[key].setChecked(True)
        self.animate_to(self._presets[key][1])

    def animate_to(self, view: s3.View) -> None:
        if not self.gl:                          # bản CPU dựng lại cả bảng tra mỗi lần đổi: đổi một lần
            self.set_view(view)
            return
        self._anim_target = s3.limit_view(view, self.canvas.bowl)   # đích đã giới hạn, để hoạt ảnh luôn tới nơi
        if not self._anim.isActive():
            self._anim.start()

    def _step_animation(self) -> None:
        target = self._anim_target
        if target is None or self._closed.is_set():
            self._anim.stop()
            return
        if view_close(self.view, target):
            self.set_view(target)
            self._anim_target = None
            self._anim.stop()
            return
        self.set_view(blend_view(self.view, target, ANIM_RATE))

    def _clear_preset(self):
        self.manual = True
        self._anim_target = None
        super()._clear_preset()

    def _drag_start(self):
        self.manual = True
        self._anim_target = None
        super()._drag_start()

    # ------------------------------------------------------------------ đầu vào
    def submit(self, frames, overlays=None, *, lidar_pose=None, pose_epoch=None) -> None:
        lidar = getattr(overlays, "lidar_xy", None) if overlays is not None else None
        self.update_obstacles(lidar)
        if overlays is not None:
            overlays = replace(overlays, walls=self.walls)
        # Cả chấm đo thật lẫn hình học ngoại suy cùng hiển thị, không thay điểm đo bằng tấm.
        super().submit(frames, overlays, lidar_pose=lidar_pose, pose_epoch=pose_epoch)
        if lidar_pose is not None:
            self._update_motion(lidar_pose, pose_epoch)

    def update_obstacles(self, lidar_xy) -> None:
        if lidar_xy is None or len(lidar_xy) == 0:
            self.walls, self.occlusion = None, None
        else:
            self.walls = lo.obstacle_walls(lidar_xy, self.lidar_xy, height=self.wall_height_m, body=self.body)
            self.occlusion = lo.occlusion_ranges(self.camera_xy(), lidar_xy, body=self.body)
        if self.gl:
            self.canvas.set_obstacles(self.walls, self.occlusion)

    def _update_motion(self, lidar_pose, pose_epoch) -> None:
        from autopark.perception.ground_memory import vehicle_pose_from_sensor
        from autopark.perception.surround_view import LIDAR_MOUNT_XY, LIDAR_YAW_DEG
        pose = vehicle_pose_from_sensor(lidar_pose, LIDAR_MOUNT_XY, math.radians(LIDAR_YAW_DEG))
        was = self.motion.reversing
        now = self.motion.update(self.clock(), pose, pose_epoch)
        if now == was or not self.auto_reverse or self.manual:
            return
        if now and self.current_preset in ("bam_sau", "bam_cao"):
            self._auto_preset("nhin_lui")
        elif not now and self.current_preset == "nhin_lui":
            self._auto_preset("bam_sau")

    def _auto_preset(self, key: str) -> None:
        self.current_preset = key
        self.preset_buttons[key].setChecked(True)
        self.animate_to(self._presets[key][1])

    def shutdown(self) -> None:
        self._anim.stop()
        super().shutdown()

    def clear_live(self) -> None:
        self.walls = self.occlusion = None
        self.motion = lo.MotionDirection()
        self._anim_target = None
        super().clear_live()
