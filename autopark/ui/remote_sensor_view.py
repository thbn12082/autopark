"""Mở camera và bản quét C1 từ Pi để quan sát khi xe đứng yên."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import time

import cv2
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QImage
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

from autopark.perception import fisheye_calib
from autopark.perception.calib_board import BoardSpec
from autopark.rig.remote_view_link import RemoteSensorLink, _host_name
from autopark.ui import theme
from autopark.ui.rig_app import CameraTile, to_qimage as _rgb_qimage, write_image
from autopark.ui.scan_view import ScanView
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.surround_view_panel import SurroundViewPanel


DISPLAY_STALE_S = 0.75
RECONNECT_S = 5.0               # app: phiên xem hỏng/hết giờ thì mở lại sau ngần này giây
RIG_CALIB_FRAMES = 3            # nút Hiệu chuẩn camera: số ảnh khác nhau lấy từ mỗi camera
RIG_CALIB_COLLECT_S = 6.0       # gom ảnh tối đa ngần này giây; camera không có ảnh thì báo riêng
ACTIVE = {"connecting", "live"}
# Vị trí đã đối chiếu trên xe theo thứ tự cổng USB của bộ bốn camera.
FOUR_CAMERA_LABELS = ("Camera 1 · Trước", "Camera 2 · Sau", "Camera 3 · Trái", "Camera 4 · Phải")


def to_qimage(image_bgr):
    """Qt accepts decoded BGR directly; retain an owned copy after the snapshot changes."""
    if not image_bgr.flags.c_contiguous:
        return _rgb_qimage(image_bgr)
    height, width = image_bgr.shape[:2]
    return QImage(image_bgr.data, width, height, image_bgr.strides[0], QImage.Format.Format_BGR888).copy()


class RemoteSensorWindow(QMainWindow):
    def __init__(self, host="", *, camera_count=1, duration_s=180.0, log_path=None,
                 calibration_dir=None, calibration_floor=False, link_factory=RemoteSensorLink, clock=time.monotonic,
                 lidar_dir=None, connection=None, check_esp32=True, saved_host=None, auto_connect=True,
                 tof_source_factory=None):
        super().__init__()
        # Trong app: kết nối trung tâm là nguồn quyết định Pi. IP đã lưu chỉ để điền trước ô nhập, không phải yêu cầu
        # kết nối. Camera/C1 không mở cổng ESP32 mà tab Kết nối xe giữ (`check_esp32=False`).
        self.connection = connection
        self.check_esp32 = check_esp32
        self.saved_host = saved_host or (lambda: "")
        self.auto_connect = connection is not None and auto_connect
        self._last_attempt = float("-inf")
        self._last_attempt_host = ""
        self.link_host = ""
        # Bản đồ LiDAR có thể chủ động mở luồng chỉ xem khi chưa kết nối trung tâm. Nếu người dùng bấm Kết nối xe,
        # phiên trung tâm tiếp quản quyền chọn Pi: Ngắt ở đó sẽ đóng luôn phiên quan sát, không trở lại IP cũ.
        self._mapping_host = None
        self._map_recording_shown = False
        self.rig_calib_button = None
        self._rig_calib = None              # đang hiệu chuẩn: {"stage", "frames", "started", "folder", "future"}
        self._rig_calib_executor = None
        self._rig_calib_box = None
        self.rig_calib_folder = None        # cho test: nơi lưu ảnh/báo cáo; None = runs/calib/<thời điểm>
        self.rig_calib_out = None           # cho test: tệp rig ghi ra; None = configs/rig/camera_rig_extrinsics_v1.json
        self.rig_calib_kwargs = {}          # cho test: tham số thêm cho calibrate_from_frames
        if camera_count not in (1, 4):
            raise ValueError("Chọn chế độ một hoặc bốn camera")
        self.setWindowTitle("AutoPark — Quan sát xe")
        self.resize(*((1450, 850) if camera_count == 4 else (1200, 720)))
        self.setMinimumSize(*((860, 600) if camera_count == 4 else (760, 530)))
        self.camera_count = camera_count
        self.duration_s = duration_s
        self.log_path = log_path
        self.calibration_dir = Path(calibration_dir) if calibration_dir is not None else None
        self.calibration_floor = calibration_floor
        self.lidar_dir = Path(lidar_dir) if lidar_dir is not None else Path("runs") / "lidar_pi"
        self.link_factory = link_factory
        self.clock = clock
        self.link = None
        self.shown_frames = [None] * camera_count
        self.shown_scan = None
        self.last_event = None
        self.tabs = None
        self.bird_eye = None
        self.surround_3d = None  # hai tab cũ đã bỏ; giữ thuộc tính None cho tương thích
        self.chase_3d = None
        self.fsd_beta = None
        self.fsd_2d = None
        self._fsd_scan_seq = None
        self.tof_source = None
        self.tof_box = None
        tof_source_injected = tof_source_factory is not None
        if camera_count == 4 and (tof_source_factory is not None or
                                  (connection is not None and link_factory is RemoteSensorLink)):
            if tof_source_factory is None:
                from autopark.application.tof_overlay_source import TofOverlaySource
                tof_source_factory = TofOverlaySource
            self.tof_source = tof_source_factory(connection, clock=clock)
        self._lidar_mount = None
        self._bev_sequences = None
        self._bev_lidar_key = None
        self._bev_logged = False

        self.host = QLineEdit(host)
        self.host.setPlaceholderText("Địa chỉ IP của Pi")
        self.host.setMaximumWidth(184)
        self.host.setAccessibleName("Địa chỉ IP của Pi")
        self.connect_button = QPushButton("Kết nối")
        self.connect_button.setObjectName("connect")
        self.stop_button = QPushButton("Dừng")
        self.stop_button.setEnabled(False)
        self.connect_button.clicked.connect(self.connect_link)
        self.host.returnPressed.connect(self.connect_link)
        self.stop_button.clicked.connect(self._stop_requested)

        title = QLabel("Quan sát xe")
        title.setObjectName("title")
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        toolbar.addWidget(title, 1)
        self.host_label = QLabel("IP của Pi")
        toolbar.addWidget(self.host_label)
        toolbar.addWidget(self.host)
        toolbar.addWidget(self.connect_button)
        toolbar.addWidget(self.stop_button)
        self.connection_shortcut = QPushButton("Kết nối xe")
        self.connection_shortcut.setObjectName("primary")
        self.connection_shortcut.clicked.connect(self._open_connection_page)
        self.connection_shortcut.setVisible(self.auto_connect and connection is not None)
        toolbar.addWidget(self.connection_shortcut)

        guide = QLabel("Giữ xe đứng yên. Camera 1–4 theo thứ tự cổng USB trên hub."
                       if camera_count == 4 else
                       "Giữ xe đứng yên. Đặt hộp trước xe rồi dịch sang trái và sang phải.")
        guide.setObjectName("guide")
        guide.setVisible(False)       # 07/12/2026: bớt chữ trên trang theo yêu cầu người dùng

        camera_labels = FOUR_CAMERA_LABELS if camera_count == 4 else ("Camera 1",)
        self.camera_tiles = [CameraTile(i + 1) for i in range(camera_count)]
        self.camera_status = [QLabel("Chờ ảnh") for _ in self.camera_tiles]
        camera_grid = QGridLayout()
        camera_grid.setContentsMargins(0, 0, 0, 0)
        camera_grid.setSpacing(12)
        for index, (tile, status) in enumerate(zip(self.camera_tiles, self.camera_status)):
            tile.setMinimumSize(200, 112)
            tile.caption = ""
            tile.set_image(None, "Chờ ảnh", False)
            name = camera_labels[index] if camera_count == 4 else "Camera USB"
            camera_grid.addWidget(self._panel(name, status, tile), index // 2, index % 2)
        camera_area = QWidget()
        camera_area.setLayout(camera_grid)

        self.scan_view = ScanView(max_range=2.0, front_up=True)
        self.scan_view.setMinimumSize(220, 220)
        self.scan_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scan_status = QLabel("Chờ bản quét")

        scan_panel = self._panel("LiDAR C1 · bán kính 2 m", self.scan_status, self.scan_view)
        directions = QHBoxLayout()
        for text, alignment in (("Trái", Qt.AlignmentFlag.AlignLeft),
                                ("↑ Trước xe", Qt.AlignmentFlag.AlignHCenter),
                                ("Phải", Qt.AlignmentFlag.AlignRight)):
            label = QLabel(text)
            label.setObjectName("axis")
            label.setAlignment(alignment)
            directions.addWidget(label, 1)
        scan_panel.layout().insertLayout(1, directions)
        # Ghi LiDAR (26/11/2026): mỗi lần bấm là một chỗ đặt xe đứng yên, dùng cho lidar/map_builder.py và
        # planning/slot_finder.py.
        self.lidar_record_button = QPushButton("Ghi LiDAR")
        self.lidar_record_button.setCheckable(True)
        self.lidar_record_button.setEnabled(False)
        self.lidar_record_button.setAccessibleName("Ghi bản quét LiDAR")
        self.lidar_record_button.toggled.connect(self._toggle_lidar_recording)
        self.lidar_record_status = QLabel("")
        self.lidar_record_status.setToolTip(f"Lưu vào {self.lidar_dir}")
        self.lidar_record_status.setTextFormat(Qt.TextFormat.PlainText)
        self.lidar_record_status.setWordWrap(True)
        self.lidar_record_status.setObjectName("guide")
        # Kèm camera (29/11/2026): ghi cả ảnh bốn camera cùng đồng hồ Pi, để dựng ảnh nhớ mặt sàn khi xe chạy
        self.lidar_record_cameras = QCheckBox("Kèm camera")
        self.lidar_record_cameras.setToolTip("Ghi cả ảnh bốn camera (≈ 2 MB/s) để thử ảnh nhớ mặt sàn khi xe chạy")
        record_row = QHBoxLayout()
        record_row.addWidget(self.lidar_record_button)
        record_row.addWidget(self.lidar_record_cameras)
        record_row.addWidget(self.lidar_record_status, 1)
        scan_panel.layout().addLayout(record_row)

        panels = QHBoxLayout()
        panels.setSpacing(14)
        panels.addWidget(camera_area, 9 if camera_count == 4 else 6)
        panels.addWidget(scan_panel, 5)

        self.link_status = QLabel("Nhập địa chỉ Pi rồi chọn Kết nối.")
        self.link_status.setTextFormat(Qt.TextFormat.PlainText)
        self.link_status.setWordWrap(True)
        self.link_status.setObjectName("guide")

        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 28, 32, 24)
        layout.setSpacing(16)
        layout.addLayout(toolbar)

        camera_page = self.camera_page = QWidget()
        sensor_layout = QVBoxLayout(camera_page)
        sensor_layout.setContentsMargins(0, 8, 0, 0)
        sensor_layout.setSpacing(10)
        sensor_layout.addWidget(guide)
        if self.calibration_dir is not None:
            self._calibration_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autopark-board")
            self._auto_gate = fisheye_calib.AutoCaptureGate()
            self._auto_poses = [[] for _ in camera_labels]
            self._auto_job = None
            self._auto_seq = None
            self.calibration_camera = QComboBox()
            self.calibration_camera.setObjectName("calibrationCamera")
            self.calibration_camera.setAccessibleName("Camera lưu ảnh bảng chuẩn")
            self.calibration_camera.addItems(list(camera_labels))
            self.calibration_button = QPushButton("Lưu ảnh bảng trên sàn" if calibration_floor else "Lưu ảnh bảng chuẩn")
            self.calibration_button.clicked.connect(self.capture_calibration)
            self.calibration_auto = QPushButton("Tự lưu ảnh")
            self.calibration_auto.setCheckable(True)
            self.calibration_auto.toggled.connect(self._toggle_calibration_auto)
            self.calibration_auto.setVisible(not calibration_floor)
            self.calibration_status = QLabel("Đặt bảng nằm ngửa ở mốc đã đo rồi lưu ảnh để kiểm tra."
                                             if calibration_floor else "Đặt bảng 9×6 góc trong vào ảnh camera đã chọn.")
            self.calibration_status.setObjectName("calibrationStatus")
            self.calibration_status.setTextFormat(Qt.TextFormat.PlainText)
            self.calibration_status.setWordWrap(True)
            calibration_controls = QHBoxLayout()
            calibration_controls.addWidget(self.calibration_camera)
            calibration_controls.addWidget(self.calibration_auto)
            calibration_controls.addWidget(self.calibration_button)
            calibration_controls.addWidget(self.calibration_status, 1)
            sensor_layout.addLayout(calibration_controls)
        sensor_layout.addLayout(panels, 1)
        if camera_count == 4:
            self.bird_eye = SurroundViewPanel()
            self.bird_eye.rendered.connect(self._record_bev_frame)
            self.tabs = QTabWidget()
            self.tabs.addTab(camera_page, "Camera và C1")
            self.tabs.addTab(self.bird_eye, "Nhìn từ trên (BEV)")
            # 05/12: chỉ giữ FSD 3D; không dựng hai panel 3D cũ trong cửa sổ Quan sát xe.
            self.fsd_beta = Fsd3DPanel(clock=self.clock)
            from autopark.ui.fsd_2d_panel import Fsd2DPanel
            self.fsd_2d = Fsd2DPanel(self.fsd_beta, connection)
            self.tabs.addTab(self.fsd_2d, "FSD 2D")
            self.tabs.addTab(self.fsd_beta, "FSD 3D")
            self.tabs.currentChanged.connect(self._change_tab)
            # Hiệu chuẩn vị trí 4 camera bằng 4 tờ ChArUco in sẵn (27/11/2026): sheet_extrinsics.calibrate_from_frames
            self.rig_calib_button = QPushButton("Hiệu chuẩn camera")
            self.rig_calib_button.setObjectName("connect")
            self.rig_calib_button.setToolTip(
                "Đặt 4 tờ hiệu chuẩn (in A4 ngang, 100%) quanh xe: mép dưới áp sát lốp, tờ nằm giữa theo vạch in. "
                "Xe đứng yên. Bấm để chụp 4 camera, tính vị trí từng camera rồi dựng lại BEV.")
            self.rig_calib_button.clicked.connect(self.start_rig_calibration)
            corner = QWidget()
            corner_layout = QHBoxLayout(corner)
            corner_layout.setContentsMargins(0, 0, 0, 0)
            corner_layout.setSpacing(10)
            self.tof_box = QCheckBox("VL53L1X (ToF)")
            self.tof_box.setToolTip("Hiện cung khoảng cách của 4 VL53L1X trên BEV / FSD từ telemetry của kết nối xe chung; không ARM, không mở thêm cổng ESP32.")
            self.tof_box.setEnabled(self.tof_source is not None)
            self.tof_box.setChecked(self.tof_source is not None and (self.auto_connect or tof_source_injected))
            self._sync_tof_toggle()
            self.tof_box.toggled.connect(lambda _checked: self.refresh())
            corner_layout.addWidget(self.tof_box)
            corner_layout.addWidget(self.rig_calib_button)
            self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)
            layout.addWidget(self.tabs, 1)
        else:
            layout.addWidget(camera_page, 1)
        layout.addWidget(self.link_status)
        self.setCentralWidget(page)
        theme.apply_dark(self)          # nền tối chung của AutoPark (26/11/2026)

        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        if self.auto_connect:
            # Dựng trang sớm nhưng chỉ mở luồng khi người dùng yêu cầu Kết nối xe hoặc Bản đồ LiDAR chủ động mở.
            for widget in (self.host_label, self.host, self.connect_button, self.stop_button):
                widget.hide()
            self.link_status.setText("Chưa kết nối xe · bấm Kết nối ở tab Kết nối xe.")
            self._sync_connection()

    # ---- nối với tab Kết nối xe ------------------------------------------------------------------------------------
    def _open_connection_page(self):
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("ket_noi_xe")

    def _vehicle_target(self) -> tuple[str, str]:
        c = self.connection
        return getattr(c, "mode", ""), getattr(c, "target", "")

    def _vehicle_busy(self) -> bool:
        c = self.connection
        return bool(getattr(c, "connected", False) or getattr(c, "connecting", False)
                    or getattr(c, "io", None) is not None or getattr(c, "connector", None) is not None)

    def central_connection_requested(self) -> bool:
        """Kết nối do người dùng yêu cầu, kể cả lúc đang chờ hoặc ESP32 chưa bắt tay được."""
        if self.connection is None:
            return False
        return bool(getattr(self.connection, "requested", self._vehicle_busy()))

    def central_target_host(self) -> str:
        mode, host = self._vehicle_target()
        return host if self.central_connection_requested() and mode == "pi" else ""

    def connection_host(self) -> str:
        """IP của yêu cầu hiện tại, không tự dùng lại QSettings sau khi Ngắt kết nối."""
        if self.connection is None:
            return self.host.text().strip()
        if self.central_connection_requested():
            # Nhường luôn quyền chọn Pi cho kết nối trung tâm, kể cả khi cùng IP (dùng lại luồng đang xem).
            self._mapping_host = None
            return self.central_target_host()
        return self._mapping_host or ""

    def _central_status_note(self) -> str:
        if self.connection is None or not self.auto_connect:
            return ""
        if not self.central_connection_requested():
            return "Phiên xem riêng · chưa yêu cầu kết nối ESP32."
        mode, target = self._vehicle_target()
        if mode != "pi":
            return "Kết nối xe đang dùng mô phỏng."
        if getattr(self.connection, "connected", False):
            return f"ESP32 đã kết nối chung · Pi {target}."
        if getattr(self.connection, "connecting", False):
            return f"Đang kết nối ESP32 · Pi {target}."
        return f"ESP32 chưa có liên lạc · Pi {target}; Camera/C1 báo riêng."

    def mapping_connect(self, host: str) -> RemoteSensorLink:
        """Bản đồ LiDAR dùng đúng luồng quan sát của cửa sổ này, không mở thêm C1 hoặc ESP32.

        Không ngắt link của một IP khác, không đổi kết nối lái của xe. Tab gọi tự lưu IP sau khi thành công.
        Nếu đang tự nối lại, trả luôn link đó để tab tiếp tục chờ mẫu LiDAR mới.
        """
        if not isinstance(host, str) or not host.strip():
            raise ValueError("Nhập địa chỉ IP của Pi trước khi kết nối LiDAR.")
        host = _host_name(host.strip())
        central = self.central_connection_requested()
        target = self._vehicle_target()
        if central:
            if target[0] != "pi":
                raise RuntimeError("Xe đang kết nối mô phỏng; ngắt kết nối xe trước khi mở LiDAR thật.")
            if target[1] != host:
                raise RuntimeError(f"Xe đang kết nối Pi {target[1]}; không mở luồng LiDAR của Pi {host}.")
            self._mapping_host = None
            # Kết nối trung tâm là lựa chọn rõ ràng của người dùng; nó được phép tiếp quản luồng xem độc lập cũ.
            if self.link is not None and self.link_host != host:
                self.stop_link()
        if self.link is not None and self.link.snapshot().status in ACTIVE:
            if self.link_host != host:
                raise RuntimeError(f"Quan sát xe đang dùng {self.link_host}; không ngắt luồng để kết nối {host}.")
        else:
            old_host, old_check = self.host.text(), self.check_esp32
            old_mapping_host = self._mapping_host
            self.host.setText(host)
            self.check_esp32 = False       # bản đồ chỉ đọc luồng LiDAR/camera, không chạm cổng ESP32
            self._mapping_host = None if central else host
            self._last_attempt = self.clock()
            self._last_attempt_host = host
            self.connect_link()
            if self.link is None:
                self.host.setText(old_host)
                self.check_esp32 = old_check
                self._mapping_host = old_mapping_host
                raise RuntimeError(self.link_status.text())
        self._mapping_host = None if central else host
        return self.link

    def _sync_connection(self) -> None:
        """App: giữ duy nhất một phiên Camera/C1 theo yêu cầu của kết nối xe hoặc bản đồ độc lập."""
        if not self.auto_connect:
            return
        host = self.connection_host()
        if not host:
            # Người dùng đã ngắt hoặc chọn mô phỏng. Dừng cả ToF (bằng stop_link), không tự nối tới IP đã lưu.
            if self.link is not None:
                self.stop_link()
            else:
                self._refresh_tof_overlay(False, force_off=True)
            self._last_attempt = float("-inf")
            self._last_attempt_host = ""
            if self.central_connection_requested() and self._vehicle_target()[0] != "pi":
                self.link_status.setText("Xe đang dùng mô phỏng; không mở Camera/C1 thật.")
            elif self.central_connection_requested():
                self.link_status.setText("Chưa có IP Pi của yêu cầu kết nối xe.")
            else:
                self.link_status.setText("Chưa kết nối xe · bấm Kết nối ở tab Kết nối xe.")
            return
        if self.link is not None and self.link_host != host:
            self.stop_link()                     # người dùng chọn Pi khác ở tab Kết nối xe
        status = self.link.snapshot().status if self.link is not None else None
        if status in ACTIVE:
            return
        if self._last_attempt_host != host:
            self._last_attempt = float("-inf")  # target mới thì nối ngay, không chờ retry của Pi cũ
        now = self.clock()
        if now - self._last_attempt < RECONNECT_S:
            return
        self._last_attempt = now
        self._last_attempt_host = host
        self.host.setText(host)
        self.check_esp32 = False
        self.connect_link()

    # ---- hiệu chuẩn vị trí camera bằng 4 tờ in ----------------------------------------------------------------
    def start_rig_calibration(self) -> None:
        """Bước 1: gom RIG_CALIB_FRAMES ảnh khác nhau của mỗi camera (ảnh trực tiếp, mới); bước 2 (luồng nền): giải."""
        if self._rig_calib is not None:
            return
        view = self.link.snapshot() if self.link is not None else None
        if view is None or view.status != "live":
            self._show_rig_result("Chưa có hình từ Pi", ["Chờ tab có hình trực tiếp từ 4 camera rồi bấm lại."], None,
                                  ok=False)
            return
        self._rig_calib = {"stage": "collect", "frames": {p: {} for p in range(1, 5)}, "started": self.clock()}
        self.rig_calib_button.setEnabled(False)
        self.rig_calib_button.setText("Đang chụp ảnh…")

    def _advance_rig_calibration(self) -> None:
        job = self._rig_calib
        if job is None:
            return
        if job["stage"] == "collect":
            view = self.link.snapshot() if self.link is not None else None
            now = self.clock()
            if view is not None:
                for index, sample in enumerate(view.cameras):
                    if sample is not None and 0 <= now - sample.at <= DISPLAY_STALE_S:
                        job["frames"][index + 1].setdefault(sample.seq, sample.frame.copy())
            enough = all(len(f) >= RIG_CALIB_FRAMES for f in job["frames"].values())
            if enough or now - job["started"] > RIG_CALIB_COLLECT_S:
                self._solve_rig_calibration(job)
            return
        if job["stage"] == "solve" and job["future"].done():
            self._finish_rig_calibration(job)

    def _solve_rig_calibration(self, job) -> None:
        from autopark.perception import extrinsics_calib as ec
        from autopark.perception import sheet_extrinsics as se
        from autopark.perception.paths import PROJECT

        frames = {port: [frame for _, frame in sorted(f.items())[-RIG_CALIB_FRAMES:]]
                  for port, f in job["frames"].items()}
        folder = self.rig_calib_folder or PROJECT / "runs" / "calib" / time.strftime("%Y%m%d-%H%M%S")
        out = self.rig_calib_out or ec.DEFAULT_OUT
        if self._rig_calib_executor is None:
            self._rig_calib_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autopark-rig-calib")
        job.update(stage="solve", folder=folder, future=self._rig_calib_executor.submit(
            se.calibrate_from_frames, frames, folder, rig_out=out, **self.rig_calib_kwargs))
        self.rig_calib_button.setText("Đang tính…")

    def _finish_rig_calibration(self, job) -> None:
        self._rig_calib = None
        self.rig_calib_button.setEnabled(True)
        self.rig_calib_button.setText("Hiệu chuẩn camera")
        try:
            run = job["future"].result()
        except Exception as exc:  # noqa: BLE001 - báo lỗi trong giao diện, không làm sập app
            self._show_rig_result("Hiệu chuẩn lỗi", [" ".join(str(exc).split())[:400]], job["folder"], ok=False)
            return
        lines = run.short_lines()
        if run.write_error:
            lines.append(f"Không ghi được kết quả: {run.write_error}")
        if run.all_ok:
            title = "Hiệu chuẩn xong: cả 4 camera đạt"
            lines.append("BEV đã dùng số đo mới.")
        elif run.ok_ports:
            title = f"Mới đạt {len(run.ok_ports)}/4 camera"
            lines.append("Đã lưu các camera đạt. Chỉnh tờ của camera chưa đạt rồi bấm lại; kiểm hiệu chuẩn BEV khi đủ cả 4.")
        else:
            title = "Chưa camera nào đạt"
            lines.append("Kiểm tờ: in đúng 100%, nằm phẳng, mép dưới áp sát lốp, đủ sáng, camera thấy trọn tờ.")
        if run.rig_path is not None:
            self._rebuild_surround_tabs()
        self._show_event(f"RIG_CALIB ok={run.ok_ports} folder={job['folder']}", deduplicate=False)
        self._show_rig_result(title, lines, job["folder"], ok=run.all_ok)

    def _show_rig_result(self, title, lines, folder, *, ok) -> None:
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information if ok else QMessageBox.Icon.Warning)
        box.setWindowTitle("Hiệu chuẩn camera")
        box.setText(title)
        box.setInformativeText("\n".join(lines) + (f"\n\nẢnh và báo cáo: {folder}" if folder else ""))
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._rig_calib_box = box
        box.open()

    def _rebuild_surround_tabs(self) -> None:
        """Dựng lại BEV để đọc tệp rig mới; không dựng lại các tab 3D đã bỏ."""
        if self.tabs is None or self.bird_eye is None:
            return
        current = self.tabs.currentIndex()
        old = self.bird_eye
        index = self.tabs.indexOf(old)
        self.tabs.blockSignals(True)
        try:
            new = SurroundViewPanel()
            new.rendered.connect(self._record_bev_frame)
            self.tabs.removeTab(index)
            self.tabs.insertTab(index, new, "Nhìn từ trên (BEV)")
            old.shutdown()
            old.deleteLater()
            self.bird_eye = new
            self.tabs.setCurrentIndex(current)
        finally:
            self.tabs.blockSignals(False)
        self._bev_sequences = None

    def _tick(self) -> None:
        self._advance_rig_calibration()
        self._sync_connection()
        if self.isVisible():   # Cả cửa sổ riêng và tab app: giữ phiên xem khi ẩn, không vẽ.
            self.refresh()
        else:
            self._refresh_tof_overlay(False, force_off=True)  # không giữ cổng riêng / dữ liệu cũ ở trang ẩn
            if (self.link is not None and self.lidar_record_button.isChecked()
                    and self.link.snapshot().status not in ACTIVE):
                self._finish_lidar_recording()
            if self.calibration_dir is not None and self.calibration_auto.isChecked() and self.link is not None:
                self._refresh_auto_calibration(self.link.snapshot(), self.clock())

    @staticmethod
    def _panel(title, status, canvas):
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("caption")
        status.setTextFormat(Qt.TextFormat.PlainText)
        header = QHBoxLayout()
        header.addWidget(label, 1)
        header.addWidget(status)
        layout.addLayout(header)
        layout.addWidget(canvas, 1)
        return panel

    def _show_event(self, message, *, deduplicate=True):
        if deduplicate:
            if message == self.last_event:
                return
            self.last_event = message
        if self.log_path is not None:
            stamp = time.strftime("%H:%M:%S")
            try:
                with self.log_path.open("a", encoding="utf-8") as log:
                    log.write(f"{stamp} {message}\n")
            except OSError as exc:
                print(f"Lỗi ghi log giao diện: {exc}", file=sys.stderr)

    def capture_calibration(self):
        if self.calibration_dir is None:
            return
        index = self.calibration_camera.currentIndex()
        view = self.link.snapshot() if self.link is not None else None
        sample = view.cameras[index] if view is not None and 0 <= index < len(view.cameras) else None
        if sample is None or view.status != "live" or not 0 <= self.clock() - sample.at <= DISPLAY_STALE_S:
            self.calibration_status.setText("Chưa có ảnh trực tiếp đủ mới từ camera đã chọn.")
            return
        frame = sample.frame
        if frame.shape != (fisheye_calib.LIVE_SIZE[1], fisheye_calib.LIVE_SIZE[0], 3) or frame.dtype.name != "uint8":
            self.calibration_status.setText("Ảnh camera phải là ảnh màu gốc {}×{}.".format(*fisheye_calib.LIVE_SIZE))
            return
        try:
            damaged = fisheye_calib.damage_reason(frame)
            if damaged:
                self.calibration_status.setText(f"Ảnh lỗi: {damaged}")
                return
            # Lượt ngoại tham giữ ảnh gốc để có thể dò bảng sau, kể cả khi nhìn rất xiên.
            if not self.calibration_floor and not fisheye_calib.detect_corners(frame, BoardSpec()).found:
                self.calibration_status.setText("Chưa thấy đủ 9×6 góc trong của bảng chuẩn.")
                return
        except (ValueError, cv2.error) as exc:
            self.calibration_status.setText(f"Lỗi kiểm tra ảnh bảng chuẩn: {exc}")
            return
        self._save_calibration_frame(index, frame)

    def _save_calibration_frame(self, index, frame):
        directory = self.calibration_dir / f"cam_p{index + 1}"
        path = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=directory, prefix="cap_", suffix=".png", delete=False) as capture:
                path = Path(capture.name)
            if not write_image(path, frame):
                raise OSError("không ghi được tệp PNG")
        except (OSError, ValueError, cv2.error) as exc:
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            self.calibration_status.setText(f"Lỗi lưu ảnh bảng chuẩn: {exc}")
            return False
        count = sum(image.is_file() for image in directory.glob("cap_*.png"))
        camera = self.calibration_camera.itemText(index)
        self.calibration_status.setText(f"Đã lưu {count} ảnh · {camera} · {path.name}")
        self._show_event(f"CALIB_CAPTURE camera={index + 1}", deduplicate=False)
        return True

    def _toggle_calibration_auto(self, active):
        self.calibration_auto.setText("Dừng tự lưu" if active else "Tự lưu ảnh")
        self.calibration_camera.setEnabled(not active)
        self.calibration_button.setEnabled(not active)
        self._auto_gate.reset()
        self._auto_seq = None
        self.calibration_status.setText("Đưa cả bàn cờ vào ảnh và giữ yên." if active else "Đã dừng tự lưu.")

    def _refresh_auto_calibration(self, view, now):
        index = self.calibration_camera.currentIndex()
        sample = view.cameras[index] if view.status == "live" else None
        if (sample is None or not 0 <= now - sample.at <= DISPLAY_STALE_S
                or (self.tabs is not None and self.tabs.currentWidget() is self.bird_eye)):
            self._auto_gate.reset()
            self._auto_seq = None
            self.calibration_status.setText("Chờ ảnh trực tiếp trong tab Camera và C1.")
            return

        if self._auto_job is not None:
            pending, future = self._auto_job
            if not future.done():
                return
            self._auto_job = None
            if self._auto_seq == pending.seq and 0 <= now - pending.at <= DISPLAY_STALE_S:
                self._use_auto_calibration_result(index, pending, future)

        if sample.seq != self._auto_seq:
            self._auto_seq = sample.seq
            future = self._calibration_executor.submit(fisheye_calib.assess_frame, sample.frame, BoardSpec())
            self._auto_job = (sample, future)

    def _use_auto_calibration_result(self, index, sample, future):
        try:
            detection, quality = future.result()
        except (ValueError, cv2.error) as exc:
            self._auto_gate.reset()
            self.calibration_status.setText(f"Lỗi kiểm tra ảnh bảng chuẩn: {exc}")
            return

        corners = detection.corners if detection.found else None
        descriptor = (fisheye_calib.pose_descriptor(corners, BoardSpec(), sample.frame.shape[:2][::-1])
                      if corners is not None else None)
        poses = self._auto_poses[index]
        ready, note = self._auto_gate.update(sample.at, corners, quality.ok, descriptor, poses)
        if ready:
            if not self._save_calibration_frame(index, sample.frame):
                return
            poses.append(descriptor)
            self._auto_gate.captured(sample.at)
            note = "Đổi vị trí hoặc nghiêng bảng"
        elif note.startswith("trùng tư thế"):
            note = "Đổi vị trí hoặc nghiêng bảng"
        elif not quality.ok and quality.found:
            note = quality.reasons[0]
        self.calibration_status.setText(f"Đã tự lưu {len(poses)} ảnh · {note}.")

    @staticmethod
    def _set_sensor_status(label, text, fresh):
        style = f"color: {theme.OK}; font-weight: 700" if fresh else f"color: {theme.WARN}"
        if label.text() != text:
            label.setText(text)
        if label.styleSheet() != style:
            label.setStyleSheet(style)

    def _can_record_lidar(self):
        return self.link is not None and hasattr(self.link, "start_lidar_recording")

    def _recording_count(self):
        """None = không có recorder; 0 là recorder đã được giữ nhưng chưa có vòng mới."""
        count = getattr(self.link, "lidar_recording_count", None)
        return count() if callable(count) else None

    def _map_recording_active(self):
        return not self.lidar_record_button.isChecked() and self._recording_count() is not None

    def _stop_requested(self):
        if self._map_recording_active():
            self.lidar_record_status.setText("Bản đồ LiDAR đang ghi. Hủy/đợi xong ở tab Bản đồ LiDAR trước.")
            return
        self.stop_link()

    def _toggle_lidar_recording(self, active):
        if active:
            if not self._can_record_lidar():
                self.lidar_record_button.blockSignals(True)
                self.lidar_record_button.setChecked(False)
                self.lidar_record_button.blockSignals(False)
                return
            if self._recording_count() is not None:
                self.lidar_record_button.blockSignals(True)
                self.lidar_record_button.setChecked(False)
                self.lidar_record_button.blockSignals(False)
                self.lidar_record_status.setText("Bản đồ LiDAR đang ghi. Chờ ghi xong trước khi ghi từ Quan sát xe.")
                return
            with_cameras = self.lidar_record_cameras.isChecked()
            name = time.strftime("chay_%Y%m%d_%H%M%S" if with_cameras else "c1_%Y%m%d_%H%M%S")
            try:
                if with_cameras:
                    path = self.link.start_lidar_recording(self.lidar_dir / name, cameras=True)
                else:
                    path = self.link.start_lidar_recording(self.lidar_dir / name)
            except (OSError, RuntimeError, ValueError) as exc:
                self.lidar_record_status.setText(f"Lỗi bắt đầu ghi: {exc}")
                self.lidar_record_button.blockSignals(True)
                self.lidar_record_button.setChecked(False)
                self.lidar_record_button.blockSignals(False)
                return
            self.lidar_record_button.setText("Dừng ghi")
            hint = "Lái chậm quanh khu cần xem." if with_cameras else "Giữ xe đứng yên."
            self.lidar_record_cameras.setEnabled(False)
            self.lidar_record_status.setText(f"Đang ghi · 0 vòng · {path.name}. {hint}")
            self._show_event(f"LIDAR_RECORD_START {path.name}", deduplicate=False)
        else:
            self._finish_lidar_recording()

    def _finish_lidar_recording(self):
        self.lidar_record_button.blockSignals(True)
        self.lidar_record_button.setChecked(False)
        self.lidar_record_button.blockSignals(False)
        self.lidar_record_button.setText("Ghi LiDAR")
        self.lidar_record_cameras.setEnabled(True)
        if not self._can_record_lidar():
            return
        try:
            result = self.link.stop_lidar_recording()
        except (OSError, RuntimeError, ValueError) as exc:
            self.lidar_record_status.setText(f"Lỗi ghi tệp LiDAR: {exc}")
            return
        if result is not None:
            path, scans = result
            self.lidar_record_status.setText(f"Đã ghi {scans} vòng · {path}")
            self._show_event(f"LIDAR_RECORD_STOP {path.name} scans={scans}", deduplicate=False)

    def connect_link(self):
        if self.link is not None and self.link.snapshot().status in ACTIVE:
            return
        self.stop_link()
        self.link_host = self.host.text().strip()
        try:
            extra = {} if self.check_esp32 else {"check_esp32": False}
            self.link = self.link_factory(self.host.text().strip(), duration_s=self.duration_s,
                                          camera_count=self.camera_count, **extra)
            self.link.start()
        except (OSError, RuntimeError, ValueError) as exc:
            self.link = None
            self.link_status.setText(f"Lỗi kết nối: {exc}")
            self._show_event(f"ERROR {exc}")
            return
        self.refresh()

    def stop_link(self):
        self._refresh_tof_overlay(False)
        if self.link is not None:
            if self.lidar_record_button.isChecked():
                self._finish_lidar_recording()
            self.link.close()
            self.link = None
            self._show_event("STOPPED")
        self.link_host = ""
        self.shown_frames = [None] * self.camera_count
        self.shown_scan = None
        self._fsd_scan_seq = None
        if self.fsd_beta is not None:
            self.fsd_beta.set_camera_count(0)
            self.fsd_beta.clear_scan("Đã ngắt luồng LiDAR")
        if self.fsd_2d is not None and not self.fsd_2d._shutdown:
            self.fsd_2d.receive_scan(None, fresh=False)
        if self.calibration_dir is not None:
            self._auto_gate.reset()
            self._auto_seq = None
        self._bev_sequences = None
        self._bev_logged = False
        if self.bird_eye is not None:
            self.bird_eye.clear()
        for tile, status in zip(self.camera_tiles, self.camera_status):
            tile.pixmap = None
            tile.set_image(None, "Chờ ảnh", False)
            self._set_sensor_status(status, "Chờ ảnh", False)
        self.scan_view.set_scan(None, stale=True)
        self._set_sensor_status(self.scan_status, "Chờ bản quét", False)
        self.lidar_record_button.setEnabled(False)
        if self._map_recording_shown:
            self._map_recording_shown = False
            self.lidar_record_cameras.setEnabled(True)
            self.lidar_record_status.setText("")
        self.link_status.setText("Chọn Kết nối để mở phiên quan sát.")
        self.host.setEnabled(True)
        self.connect_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    def _refresh_camera(self, index, sample, now, active, *, draw=True):
        fresh = active and sample is not None and 0 <= now - sample.at <= DISPLAY_STALE_S
        # BEV/FSD vẫn dùng tình trạng mới của camera và dữ liệu gốc trong link, nhưng không cần
        # đổi BGR → QImage → QPixmap cho bốn ô camera đang ẩn (≈10 ms mỗi nhịp với 720p).
        if not draw:
            return fresh
        tile, status = self.camera_tiles[index], self.camera_status[index]
        if fresh:
            self._set_sensor_status(status, "Trực tiếp", True)
            if sample.seq != self.shown_frames[index]:
                tile.set_image(to_qimage(sample.frame), f"Ảnh {sample.seq}", False)
                self.shown_frames[index] = sample.seq
        else:
            text = "Dữ liệu cũ" if sample is not None else "Chờ ảnh"
            self._set_sensor_status(status, text, False)
            if self.shown_frames[index] is not None or tile.detail != text:
                tile.pixmap = None
                tile.set_image(None, text, True)
                self.shown_frames[index] = None
        return fresh

    def _change_tab(self, _index):
        self._bev_sequences = None
        if self.tabs.currentWidget() is not self.bird_eye:
            self.bird_eye.clear()
        # Trở lại Camera và C1 phải vẽ ngay mẫu mới hoặc xóa mẫu cũ; không chờ timer vòng sau.
        self.refresh()

    def _refresh_bev(self, samples, camera_fresh, scan=None, lidar_pose=None, pose_epoch=None):
        if self.tabs is None or self.tabs.currentWidget() is not self.bird_eye:
            return
        sequences = tuple(sample.seq if fresh else None for sample, fresh in zip(samples, camera_fresh))
        previous = self._bev_sequences
        lidar_key = (scan.stamp, lidar_pose, pose_epoch) if scan is not None else None
        previous_lidar = self._bev_lidar_key
        if sequences == previous and lidar_key == previous_lidar:
            return
        self._bev_sequences = sequences
        self._bev_lidar_key = lidar_key
        if ((previous_lidar is not None and lidar_key is None)
                or (previous is not None and any(old is not None and new is None for old, new in zip(previous, sequences)))):
            self.bird_eye.clear()
        frames = {index: sample.frame for index, (sample, fresh) in enumerate(zip(samples, camera_fresh), 1)
                  if fresh}
        if frames:
            lidar = None
            if scan is not None:
                from autopark.perception.surround_view import lidar_points
                lidar = lidar_points(scan)       # LiDAR canh vùng AI vẽ ở góc xe
            if lidar_pose is not None:
                self.bird_eye.submit(frames, lidar, lidar_pose=lidar_pose, pose_epoch=pose_epoch)
            else:
                self.bird_eye.submit(frames, lidar)

    def _refresh_fsd(self, view, camera_fresh, scan_fresh):
        """Tab FSD 3D dùng vòng quét và tư thế odometry mới, độc lập với các panel 3D cũ."""
        if self.tabs is None or self.fsd_beta is None or self.tabs.currentWidget() not in (self.fsd_beta, self.fsd_2d):
            return
        scan_fresh = bool(scan_fresh and view.scan is not None and view.scan.stamp.valid
                          and view.scan.stamp.source_id == "pi_lidar")
        self.fsd_beta.set_camera_count(sum(camera_fresh))
        if scan_fresh and view.scan_seq != self._fsd_scan_seq:
            self._fsd_scan_seq = view.scan_seq
            self.fsd_beta.submit(view.scan, getattr(view, "lidar_pose", None),
                                 getattr(view, "lidar_pose_epoch", None), received_at=view.scan_at)
        elif not scan_fresh:
            self._fsd_scan_seq = None
            self.fsd_beta.clear_scan("LiDAR cũ hoặc chưa có vòng quét")
        if self.fsd_2d is not None:
            self.fsd_2d.receive_scan(view.scan, fresh=scan_fresh,
                                     allow_auto_map=self.tabs.currentWidget() in (self.fsd_2d, self.fsd_beta))

    def _sync_tof_toggle(self) -> bool:
        """Kết nối xe là yêu cầu duy nhất trong app; công tắc chỉ dùng ở cửa sổ xem riêng."""
        automatic = self.auto_connect or self.central_connection_requested()
        box = self.tof_box
        if box is not None:
            text = "VL53L1X (ToF tự động)" if automatic else "VL53L1X (ToF)"
            if box.text() != text:
                box.setText(text)
            box.setEnabled(not automatic and self.tof_source is not None)
            if automatic and self.tof_source is not None and not box.isChecked():
                previous = box.blockSignals(True)
                box.setChecked(True)
                box.blockSignals(previous)
        return automatic

    def _refresh_tof_overlay(self, observer_active, *, force_off=False):
        """ESP32 ToF đọc tự động từ kết nối chung, độc lập với việc Camera/C1 còn có luồng hay không."""
        automatic = self._sync_tof_toggle()
        central_requested = self.central_connection_requested()
        central_host = self.central_target_host()
        current = self.tabs.currentWidget() if self.tabs is not None else None
        shown = current is not None and current in (self.bird_eye, self.fsd_beta, self.fsd_2d)
        # Ở phiên kết nối chung, camera/lidar có thể chưa kết nối hoặc bị lỗi nhưng ESP32 vẫn có dữ liệu mới.
        # Không dùng IP của camera (có thể là Pi cũ) để chọn telemetry ESP32. Không coi mô phỏng là xe thật.
        available = bool(central_host) if central_requested else observer_active
        enabled = bool(not force_off and available and self.isVisible() and shown and self.tof_source is not None
                       and (automatic or (self.tof_box is not None and self.tof_box.isChecked())))
        # Trong app không mở phiên ESP32 riêng chỉ để xem ToF. Có thể hiện trạng thái chờ khi chỉ mở Camera/C1.
        central_ready = not automatic or (bool(central_host) and self._vehicle_busy())
        source_host = central_host if automatic else self.link_host
        frame = None
        if self.tof_source is not None:
            try:
                source_enabled = enabled and central_ready
                frame = self.tof_source.poll(source_host if source_enabled else "", enabled=source_enabled)
                if enabled and not central_ready:
                    from autopark.perception.tof_overlay import empty_tof_overlay
                    frame = empty_tof_overlay("Chưa có telemetry chung ESP32 · dùng tab Kết nối xe")
            except Exception as exc:  # lớp xem ToF không được làm hỏng camera/LiDAR
                from autopark.perception.tof_overlay import empty_tof_overlay
                frame = empty_tof_overlay(f"ToF không đọc được: {exc}")
        for panel in (self.bird_eye, self.fsd_beta, self.fsd_2d):
            if panel is not None:
                panel.set_tof_overlay(frame if enabled and current is panel else None)

    def _record_bev_frame(self, camera_count, is_preview):
        if camera_count == self.camera_count and not self._bev_logged:
            self._bev_logged = True
            mode = "preview" if is_preview else "calibrated"
            self._show_event(f"BEV_RENDERED cameras={camera_count} mode={mode}", deduplicate=False)

    def refresh(self):
        if self.auto_connect and self.link is not None and self.connection_host() != self.link_host:
            # Có thể đổi tab nhanh hơn nhịp timer. Không hiển thị/ghi lần quét của Pi cũ dù chỉ trong một khung.
            self._sync_connection()
            return
        if self.link is None:
            self._refresh_tof_overlay(False)
            return
        view = self.link.snapshot()
        now = self.clock()
        is_active = view.status in ACTIVE
        self.host.setEnabled(not is_active)
        self.connect_button.setEnabled(not is_active)
        self.stop_button.setEnabled(is_active and not self._map_recording_active())

        draw_sensor_tiles = self.tabs is None or self.tabs.currentWidget() is self.camera_page
        camera_fresh = [self._refresh_camera(i, sample, now, is_active, draw=draw_sensor_tiles)
                        for i, sample in enumerate(view.cameras)]
        if self.calibration_dir is not None and self.calibration_auto.isChecked():
            self._refresh_auto_calibration(view, now)
        scan_fresh = (is_active and view.scan is not None and view.scan.stamp.valid and view.scan_at is not None
                      and 0 <= now - view.scan_at <= DISPLAY_STALE_S)
        self._refresh_bev(view.cameras, camera_fresh, view.scan if scan_fresh else None,
                          getattr(view, "lidar_pose", None) if scan_fresh else None,
                          getattr(view, "lidar_pose_epoch", None))
        self._refresh_fsd(view, camera_fresh, scan_fresh)
        self._refresh_tof_overlay(is_active)

        recording = self.lidar_record_button.isChecked()
        foreign_recording = self._map_recording_active()
        self.lidar_record_button.setEnabled(recording or (scan_fresh and self._can_record_lidar() and not foreign_recording))
        self.lidar_record_cameras.setEnabled(not recording and not foreign_recording)
        if foreign_recording:
            self._map_recording_shown = True
            self.lidar_record_status.setText("Bản đồ LiDAR đang ghi riêng. Chờ 15 giây hoặc hủy ở tab Bản đồ LiDAR.")
        elif self._map_recording_shown:
            self._map_recording_shown = False
            self.lidar_record_status.setText("")
        if recording:
            if not is_active:
                self._finish_lidar_recording()
            else:
                count = self._recording_count()
                frames = (self.link.camera_recording_count() if hasattr(self.link, "camera_recording_count")
                          else None)
                if count is not None:
                    text = (f"Đang ghi · {count} vòng · {frames} ảnh. Lái chậm quanh khu cần xem." if frames is not None
                            else f"Đang ghi · {count} vòng. Giữ xe đứng yên.")
                    if self.lidar_record_status.text() != text:
                        self.lidar_record_status.setText(text)

        if draw_sensor_tiles:
            if scan_fresh:
                self._set_sensor_status(self.scan_status, "Trực tiếp", True)
                if view.scan_seq != self.shown_scan:
                    self.scan_view.set_scan(view.scan, stale=False)
                    self.shown_scan = view.scan_seq
            else:
                text = "Dữ liệu cũ" if view.scan_at is not None else "Chờ bản quét"
                self._set_sensor_status(self.scan_status, text, False)
                if self.shown_scan is not None or not self.scan_view.stale:
                    self.scan_view.set_scan(None, stale=True)
                    self.shown_scan = None

        status_text = {
            "connecting": "Đang kết nối. Nhập mật khẩu Pi ở cửa sổ SSH nếu được hỏi.",
            "live": f"Wi-Fi · {sum(camera_fresh)}/{self.camera_count} camera trực tiếp"
                    f" · C1 {'đang cập nhật' if scan_fresh else 'đang chờ mẫu mới'}.",
            "ended": "Phiên quan sát đã kết thúc." + (" Đang tự kết nối lại." if self.connection is not None
                                                      else " Chọn Kết nối để mở lại."),
            "error": "Kết nối có lỗi." + (" Tự thử lại sau vài giây." if self.connection is not None
                                          else " Kiểm tra cửa sổ SSH rồi thử lại."),
            "stopped": "Phiên quan sát đã dừng.",
        }.get(view.status, view.status)
        if view.status == "error" and view.detail:
            status_text += f" {view.detail}"
        central_note = self._central_status_note()
        if central_note:
            status_text += f" {central_note}"
        if len(camera_fresh) == self.camera_count and all(camera_fresh) and scan_fresh:
            self._show_event(f"LIVE cameras={self.camera_count} lidar=1")
        elif view.status in {"error", "ended", "stopped"}:
            self._show_event(f"{view.status.upper()} {view.detail}".rstrip())
        elif (any(sample is not None and not fresh for sample, fresh in zip(view.cameras, camera_fresh))
              or (view.scan_at is not None and not scan_fresh)):
            self._show_event("STALE")
        else:
            self._show_event("CONNECTING")
        if self.link_status.text() != status_text:
            self.link_status.setText(status_text)

    def hideEvent(self, event):
        self._refresh_tof_overlay(False, force_off=True)
        if self.bird_eye is not None:
            # Hủy ảnh chờ và kết quả worker đang chạy; lần hiện sau phải lấy mẫu còn mới.
            self.bird_eye.clear()
            self._bev_sequences = None
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def closeEvent(self, event):
        if self.fsd_2d is not None:
            self.fsd_2d.close()
        self.timer.stop()
        self.stop_link()
        self._refresh_tof_overlay(False, force_off=True)
        if self.tof_source is not None:
            self.tof_source.close()
        if self._rig_calib_executor is not None:
            self._rig_calib_executor.shutdown(wait=False, cancel_futures=True)
        if self.calibration_dir is not None:
            self._calibration_executor.shutdown(wait=False, cancel_futures=True)
        if self.bird_eye is not None:
            self.bird_eye.shutdown()
        if self.fsd_beta is not None:
            self.fsd_beta.shutdown()
        super().closeEvent(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="", help="Địa chỉ IP của Raspberry Pi")
    parser.add_argument("--cameras", type=int, choices=(1, 4), default=4,
                        help="Số camera USB trong cửa sổ quan sát")
    parser.add_argument("--seconds", type=float, default=180.0, help="Thời lượng mỗi phiên quan sát")
    parser.add_argument("--log", type=Path, default=None, help="Tệp log sự kiện giao diện")
    parser.add_argument("--calibration-dir", type=Path, default=None,
                        help="Bật lưu ảnh bảng chuẩn vào thư mục chỉ định")
    parser.add_argument("--calibration-floor", action="store_true",
                        help="Lưu ảnh nguyên gốc của lần đặt bảng trên sàn để giải ngoại tham")
    parser.add_argument("--bird-eye", action="store_true", help="Mở tab nhìn từ trên khi khởi động")
    parser.add_argument("--lidar-dir", type=Path, default=None,
                        help="Thư mục lưu bản ghi LiDAR của nút Ghi LiDAR (mặc định runs/lidar_pi)")
    args = parser.parse_args(argv)
    if args.bird_eye and args.cameras != 4:
        parser.error("--bird-eye dùng với chế độ bốn camera")
    if args.calibration_floor and args.calibration_dir is None:
        parser.error("--calibration-floor cần --calibration-dir")

    app = QApplication([])
    app.setFont(QFont("Segoe UI", 10))
    window = RemoteSensorWindow(args.host, camera_count=args.cameras,
                                duration_s=args.seconds, log_path=args.log, calibration_dir=args.calibration_dir,
                                calibration_floor=args.calibration_floor, lidar_dir=args.lidar_dir)
    if args.bird_eye:
        window.tabs.setCurrentWidget(window.bird_eye)
    window.show()
    if args.host:
        QTimer.singleShot(0, window.connect_link)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
