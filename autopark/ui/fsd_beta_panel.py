"""Tab "FSD 3D" (thêm 30/11/2026): cảnh 3D dựng sẵn của địa điểm đã quét, xe đặt đúng chỗ nhờ định vị LiDAR.

```
vòng quét C1 ──► PlaceTracker (luồng nền): tìm địa điểm khớp → bám tư thế trên bản đồ
                 └── odometry LiDAR đoán tiếp tư thế giữa các lần khớp
khớp được ─────► nạp scene.ply (luồng nền, một lần mỗi địa điểm) → SplatGLWidget
mỗi khung ─────► xe ở tư thế trên bản đồ, camera ảo bám sau; điểm LiDAR, vật mới (bản đồ không có) tô cam
```

Khi chưa có địa điểm, OpenGL không sẵn sàng, hay mất khớp: chuyển sang sơ đồ
3D từ C1 hiện tại. Không lấy cảnh mẫu bù dữ liệu thiếu. Chỉ để xem.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
import math
import threading
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from autopark.perception import live_obstacles as lo
from autopark.perception import places as pl
from autopark.perception.tof_overlay import TOF_MAX_AGE_S, TofOverlayFrame, empty_tof_overlay
from autopark.ui import theme
from autopark.ui.fsd_widgets import FSD_STYLE, TofTile

NEW_OBJECT_M = 0.10           # điểm LiDAR cách vật trên bản đồ hơn chừng này là vật mới
SCAN_MAX_AGE_S = 0.75         # như trang Quan sát xe
LIVE_WINDOW_S = 6.0           # "Tìm ô đỗ" dựng bản đồ từ các vòng C1 THẬT của xe trong chừng này giây gần nhất
LIVE_MIN_SCANS = 30           # 1 s đầu bị bỏ như lúc mô-tơ khởi động; bộ dựng bản đồ cần ≥ 20 vòng còn lại
LIVE_STILL_M = 0.02           # odometry C1 trong cửa sổ lệch quá chừng này (hay quá LIVE_STILL_DEG) = xe đang chạy
LIVE_STILL_DEG = 2.0
FIX_MAX_AGE_S = 1.5           # không giữ khóa bản đồ chỉ bằng odometry mãi
PRESET_LABELS = {"bam_sau": "Bám sau", "bam_cao": "Bám cao", "nhin_lui": "Nhìn lùi", "tren": "Từ trên"}

def empty_library_text(problems: list[str], root=pl.PLACES_DIR) -> str:
    lines = [f"Chưa có địa điểm nào đã quét trong {root}.",
             "",
             "Cách thêm một địa điểm (chi tiết ở docs/FSD_BETA.md):",
             "1. Ghi LiDAR ở sa bàn rồi dựng bản đồ bằng lidar.map_builder.",
             "2. Quay sa bàn bằng điện thoại, huấn luyện 3D Gaussian Splatting trên server, xuất scene.ply.",
             "3. python -m autopark.perception.places them --ten <tên> --ban-do <thư mục bản đồ> --canh scene.ply "
             "--cap-diem cap_diem.csv",
             "",
             "Trong lúc chờ, FSD 3D hiện sơ đồ Live LiDAR, không cần quét trước."]
    if problems:
        lines += ["", "Địa điểm đọc lỗi:"] + [f"• {p}" for p in problems]
    return "\n".join(lines)


class Fsd3DPanel(QWidget):
    """Nhận `submit(scan, lidar_pose, pose_epoch)` từ trang Quan sát xe khi tab đang mở."""

    _tracked = Signal(object)
    _cloud_loaded = Signal(object)

    def __init__(self, parent=None, *, library=None, use_gl: bool | None = None, clock=time.monotonic,
                 tracker_factory=None):
        super().__init__(parent)
        from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY, LIDAR_YAW_DEG
        from autopark.ui.surround_3d_gl import gl_available
        self.setObjectName("fsd3dPanel")
        self.setAccessibleName("FSD 3D")
        self.setStyleSheet(theme.STYLE + FSD_STYLE)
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
        self._scan_at: float | None = None
        self._last_scan = None
        self._live = deque(maxlen=200)         # (lúc nhận, vòng C1, odometry) gửi từ xe, cho "Tìm ô đỗ"
        self._evidence: lo.ScanEvidence | None = None
        self._generation = 0
        self._worker_generation = -1
        self._track_input = None
        self._fix_at = None
        self._fix_odom = None
        self._camera_count = 0
        self._refreshed_camera_count = -1
        self._tof_frame: TofOverlayFrame | None = None
        self._tof_at: float | None = None
        self._no_data_reason = "Đang chờ vòng LiDAR mới"
        self._track_note = ("Chưa có địa điểm" if not self.places else
                            "Không có OpenGL" if not self.gl else "Đang tìm địa điểm")
        self._tracked.connect(self._apply_track, Qt.ConnectionType.QueuedConnection)
        self._cloud_loaded.connect(self._apply_cloud, Qt.ConnectionType.QueuedConnection)

        self.stage = QGridLayout(self)
        # Let resizeEvent reflow the header/ToF before an old wide layout can clamp the window.
        self.stage.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setMinimumWidth(440)
        self.stage.setContentsMargins(8, 8, 8, 8)
        self.stage.setSpacing(10)
        self._layout_mode = None
        self.header = QFrame(); self.header.setObjectName("fsdHeader")
        header = QGridLayout(self.header)
        header.setContentsMargins(14, 8, 10, 8); header.setSpacing(10)
        self.title = QLabel("FSD 3D"); self.title.setObjectName("fsdTitle")
        self.source_badge = QLabel("Chờ LiDAR C1"); self.source_badge.setObjectName("fsdSource")
        self.source_badge.setTextFormat(Qt.TextFormat.PlainText)
        self.details_button = QPushButton("Chi tiết"); self.details_button.setObjectName("fsdDetails")
        self.details_button.setCheckable(True)
        self.details_button.setToolTip("Nguồn dữ liệu, độ mới và ý nghĩa các lớp hiển thị")
        header.addWidget(self.title, 0, 0); header.addWidget(self.source_badge, 0, 1)
        header.setColumnStretch(1, 1); header.addWidget(self.details_button, 0, 2)
        self.stage.addWidget(self.header, 0, 0, 1, 2)
        self.scene_frame = QFrame(); self.scene_frame.setObjectName("fsdScene")
        scene_layout = QGridLayout(self.scene_frame)
        scene_layout.setContentsMargins(1, 1, 1, 1)
        self.canvas = None
        self.preset_buttons: dict[str, QPushButton] = {}
        from autopark.ui.lidar_schematic import LidarSchematicCanvas
        self.stack = QStackedWidget(self)
        self.schematic = LidarSchematicCanvas(self, body=self.body, lidar_xy=self.mount_xy)
        self.schematic.on_manual_view = self._manual_view
        self.stack.addWidget(self.schematic)
        if self.places and self.gl:
            from autopark.ui.splat_gl import SplatGLWidget
            self.canvas = SplatGLWidget(self, body=self.body)
            self.canvas.on_manual_view = self._manual_view
            self.stack.addWidget(self.canvas)
        scene_layout.addWidget(self.stack, 0, 0)
        self.view_bar = QFrame(); self.view_bar.setObjectName("fsdViews")
        bar = QHBoxLayout(self.view_bar)
        bar.setContentsMargins(4, 4, 4, 4); bar.setSpacing(2)
        group = QButtonGroup(self); group.setExclusive(True)
        self._preset_group = group
        for key, label in PRESET_LABELS.items():
            button = QPushButton(label); button.setObjectName("fsdView")
            button.setCheckable(True); button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip(label); button.setAccessibleName(label)
            button.clicked.connect(lambda _checked=False, k=key: self.use_preset(k))
            group.addButton(button); bar.addWidget(button); self.preset_buttons[key] = button
        self.preset_buttons["bam_sau"].setChecked(True)
        scene_layout.addWidget(self.view_bar, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        self.view_bar.raise_()
        self.details = QFrame(); self.details.setObjectName("fsdDetailsPanel")
        info = QVBoxLayout(self.details); info.setContentsMargins(14, 10, 14, 10); info.setSpacing(5)
        self.notice = QLabel(); self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setStyleSheet("color:#efbd7c;font-size:11px;")
        self.hint = QLabel(); self.hint.setWordWrap(True); self.hint.setStyleSheet("color:#a4b9d0;font-size:11px;")
        self.tof_notice = QLabel(); self.tof_notice.setWordWrap(True)
        self.tof_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.tof_notice.setStyleSheet("color:#86cfc9;font-size:11px;")
        self.plan_notice = QLabel(); self.plan_notice.setWordWrap(True)
        self.plan_notice.setStyleSheet("color:#a4b9d0;font-size:11px;")
        for widget in (self.notice, self.hint, self.tof_notice, self.plan_notice):info.addWidget(widget)
        self.details.hide(); self.details_button.toggled.connect(self._toggle_details)
        self.tof_strip = QWidget()
        self.tof_grid = QGridLayout(self.tof_strip)
        self.tof_grid.setContentsMargins(0, 0, 0, 0); self.tof_grid.setSpacing(7)
        self.tof_tiles = [TofTile(name) for name in ("Trước", "Giữa đuôi", "Góc đuôi trái", "Góc đuôi phải")]
        for i, tile in enumerate(self.tof_tiles):
            self.tof_grid.addWidget(tile, 0, i); self.tof_grid.setColumnStretch(i, 1)
        self.tof_caption = QLabel("ToF · chỉ quan sát · gá ước lượng")
        self.tof_caption.setStyleSheet("color:#859ab2;font-size:10px;")
        self.tof_caption.setWordWrap(True)
        self.tof_grid.addWidget(self.tof_caption, 1, 0, 1, 4)
        from autopark.ui.fsd_drive import FsdDriveBar
        self.drive_bar = FsdDriveBar(self.schematic, parent=self)
        self.drive_bar.move_stop_to(header)
        header.addWidget(self.drive_bar.btn_stop, 0, 3)
        self.stage.addWidget(self.scene_frame, 1, 0, 1, 2)
        self.stage.addWidget(self.drive_bar, 2, 0, 1, 2)
        self.stage.addWidget(self.tof_strip, 3, 0, 1, 2)
        self.stage.addWidget(self.details, 4, 0, 1, 2)
        self.stage.setColumnStretch(0, 1); self.stage.setRowStretch(1, 1)
        if not self.places or self.problems:
            self.notice.setToolTip(empty_library_text(self.problems))
        elif not self.gl:
            self.notice.setToolTip("Không có OpenGL 3.3; sơ đồ LiDAR được vẽ bằng CPU.")
        self._arrange_cockpit()
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.set_tof_overlay(None)
        self._refresh_scene()

    def _toggle_details(self, shown):
        self.details.setVisible(shown)
        if shown:
            self._set_text(self.plan_notice, self.drive_bar.drive_note.text())

    def _arrange_cockpit(self):
        if not hasattr(self, "drive_bar"):
            return
        self.drive_bar.set_compact(True)
        narrow = self.width() < 760
        if narrow != self._layout_mode:
            self._layout_mode = narrow
            header = self.header.layout()
            header.removeWidget(self.title); header.removeWidget(self.source_badge)
            header.addWidget(self.title, 0, 0, 1, 2 if narrow else 1)
            if narrow:
                header.addWidget(self.source_badge, 1, 0, 1, 4)
            else:
                header.addWidget(self.source_badge, 0, 1)
            for tile in self.tof_tiles:
                self.tof_grid.removeWidget(tile)
            self.tof_grid.removeWidget(self.tof_caption)
            columns = 2 if narrow else 4
            for col in range(4):
                self.tof_grid.setColumnStretch(col, 1 if col < columns else 0)
            for i, tile in enumerate(self.tof_tiles):
                self.tof_grid.addWidget(tile, i // columns, i % columns)
            self.tof_grid.addWidget(self.tof_caption, 2 if narrow else 1, 0, 1, columns)
        small_scene = self.width() - 20 < 700
        short = {"bam_sau":"Sau", "bam_cao":"Cao", "nhin_lui":"Lùi", "tren":"Trên"}
        for key, button in self.preset_buttons.items():
            button.setText(short[key] if small_scene else PRESET_LABELS[key])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_cockpit()

    # ------------------------------------------------------------------ góc nhìn
    def use_preset(self, key: str) -> None:
        self.manual = False
        self.current_preset = key
        if key in self.preset_buttons:
            self.preset_buttons[key].setChecked(True)
        self.schematic.use_preset(key)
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
        self._set_text(self.notice, text)
        evidence = self._evidence
        if evidence is None:
            title, tone = ("C1 quá hạn" if "quá hạn" in text.casefold() else "Chờ LiDAR C1"), "warn"
        elif evidence.source_id == "pi_lidar":
            title, tone = "C1 · trực tiếp", "live"
        elif any(word in evidence.source_id.casefold() for word in ("replay", "phát lại")):
            title, tone = "C1 · phát lại", "replay"
        else:
            title, tone = "C1 · nguồn chưa xác minh", "warn"
        self._set_text(self.source_badge, title)
        self.source_badge.setToolTip(text)
        if self.source_badge.property("tone") != tone:
            self.source_badge.setProperty("tone", tone)
            self.source_badge.style().unpolish(self.source_badge)
            self.source_badge.style().polish(self.source_badge)

    @staticmethod
    def _set_text(label: QLabel, text: str) -> None:
        # Tránh tạo lại layout của overlay mỗi lần timer/submit dù nội dung không đổi.
        if label.text() != text:
            label.setText(text)

    # ------------------------------------------------------------------ đầu vào
    def set_camera_count(self, count: int) -> None:
        self._camera_count = max(0, min(int(count), 4))

    def set_tof_overlay(self, frame: TofOverlayFrame | None) -> None:
        """Nhận lớp xem ToF riêng. Không lấy ToF để bù C1, không ảnh hưởng định vị/map."""
        if self._closed.is_set():
            return
        self._tof_at = None
        if frame is not None and frame.fresh:
            age = frame.age_s if frame.age_s is not None else 0.0
            if not math.isfinite(age) or not 0 <= age <= TOF_MAX_AGE_S:
                frame = empty_tof_overlay("ToF quá hạn; bỏ số đo cũ")
            else:
                self._tof_at = self.clock() - age
        previous = self._tof_frame
        self._tof_frame = frame
        self.schematic.set_tof_overlay(frame)
        if frame is None:
            text = "ToF: chưa có dữ liệu"
        else:
            readings = " · ".join(f"{r.label}: {r.readout}" for r in frame.readings)
            text = frame.summary + ("\n" + readings if readings else "")
        self._set_text(self.tof_notice, text)
        by_index = {r.index:r for r in frame.readings} if frame is not None else {}
        for i, tile in enumerate(self.tof_tiles):
            tile.set_reading(by_index.get(i), frame)
        caption = f"ToF · {frame.source} · {frame.valid_count}/4 hợp lệ · chỉ quan sát" if frame is not None and frame.fresh else "ToF · chưa có dữ liệu mới · chỉ quan sát"
        self._set_text(self.tof_caption, caption + " · gá ước lượng")
        self.tof_caption.setToolTip(text)
        if (previous is None or frame is None or previous.fresh != frame.fresh
                or previous.readings != frame.readings):
            self._update_tof_gl()

    def _update_tof_gl(self) -> None:
        if self.canvas is not None:
            pose = self.vehicle_pose_now() if self.stack.currentWidget() is self.canvas else None
            self.canvas.set_tof_overlay(self._tof_frame, pose)

    def scan_fresh(self) -> bool:
        return self._scan_at is not None and 0 <= self.clock() - self._scan_at <= SCAN_MAX_AGE_S

    def goal_edit_context(self) -> tuple:
        """Stable across scan ticks, different after a source/frame/epoch discontinuity."""
        stamp = self._last_scan.stamp if self._last_scan is not None else None
        epoch = self._last_odom[1] if self._last_odom is not None else None
        return (self._generation, getattr(stamp, "source_id", None),
                getattr(stamp, "frame_id", None), epoch, self.scan_fresh())

    def clear_scan(self, reason: str = "Không có vòng LiDAR mới") -> None:
        had_geometry = (self._scan_at is not None or self._last_scan is not None or self._evidence is not None or
                        self._last_odom is not None or self._fix_at is not None or self._fix_odom is not None or
                        self.state.status != pl.SEARCHING or self.state.place is not None or
                        self.state.sensor_pose is not None)
        if not had_geometry:
            # Quan sát xe gọi mỗi 60 ms khi thiếu dữ liệu. Không xóa/vẽ lại cảnh trống
            # đã được xóa trước đó, nhưng vẫn thông báo lý do và số camera mới.
            changed = self._no_data_reason != reason or self.state.message != reason
            if changed:
                self.state = pl.TrackState(pl.SEARCHING, message=reason)
                self._no_data_reason = reason
            if changed or self._camera_count != self._refreshed_camera_count:
                self._refresh_scene()
            return
        self._generation += 1                        # bỏ kết quả nền của phiên cũ
        self._scan_at = self._last_scan = self._evidence = None
        self._live.clear()
        self._last_odom = self._fix_at = self._fix_odom = None
        self.state = pl.TrackState(pl.SEARCHING, message=reason)
        self.motion = lo.MotionDirection()
        self._no_data_reason = reason
        self.schematic.set_evidence(None)
        if self.canvas is not None:
            self.canvas.set_vehicle_pose(None)
            self.canvas.set_lidar(None)
            self.canvas.set_new_objects(None)
            self.canvas.set_tof_overlay(None)
        self._refresh_scene()

    def _tick(self) -> None:
        if self._closed.is_set():
            return
        if self.details.isVisible():
            self._set_text(self.plan_notice, self.drive_bar.drive_note.text())
        if self._sync_vehicle_config():
            if self._last_scan is not None and self.scan_fresh():
                self._evidence = lo.scan_evidence(self._last_scan, self.mount_xy, self.mount_yaw, body=self.body)
                self.schematic.set_evidence(self._evidence)
            self._refresh_scene(update_points=True)
        if self._tof_at is not None and not 0 <= self.clock() - self._tof_at <= TOF_MAX_AGE_S:
            self.set_tof_overlay(empty_tof_overlay("ToF quá hạn; bỏ số đo cũ"))
        if self._scan_at is not None and not self.scan_fresh():
            self.clear_scan("LiDAR quá hạn · bỏ điểm và tư thế cũ")
        elif self.canvas is not None or self._camera_count != self._refreshed_camera_count:
            # Sơ đồ CPU đổi điểm/tấm đứng chỉ ở submit()/clear_scan(), để timer chỉ
            # cập nhật khi số camera đổi. Cảnh đã quét vẫn kiểm tuổi fix trên mỗi tick.
            self._refresh_scene()

    def submit(self, scan, lidar_pose=None, pose_epoch=None, *, received_at=None) -> None:
        if self._closed.is_set() or scan is None or not hasattr(scan, "stamp"):
            return
        self._sync_vehicle_config()
        at = self.clock() if received_at is None else received_at
        if not scan.stamp.valid or not 0 <= self.clock() - at <= SCAN_MAX_AGE_S:
            self.clear_scan("Vòng LiDAR không hợp lệ hoặc đã cũ")
            return
        if self._scan_at is not None and not self.scan_fresh():
            self.clear_scan("Đổi phiên LiDAR")
        previous = self._last_scan.stamp if self._last_scan is not None else None
        if previous is not None and (previous.source_id, previous.frame_id) != (scan.stamp.source_id, scan.stamp.frame_id):
            # A different source/frame cannot inherit the old capture or pose,
            # even when its odometry epoch happens to have the same number.
            self.clear_scan("Đổi nguồn hoặc hệ tọa độ LiDAR")
        odom = None if lidar_pose is None else np.asarray(lidar_pose, np.float64)
        if odom is not None and (odom.shape != (3,) or not np.isfinite(odom).all()):
            odom = None
        if self._last_odom is not None and self._last_odom[1] != pose_epoch:
            self.clear_scan("Đổi hệ odometry")
        self._scan_at = at
        self._last_scan = scan
        self._last_odom = (odom, pose_epoch)
        self._live.append((at, scan, odom))
        self._evidence = lo.scan_evidence(scan, self.mount_xy, self.mount_yaw, body=self.body)
        self.schematic.set_evidence(self._evidence)
        self._refresh_scene(update_points=True)
        if self.canvas is None or self._track_job is not None:
            return                                   # không dồn hàng đợi định vị
        angles = np.asarray(scan.angles_rad, np.float64)
        ranges = np.asarray(scan.ranges_m, np.float64)
        generation = self._generation
        self._track_input = (generation, at, odom, pose_epoch)

        def track():
            if generation != self._worker_generation:
                self.tracker.reset()
                self._worker_generation = generation
            return self.tracker.step(angles, ranges, odom, pose_epoch)

        self._track_job = self._track_pool.submit(track)
        self._track_job.add_done_callback(lambda f: self._emit(self._tracked, f))

    def _emit(self, signal, future) -> None:
        if not self._closed.is_set():
            try:
                signal.emit(future)
            except RuntimeError:
                pass

    def live_scans(self) -> tuple[list, str | None]:
        """Các vòng C1 THẬT của xe trong `LIVE_WINDOW_S` giây gần nhất, và lý do không dùng được (None = dùng được).
        Bản đồ tĩnh chỉ đúng khi xe đứng yên: odometry C1 (nếu có) phải gần như không đổi trong cửa sổ."""
        now = self.clock()
        items = [(at, scan, odom) for at, scan, odom in self._live if 0 <= now - at <= LIVE_WINDOW_S]
        if not self.scan_fresh() or not items:
            return [], "Chưa có vòng LiDAR từ xe: kết nối xe và bật C1 ở trang Quan sát xe"
        if len(items) < LIVE_MIN_SCANS:
            return [], f"Mới có {len(items)} vòng LiDAR từ xe; chờ thêm vài giây (cần {LIVE_MIN_SCANS})"
        from autopark.application.lidar_mapping import MIN_PLACEMENT_SCANS, PREVIEW_CONFIG
        first_stamp = items[0][1].stamp.t
        usable = sum(scan.stamp.t - first_stamp >= PREVIEW_CONFIG.skip_seconds - 1e-9 for _, scan, _ in items)
        if usable < MIN_PLACEMENT_SCANS:
            return [], f"Đang gom C1: {usable}/{MIN_PLACEMENT_SCANS} vòng sau đoạn khởi động; chờ thêm"
        poses = np.array([o for _, _, o in items if o is not None], np.float64).reshape(-1, 3)
        if len(poses):
            spread = float(np.hypot(*(poses[:, :2] - poses[0, :2]).T).max())
            turn = float(np.degrees(np.abs(np.angle(np.exp(1j * (poses[:, 2] - poses[0, 2]))))).max())
            if spread > LIVE_STILL_M or turn > LIVE_STILL_DEG:
                return [], "Xe đang chạy: dừng xe rồi bấm Tìm ô đỗ (bản đồ dựng khi xe đứng yên)"
        return [scan for _, scan, _ in items], None

    def sensor_pose_now(self) -> np.ndarray | None:
        if (not self.scan_fresh() or self.state.status != pl.TRACKING or self.state.misses or
                self.state.sensor_pose is None or self._fix_at is None):
            return None
        age = self.clock() - self._fix_at
        if not 0 <= age <= FIX_MAX_AGE_S:
            return None
        odom, epoch = self._last_odom if self._last_odom is not None else (None, None)
        fix_odom, fix_epoch = self._fix_odom if self._fix_odom is not None else (None, None)
        if odom is not None and fix_odom is not None and epoch == fix_epoch:
            return pl.compose(self.state.sensor_pose, pl.compose(pl.inverse(fix_odom), odom))
        # Không dùng pose của vòng cũ để vẽ vòng mới nếu không có odometry cùng epoch.
        return self.state.sensor_pose if self._scan_at == self._fix_at else None

    def vehicle_pose_now(self) -> np.ndarray | None:
        from autopark.perception.ground_memory import vehicle_pose_from_sensor
        sensor = self.sensor_pose_now()
        return None if sensor is None else vehicle_pose_from_sensor(sensor, self.mount_xy, self.mount_yaw)

    def _refresh_scene(self, *, update_points: bool = False) -> None:
        """Cảnh đã ghi chỉ hiện khi có pose NEW hợp lệ; mọi trạng thái khác về sơ đồ LiDAR."""
        self._refreshed_camera_count = self._camera_count
        name = self.state.place.name if self.state.place is not None else None
        e = self._evidence
        # Nguồn pi_lidar do RemoteSensorLink tạo. Các nguồn khác có thể là replay/test,
        # không được gắn nhãn trực tiếp chỉ vì vừa submit vào widget.
        live = e is not None and e.source_id == "pi_lidar"
        source = "LiDAR trực tiếp" if live else (f"Nguồn {e.source_id}" if e is not None else "Chưa có dữ liệu")
        bridge = self.drive_bar._bridge()
        parking_map = bridge is not None and bridge.window.slot_picker.active_real_map() is not None
        can_show_map = (not parking_map and self.canvas is not None and name in self._clouds
                        and getattr(self.canvas, "body", None) == self.body and
                        self.vehicle_pose_now() is not None and self.canvas.error is None)
        if can_show_map:
            switched = self.stack.currentWidget() is not self.canvas
            if switched:
                self.stack.setCurrentWidget(self.canvas)
            if self._shown_place != name:
                self.canvas.set_cloud(self._clouds[name])
                self._shown_place = name
                switched = True
            if switched or update_points:
                self._show_scan()
            self._set_badge(f"Cảnh đã quét · {name} · khớp {self.state.fit:.2f} · {source}", ok=live)
            self._set_text(self.hint, "Vàng: điểm gần vật bản đồ · cam: điểm mới trong ô FREE đã ghi · tím: chưa biết/ngoài bản đồ.\n"
                           "Tấm đứng, hướng gá C1 ước lượng; cảnh có thể đã thay đổi. Chỉ để xem.")
            return
        if self.stack.currentWidget() is not self.schematic:
            self.stack.setCurrentWidget(self.schematic)
            self._update_tof_gl()
        if self.canvas is not None and self.state.status == pl.TRACKING and self.sensor_pose_now() is None:
            note = "Chưa có tư thế bản đồ mới"
        elif self.canvas is not None and self.canvas.error is not None:
            note = "Lỗi OpenGL"
        else:
            note = self._track_note
        if e is None:
            text = self._no_data_reason
        else:
            text = (f"C1 {e.source_id} · {e.usable_beams}/{e.total_beams} điểm dùng được · "
                    f"{e.unknown_sectors}/{len(e.covered)} dải chưa biết · {note}")
        prefix = "Sơ đồ trực tiếp" if live else "Sơ đồ điểm đo (nguồn chưa xác minh)" if e is not None else "Sơ đồ C1"
        self._set_badge(f"{prefix} · {text}", ok=False)
        self._set_text(self.hint, "Vàng: điểm đo mặt quét 16 cm · cam: tấm suy ra (cao giả định) · xám: chưa biết.\n"
                       f"Camera mới {self._camera_count}/4, không dán ảnh; hướng gá C1 ước lượng. "
                       "Không thấy vật không nghĩa là trống. Chỉ để xem.")

    def _show_scan(self) -> None:
        """Điểm mới chỉ được phân loại ở ô FREE trong bản đồ, mọi nơi khác giữ chưa biết."""
        pose = self.vehicle_pose_now()
        if pose is None or self._evidence is None:
            self.canvas.set_lidar(None)
            self.canvas.set_new_objects(None)
            self.canvas.set_tof_overlay(None)
            return
        self.canvas.set_vehicle_pose(pose)
        self._update_tof_gl()
        self._update_motion(pose)
        local = self._evidence.points
        c, s = math.cos(pose[2]), math.sin(pose[2])
        world = np.column_stack([pose[0] + c * local[:, 0] - s * local[:, 1], pose[1] + s * local[:, 0] + c * local[:, 1]])
        categories = np.full(len(world), lo.MAP_UNCERTAIN, np.uint8)
        try:
            lmap = self.tracker.map_for(self.state.place)
            categories = lo.classify_map_returns(lmap, world, threshold_m=NEW_OBJECT_M)
        except Exception:  # noqa: BLE001 - không phân loại được: giữ chưa biết
            pass
        new = categories == lo.MAP_NEW
        self.canvas.set_lidar(world, new, uncertain_mask=categories == lo.MAP_UNCERTAIN)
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
        if future is not self._track_job:
            return
        inputs = self._track_input
        self._track_job = self._track_input = None
        if inputs is None or inputs[0] != self._generation or not self.scan_fresh():
            return
        try:
            state = future.result()
        except Exception as exc:  # noqa: BLE001 - báo lỗi định vị trong giao diện
            self.state = pl.TrackState(pl.SEARCHING, message="Lỗi định vị")
            self._track_note = f"Lỗi định vị: {' '.join(str(exc).split())[:100]}"
            self._refresh_scene()
            return
        self.state = state
        self._track_note = state.message
        if state.status != pl.TRACKING or state.misses:
            self._fix_at = self._fix_odom = None
            self._refresh_scene()
            return
        self._fix_at, self._fix_odom = inputs[1], (inputs[2], inputs[3])
        name = state.place.name
        if name in self._clouds:
            self._refresh_scene(update_points=True)
        elif self._load_job is None:
            self._track_note = f"Đã khớp {name} · đang nạp cảnh 3D"
            place = state.place
            self._load_job = self._load_pool.submit(lambda: (place.name, place.load_cloud()))
            self._load_job.add_done_callback(lambda f: self._emit(self._cloud_loaded, f))
            self._refresh_scene()

    def _apply_cloud(self, future) -> None:
        self._load_job = None
        if self._closed.is_set():
            return
        try:
            name, cloud = future.result()
        except Exception as exc:  # noqa: BLE001 - tệp cảnh hỏng: báo, vẫn hiện xe và LiDAR
            self._track_note = f"Không nạp được cảnh 3D: {' '.join(str(exc).split())[:100]}"
            self._refresh_scene()
            return
        self._clouds[name] = cloud
        self._refresh_scene(update_points=True)

    def set_parking_provider(self, provider) -> None:
        """`provider()` trả trang Đỗ xe (MainWindow) để thanh lái điều khiển phiên đỗ của nó (07/12/2026)."""
        self.drive_bar.disconnect_motion()
        self.drive_bar.provider = provider
        self.drive_bar.scan_source = self.live_scans
        self.drive_bar.bridge = None
        self.drive_bar.refresh(force=True)
        self._arrange_cockpit()
        self._sync_vehicle_config()

    def _sync_vehicle_config(self) -> bool:
        """Scan filtering and metric rendering use the same active vehicle footprint."""
        bridge = self.drive_bar._bridge()
        if bridge is None:
            return False
        self.schematic.set_vehicle_config(bridge.window.session.cfg)
        if self.body == self.schematic.body:
            return False
        self.body = self.schematic.body
        return True

    def wait_idle(self, timeout: float = 30.0) -> None:
        """Chờ việc nền xong (cho test)."""
        for job in (self._track_job, self._load_job):
            if job is not None:
                job.result(timeout)

    def shutdown(self) -> None:
        if not self._closed.is_set():
            self._closed.set()
            self._timer.stop()
            self.drive_bar.shutdown()
            self._track_pool.shutdown(wait=False, cancel_futures=True)
            self._load_pool.shutdown(wait=False, cancel_futures=True)
            if self.canvas is not None:
                self.canvas.shutdown()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)


# Keep the former import name compatible with existing callers and replay tools.
FsdBetaPanel = Fsd3DPanel
