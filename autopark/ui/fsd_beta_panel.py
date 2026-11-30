"""Tab "FSD beta" (thêm 30/11/2026): cảnh 3D dựng sẵn của địa điểm đã quét, xe đặt đúng chỗ nhờ định vị LiDAR.

```
vòng quét C1 ──► PlaceTracker (luồng nền): tìm địa điểm khớp → bám tư thế trên bản đồ
                 └── odometry LiDAR đoán tiếp tư thế giữa các lần khớp
khớp được ─────► nạp scene.ply (luồng nền, một lần mỗi địa điểm) → SplatGLWidget
mỗi khung ─────► xe ở tư thế trên bản đồ, camera ảo bám sau; điểm LiDAR, vật mới (bản đồ không có) tô cam
```

Chỉ hoạt động khi đã có địa điểm trong `runs/dia_diem/` (perception/places.py, docs/FSD_BETA.md). Chỉ để xem: lập
đường và dừng xe không dùng cảnh này.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import math
import threading
import time

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from autopark.perception import live_obstacles as lo
from autopark.perception import places as pl
from autopark.ui import theme
from autopark.ui.surround_3d_panel import OVERLAY_STYLE

NEW_OBJECT_M = 0.10           # điểm LiDAR cách vật trên bản đồ hơn chừng này là vật mới
PRESET_LABELS = {"bam_sau": "Bám sau", "bam_cao": "Bám cao", "nhin_lui": "Nhìn lùi", "tren": "Từ trên"}

EMPTY_STYLE = f"""
QLabel#fsdEmptyTitle {{ color: {theme.TEXT}; font-size: 20px; font-weight: 500; }}
QLabel#fsdEmptyText {{ color: {theme.TEXT_DIM}; font-size: 13px; }}
"""


def empty_library_text(problems: list[str], root=pl.PLACES_DIR) -> str:
    lines = [f"Chưa có địa điểm nào đã quét trong {root}.",
             "",
             "Cách thêm một địa điểm (chi tiết ở docs/FSD_BETA.md):",
             "1. Ghi LiDAR ở sa bàn rồi dựng bản đồ bằng lidar.map_builder.",
             "2. Quay sa bàn bằng điện thoại, huấn luyện 3D Gaussian Splatting trên server, xuất scene.ply.",
             "3. python -m autopark.perception.places them --ten <tên> --ban-do <thư mục bản đồ> --canh scene.ply "
             "--cap-diem cap_diem.csv",
             "",
             "Trong lúc chờ, dùng tab “3D bám xe”: dựng trực tiếp, không cần quét trước."]
    if problems:
        lines += ["", "Địa điểm đọc lỗi:"] + [f"• {p}" for p in problems]
    return "\n".join(lines)


class FsdBetaPanel(QWidget):
    """Nhận `submit(scan, lidar_pose, pose_epoch)` từ trang Quan sát Pi khi tab đang mở."""

    _tracked = Signal(object)
    _cloud_loaded = Signal(object)

    def __init__(self, parent=None, *, library=None, use_gl: bool | None = None, clock=time.monotonic,
                 tracker_factory=None):
        super().__init__(parent)
        from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY, LIDAR_YAW_DEG
        from autopark.ui.surround_3d_gl import gl_available
        self.setStyleSheet(OVERLAY_STYLE + EMPTY_STYLE)
        self.body, self.mount_xy, self.mount_yaw = BODY, LIDAR_MOUNT_XY, math.radians(LIDAR_YAW_DEG)
        self.clock = clock
        self.places, self.problems = library if library is not None else pl.load_library()
        self.gl = gl_available() if use_gl is None else use_gl
        self.tracker = (tracker_factory or pl.PlaceTracker)(self.places)
        self.state = self.tracker.state
        self.motion = lo.MotionDirection()
        self.manual = False
        self.current_preset = "bam_sau"
        self._closed = threading.Event()
        self._track_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autopark-fsd-track")
        self._load_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autopark-fsd-load")
        self._track_job: Future | None = None
        self._load_job: Future | None = None
        self._clouds: dict[str, object] = {}
        self._shown_place: str | None = None
        self._last_odom = None                 # (tư thế odometry C1, epoch) của vòng mới nhất
        self._tracked.connect(self._apply_track, Qt.ConnectionType.QueuedConnection)
        self._cloud_loaded.connect(self._apply_cloud, Qt.ConnectionType.QueuedConnection)

        stage = QGridLayout(self)
        stage.setContentsMargins(0, 0, 0, 0)
        self.notice = QLabel()
        self.notice.setObjectName("badge")
        self.notice.setProperty("tone", "warn")
        self.canvas = None
        self.preset_buttons: dict[str, QPushButton] = {}
        if not self.places or not self.gl:
            text = (empty_library_text(self.problems) if not self.places else
                    "Tab FSD beta cần OpenGL 3.3 để vẽ cảnh 3D Gaussian Splatting. Máy này không tạo được context "
                    "OpenGL 3.3 (hoặc đang chạy không màn hình).")
            box = QWidget()
            inner = QGridLayout(box)
            inner.setContentsMargins(60, 60, 60, 60)
            title = QLabel("FSD beta: cần địa điểm đã quét" if not self.places else "FSD beta: cần OpenGL 3.3")
            title.setObjectName("fsdEmptyTitle")
            body = QLabel(text)
            body.setObjectName("fsdEmptyText")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            inner.addWidget(title, 0, 0)
            inner.addWidget(body, 1, 0)
            inner.setRowStretch(2, 1)
            stage.addWidget(box, 0, 0)
            self.notice.hide()
            return
        from autopark.ui.splat_gl import SplatGLWidget
        self.canvas = SplatGLWidget(self, body=self.body)
        self.canvas.on_manual_view = self._manual_view
        bar_frame = QFrame()
        bar_frame.setObjectName("presetBar")
        bar = QHBoxLayout(bar_frame)
        bar.setContentsMargins(6, 6, 6, 6)
        bar.setSpacing(2)
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._preset_group = group
        for key, label in PRESET_LABELS.items():
            button = QPushButton(label)
            button.setObjectName("preset")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self.use_preset(k))
            group.addButton(button)
            bar.addWidget(button)
            self.preset_buttons[key] = button
        self.preset_buttons["bam_sau"].setChecked(True)
        hint = QLabel("Beta · kéo để xoay · lăn để phóng to")
        hint.setObjectName("hint3d")
        stage.addWidget(self.canvas, 0, 0)
        stage.addWidget(self.notice, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        stage.addWidget(bar_frame, 0, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter)
        stage.addWidget(hint, 0, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        for overlay in (self.notice, bar_frame, hint):
            overlay.raise_()
        self._set_badge(f"Đang chờ LiDAR · {len(self.places)} địa điểm trong thư viện", ok=False)

    # ------------------------------------------------------------------ góc nhìn
    def use_preset(self, key: str) -> None:
        self.manual = False
        self.current_preset = key
        if key in self.preset_buttons:
            self.preset_buttons[key].setChecked(True)
        if self.canvas is not None:
            self.canvas.use_preset(key)

    def _manual_view(self) -> None:
        self.manual = True
        group = self._preset_group
        group.setExclusive(False)
        for button in self.preset_buttons.values():
            button.setChecked(False)
        group.setExclusive(True)

    def _set_badge(self, text: str, *, ok: bool) -> None:
        self.notice.setText(f"●  {text}")
        tone = "ok" if ok else "warn"
        if self.notice.property("tone") != tone:
            self.notice.setProperty("tone", tone)
            self.notice.style().unpolish(self.notice)
            self.notice.style().polish(self.notice)

    # ------------------------------------------------------------------ đầu vào
    def submit(self, scan, lidar_pose=None, pose_epoch=None) -> None:
        if self.canvas is None or self._closed.is_set() or scan is None:
            return
        odom = None if lidar_pose is None else np.asarray(lidar_pose, np.float64)
        self._last_odom = (odom, pose_epoch)
        self._show_scan(scan)
        if self._track_job is not None and not self._track_job.done():
            return                                   # đang khớp vòng trước: vòng này chỉ để vẽ
        angles = np.asarray(scan.angles_rad, np.float64)
        ranges = np.asarray(scan.ranges_m, np.float64)
        self._track_job = self._track_pool.submit(self.tracker.step, angles, ranges, odom, pose_epoch)
        self._track_job.add_done_callback(lambda f: self._emit(self._tracked, f))

    def _emit(self, signal, future) -> None:
        if not self._closed.is_set():
            try:
                signal.emit(future)
            except RuntimeError:
                pass

    def sensor_pose_now(self) -> np.ndarray | None:
        odom, epoch = self._last_odom if self._last_odom is not None else (None, None)
        return self.tracker.predicted_pose(odom, epoch) if self.state.status == pl.TRACKING else None

    def vehicle_pose_now(self) -> np.ndarray | None:
        from autopark.perception.ground_memory import vehicle_pose_from_sensor
        sensor = self.sensor_pose_now()
        return None if sensor is None else vehicle_pose_from_sensor(sensor, self.mount_xy, self.mount_yaw)

    def _show_scan(self, scan) -> None:
        """Vẽ vòng quét mới theo tư thế đoán hiện tại; điểm xa vật trên bản đồ là vật mới (tô cam, dựng khối)."""
        from autopark.perception.surround_view import lidar_points
        pose = self.vehicle_pose_now()
        if pose is None:
            self.canvas.set_lidar(None)
            self.canvas.set_new_objects(None)
            return
        self.canvas.set_vehicle_pose(pose)
        self._update_motion(pose)
        local = lidar_points(scan)
        c, s = math.cos(pose[2]), math.sin(pose[2])
        world = np.column_stack([pose[0] + c * local[:, 0] - s * local[:, 1], pose[1] + s * local[:, 0] + c * local[:, 1]])
        new = np.zeros(len(world), bool)
        try:
            lmap = self.tracker.map_for(self.state.place)
            new = lmap.distance_at(world[:, 0], world[:, 1])[0] > NEW_OBJECT_M
        except Exception:  # noqa: BLE001 - không phân loại được: coi như không có vật mới
            pass
        self.canvas.set_lidar(world, new)
        sensor_xy = (pose[0] + c * self.mount_xy[0] - s * self.mount_xy[1],
                     pose[1] + s * self.mount_xy[0] + c * self.mount_xy[1])
        self.canvas.set_new_objects(lo.obstacle_walls(world[new], sensor_xy) if new.any() else None)

    def _update_motion(self, pose) -> None:
        was = self.motion.reversing
        now =self.motion.update(self.clock(), pose, self.state.place.name if self.state.place else None)
        if now == was or self.manual:
            return
        if now and self.current_preset in ("bam_sau", "bam_cao"):
            self.use_preset("nhin_lui")
        elif not now and self.current_preset == "nhin_lui":
            self.use_preset("bam_sau")

    # ------------------------------------------------------------------ kết quả nền
    def _apply_track(self, future) -> None:
        if self._closed.is_set():
            return
        try:
            state = future.result()
        except Exception as exc:  # noqa: BLE001 - báo lỗi định vị trong giao diện
            self._set_badge(f"Lỗi định vị: {' '.join(str(exc).split())[:160]}", ok=False)
            return
        self.state = state
        if state.status != pl.TRACKING:
            self._set_badge(state.message, ok=False)
            return
        name = state.place.name
        if name in self._clouds:
            if self._shown_place != name:
                self.canvas.set_cloud(self._clouds[name])
                self._shown_place = name
            ok = state.misses == 0
            self._set_badge(f"{name} · khớp {state.fit:.2f}" if ok else state.message, ok=ok)
        elif self._load_job is None:
            self._set_badge(f"Đã khớp {name} · đang nạp cảnh 3D…", ok=False)
            place = state.place
            self._load_job = self._load_pool.submit(lambda: (place.name, place.load_cloud()))
            self._load_job.add_done_callback(lambda f: self._emit(self._cloud_loaded, f))

    def _apply_cloud(self, future) -> None:
        self._load_job = None
        if self._closed.is_set():
            return
        try:
            name, cloud = future.result()
        except Exception as exc:  # noqa: BLE001 - tệp cảnh hỏng: báo, vẫn hiện xe và LiDAR
            self._set_badge(f"Không nạp được cảnh 3D: {' '.join(str(exc).split())[:160]}", ok=False)
            return
        self._clouds[name] = cloud
        if self.state.place is not None and self.state.place.name == name:
            self.canvas.set_cloud(cloud)
            self._shown_place = name
            self._set_badge(f"{name} · {len(cloud):,} Gaussian".replace(",", "."), ok=True)

    def wait_idle(self, timeout: float = 30.0) -> None:
        """Chờ việc nền xong (cho test)."""
        for job in (self._track_job, self._load_job):
            if job is not None:
                job.result(timeout)

    def shutdown(self) -> None:
        if not self._closed.is_set():
            self._closed.set()
            self._track_pool.shutdown(wait=False, cancel_futures=True)
            self._load_pool.shutdown(wait=False, cancel_futures=True)
            if self.canvas is not None:
                self.canvas.shutdown()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
