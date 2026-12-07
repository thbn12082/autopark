"""Bản đồ LiDAR xem thử: kết nối, ghi vị trí và theo dõi trong một trang."""
from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from math import degrees
import queue
import threading
import time

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from autopark.application.lidar_capture import PlacementCapture
from autopark.application.lidar_mapping import (MAP_ROOT, RECORD_ROOT, PREVIEW_CONFIG, LivePreviewTracker, build_preview,
                                               open_preview, recordings_in, replay_preview)
from autopark.domain.sensors import LidarScan
from autopark.ui.car_connection import page_style, panel, set_tone
from autopark.ui.scan_view import ScanView
from autopark.ui import theme


CAPTURE_SECONDS = 15.0
SCAN_STALE_S = 0.75


def _note(text=""):
    label = QLabel(text)
    label.setObjectName("pageNote")
    label.setWordWrap(True)
    return label


def _set_text(label, text):
    if label.text() != text:
        label.setText(text)


def _compact_panel(title):
    box = panel(title)
    box.layout().setContentsMargins(12, 11, 12, 11)
    box.layout().setSpacing(6)
    return box


class LidarMappingPage(QWidget):
    """Dùng lại nguồn Quan sát xe; không mở LiDAR riêng và không phát lệnh lái."""

    def __init__(self, *, host="", settings=None, record_root: Path = RECORD_ROOT, build=build_preview,
                 capture_factory=PlacementCapture, tracker_factory=LivePreviewTracker, clock=time.monotonic):
        super().__init__()
        self.record_root, self.build = Path(record_root), build
        self.settings, self.capture_factory, self.tracker_factory = settings, capture_factory, tracker_factory
        self.clock = clock
        self.paths: list[Path] = []
        self.result = None
        self.live = None
        self.replay = None
        self.capture = None
        self._observer = None
        self._provider = None
        self._link = None
        self._link_fresh = False
        self._link_status = ""
        self._link_generation = None
        self._link_host = ""
        self._central_requested = False
        self._central_target = ""
        self._external_recording = False
        self._connection_error = ""
        self._capture_message = ""
        self._capture_tone = "muted"
        self._live_link = None
        self._live_generation = None
        self._worker = None
        self._finished = queue.SimpleQueue()
        self._pixmap = QPixmap()
        self._preview_scan: LidarScan | None = None
        self._selection_pending = False
        self.setObjectName("lidarMapping")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_style("lidarMapping") + f"""
QWidget#lidarMapping QWidget {{ font-family: {theme.SANS}; }}
QWidget#lidarMapping QPlainTextEdit {{ font-family: {theme.MONO}; }}
QWidget#lidarMapping QListWidget {{ background: #101b24; color: {theme.TEXT}; border: 1px solid {theme.BORDER_SOFT}; border-radius: 8px; padding: 3px; font-size: 12px; }}
QWidget#lidarMapping QListWidget::item {{ padding: 4px; }}
QWidget#lidarMapping QListWidget::item:selected {{ color: {theme.ACCENT}; background: #29463c; }}
QWidget#lidarMapping QPushButton#connectPrimary {{ background: {theme.ACCENT}; color: #10362d; border-color: {theme.ACCENT}; font-weight: 600; padding: 8px 12px; }}
QWidget#lidarMapping QPushButton#connectPrimary:hover {{ background: #b6ffe9; }}
QWidget#lidarMapping QPushButton#primary:disabled, QWidget#lidarMapping QPushButton#connectPrimary:disabled {{ background: #293e49; color: #6f8795; border-color: #293e49; }}
QWidget#lidarMapping QLabel#mapCanvas {{ background: #0b141d; border: 1px solid {theme.BORDER_SOFT}; border-radius: 10px; color: {theme.TEXT_DIM}; font-size: 15px; }}
QWidget#lidarMapping QLabel#mapHeadline {{ font-size: 15px; font-weight: 600; }}
QWidget#lidarMapping QProgressBar {{ background: #243745; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }}
QWidget#lidarMapping QProgressBar::chunk {{ background: {theme.ACCENT}; border-radius: 3px; }}
QWidget#lidarMapping QScrollArea {{ background: transparent; border: none; }}
QWidget#lidarMapping QScrollArea > QWidget > QWidget {{ background: {theme.BG}; }}
QWidget#lidarMapping QScrollBar:vertical {{ width: 7px; background: transparent; }}
QWidget#lidarMapping QScrollBar::handle:vertical {{ background: #3c5363; border-radius: 3px; min-height: 30px; }}
QWidget#lidarMapping QScrollBar::add-line:vertical, QWidget#lidarMapping QScrollBar::sub-line:vertical {{ height: 0; }}
""")
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 15, 20, 14)
        root.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("Bản đồ LiDAR")
        title.setObjectName("pageTitle")
        self.status = QLabel("Chưa có bản đồ")
        self.status.setObjectName("status")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.status)
        root.addLayout(head)
        hint = _note("C1 · Bản đồ tương đối để xem thử, không điều khiển xe và chưa dùng được để tự đỗ.")
        hint.setObjectName("pageHint")
        root.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.side = QScrollArea()
        self.side.setWidgetResizable(True)
        self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side.setMinimumWidth(260)
        self.side.setMaximumWidth(365)
        side_content = QWidget()
        side_content.setMinimumWidth(242)
        steps = QVBoxLayout(side_content)
        steps.setContentsMargins(0, 0, 5, 0)
        steps.setSpacing(8)
        self.side.setWidget(side_content)
        body.addWidget(self.side, 2)

        connect_box = _compact_panel("1 · KẾT NỐI C1")
        line = QHBoxLayout()
        line.setSpacing(6)
        self.host = QLineEdit(host or self._saved_host())
        self.host.setPlaceholderText("IP Raspberry Pi")
        self.connect_button = QPushButton("Kết nối")
        self.connect_button.setObjectName("connectPrimary")
        self.connect_button.clicked.connect(self.connect_pi)
        self.host.returnPressed.connect(self.connect_pi)
        line.addWidget(self.host, 1)
        line.addWidget(self.connect_button)
        connect_box.layout().addLayout(line)
        self.connection_note = _note("Dùng chung luồng Quan sát xe; bấm Kết nối xe để tự đồng bộ.")
        connect_box.layout().addWidget(self.connection_note)
        steps.addWidget(connect_box)

        files = _compact_panel("2 · GHI TỪNG VỊ TRÍ")
        files.layout().addWidget(_note("Ghi 3–4 chỗ đặt có vùng quét chồng lấp; chỉ di chuyển bằng tay giữa các lượt."))
        self.capture_button = QPushButton("Ghi vị trí 15 giây")
        self.capture_button.setObjectName("primary")
        self.capture_button.clicked.connect(self.toggle_capture)
        self.record_button = self.capture_button  # tên cũ, nay không chuyển tab
        files.layout().addWidget(self.capture_button)
        self.capture_progress = QProgressBar()
        self.capture_progress.setRange(0, 1000)
        self.capture_progress.setTextVisible(False)
        self.capture_progress.hide()
        files.layout().addWidget(self.capture_progress)
        self.capture_text = _note(self._capture_message)
        files.layout().addWidget(self.capture_text)
        self.files_note = _note("Chưa có vị trí nào.")
        files.layout().addWidget(self.files_note)
        self.list = QListWidget()
        self.list.setMinimumHeight(43)
        self.list.setMaximumHeight(83)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        files.layout().addWidget(self.list)
        self.remove_button = QPushButton("Bỏ vị trí chọn")
        self.remove_button.clicked.connect(self.remove_selected)
        files.layout().addWidget(self.remove_button)
        self.list.currentRowChanged.connect(self._buttons)
        steps.addWidget(files)

        build_box = _compact_panel("3 · DỰNG BẢN ĐỒ")
        self.build_note = _note("Lưới 4 cm · dựng nhanh và kiểm vòng giữ lại.")
        build_box.layout().addWidget(self.build_note)
        self.build_button = QPushButton("Dựng bản đồ")
        self.build_button.setObjectName("primary")
        self.build_button.clicked.connect(self.start_build)
        build_box.layout().addWidget(self.build_button)
        steps.addWidget(build_box)

        self.advanced_button = QPushButton("Nâng cao ▸")
        self.advanced_button.setCheckable(True)
        self.advanced_button.toggled.connect(self._toggle_advanced)
        steps.addWidget(self.advanced_button)
        self.advanced_contents = _compact_panel("TỆP VÀ CHI TIẾT")
        self.latest_button = QPushButton("Thêm bản ghi mới nhất")
        self.latest_button.clicked.connect(self.add_latest)
        self.add_button = QPushButton("Chọn tệp .npz…")
        self.add_button.clicked.connect(self.choose_files)
        self.open_button = QPushButton("Mở bản đồ đã lưu…")
        self.open_button.clicked.connect(self.choose_preview)
        self.replay_button = QPushButton("Phát lại để kiểm định vị…")
        self.replay_button.clicked.connect(self.choose_replay)
        for button in (self.latest_button, self.add_button, self.open_button, self.replay_button):
            self.advanced_contents.layout().addWidget(button)
        self.resolution = QComboBox()
        self.resolution.addItem("Lưới 4 cm · xem thử nhanh", 0.04)
        self.resolution.addItem("Lưới 2 cm · chi tiết", 0.02)
        self.resolution.addItem("Lưới 5 cm · gọn hơn", 0.05)
        self.resolution.currentIndexChanged.connect(self._resolution_changed)
        self.advanced_contents.layout().addWidget(self.resolution)
        self.advanced_contents.layout().addWidget(_note("Kiểm định vị trên 30% vòng giữ lại"))
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlainText("Chưa có kết quả. 30% vòng sau mỗi chỗ đặt được giữ riêng để kiểm độ lặp lại.")
        self.report.setMinimumHeight(150)
        self.report.setMaximumHeight(220)
        self.advanced_contents.layout().addWidget(self.report)
        self.output = _note("Gốc tại LiDAR ở chỗ đặt đầu tiên · ô chưa biết không coi là trống")
        self.output.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.advanced_contents.layout().addWidget(self.output)
        self.advanced_contents.hide()
        steps.addWidget(self.advanced_contents)
        steps.addStretch(1)

        map_box = panel("BẢN ĐỒ / LIDAR TRỰC TIẾP")
        map_box.layout().setContentsMargins(14, 12, 14, 12)
        map_box.layout().setSpacing(8)
        self.map_summary = _note("Ghi một hoặc nhiều vị trí rồi dựng bản đồ ở bước 3.")
        self.map_summary.setObjectName("mapHeadline")
        map_box.layout().addWidget(self.map_summary)
        self.preview = QLabel("Chờ vòng quét LiDAR mới\n\nGhi 3–4 vị trí có vùng quét chồng lấp để dựng bản đồ.")
        self.preview.setObjectName("mapCanvas")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumSize(240, 220)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        # Trước khi dựng bản đồ, xem ngay vòng C1 đang nhận từ Quan sát xe. Đây chỉ là
        # bản quét tương đối với cảm biến, không phải bản đồ tích lũy hay kết quả định vị.
        self.scan_preview_page = QWidget()
        scan_layout = QVBoxLayout(self.scan_preview_page)
        scan_layout.setContentsMargins(0, 0, 0, 0)
        scan_layout.setSpacing(4)
        self.scan_preview_title = _note("LiDAR trực tiếp — chưa phải bản đồ")
        self.scan_preview_title.setObjectName("mapHeadline")
        scan_layout.addWidget(self.scan_preview_title)
        self.scan_preview = ScanView(max_range=PREVIEW_CONFIG.max_range, front_up=True)
        self.scan_preview.setMinimumSize(240, 180)
        scan_layout.addWidget(self.scan_preview, 1)
        scan_layout.addWidget(_note("Chấm vàng: phản hồi C1 mới nhất · không xác nhận vùng trống hoặc vị trí xe."))
        self.preview_stack = QStackedWidget()
        self.preview_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview_stack.setMinimumSize(240, 220)
        self.preview_stack.addWidget(self.preview)
        self.preview_stack.addWidget(self.scan_preview_page)
        map_box.layout().addWidget(self.preview_stack, 1)
        self.map_legend = _note("Xanh lá: vùng đã thấy trống · đỏ: vật cản · xám: chưa biết, không coi là trống. Chấm xanh dương: chỗ đặt; xanh ngọc: C1 đang theo dõi.")
        map_box.layout().addWidget(self.map_legend)
        track = QHBoxLayout()
        track.setSpacing(10)
        track.addWidget(_note("4 · THEO DÕI C1\nĐưa xe về vị trí ghi đầu tiên rồi di chuyển bằng tay."), 1)
        self.live_button = QPushButton("Theo dõi C1 trực tiếp")
        self.live_button.clicked.connect(self.toggle_live)
        track.addWidget(self.live_button)
        map_box.layout().addLayout(track)
        self.live_text = _note("Cần bản đồ kiểm lặp đạt và luồng C1 mới.")
        map_box.layout().addWidget(self.live_text)
        body.addWidget(map_box, 5)
        root.addLayout(body, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)
        self._buttons()

    def _saved_host(self):
        if self.settings is None:
            return ""
        host = self.settings.value("ket_noi_xe/host", "")
        return host if isinstance(host, str) else ""

    def set_observation_provider(self, provider):
        """Shell cung cấp đúng trang Quan sát xe; không tự tạo RemoteSensorLink thứ hai."""
        self._provider = provider
        self._observer = None
        self._connection_error = ""
        self.refresh()

    def _get_observation(self):
        if self._observer is not None:
            return self._observer
        if self._provider is None:
            return None
        try:
            observer = self._provider()
            if not hasattr(observer, "mapping_connect"):
                raise RuntimeError("Không mở được nguồn Quan sát xe.")
            self._observer = observer
            return observer
        except Exception as exc:
            self._connection_error = str(exc) or type(exc).__name__
            return None

    def _now(self):
        clock = getattr(self._observer, "clock", None)
        return (clock if callable(clock) else self.clock)()

    def _refresh_connection(self):
        if self._observer is None and not self._connection_error and self._provider is not None:
            self._get_observation()
        self._link = getattr(self._observer, "link", None)
        self._link_host = str(getattr(self._observer, "link_host", "") or "")
        central = getattr(self._observer, "central_connection_requested", None)
        target = getattr(self._observer, "central_target_host", None)
        self._central_requested = callable(central) and central()
        self._central_target = (target() if self._central_requested and callable(target) else "")
        if self._central_requested:
            _set_text(self.host, self._central_target)
            self._connection_error = ""
        expected = getattr(self._observer, "connection_host", None)
        if (getattr(self._observer, "auto_connect", False) and callable(expected) and self._link is not None
                and self._link_host != expected()):
            # Observer đóng luồng theo timer riêng; map có thể chạy trước nó. Không giữ chỗ đặt đang ghi khi
            # người dùng đã chọn Pi khác hoặc ngắt kết nối trung tâm.
            self._link = None
            self._link_host = ""
        view = None
        error = self._connection_error
        if self._link is not None:
            try:
                view = self._link.snapshot()
            except Exception as exc:
                error = str(exc) or type(exc).__name__
        self._link_status = getattr(view, "status", "")
        self._link_generation = getattr(view, "stream_generation", None)
        scan_at = getattr(view, "scan_at", None)
        age = None if scan_at is None else self._now() - scan_at
        scan = getattr(view, "scan", None)
        self._link_fresh = bool(self._link_status == "live" and scan is not None
                                and getattr(getattr(scan, "stamp", None), "valid", False)
                                and age is not None and 0 <= age <= SCAN_STALE_S)
        self._preview_scan = scan if (self._link_fresh and isinstance(scan, LidarScan)
                                      and scan.angles_rad) else None
        self._external_recording = False
        if self._link is not None and self.capture is None:
            try:
                self._external_recording = self._link.lidar_recording_count() is not None
            except (AttributeError, OSError, RuntimeError):
                pass
        if self._link_status in ("connecting", "live") and self._link_host:
            _set_text(self.host, self._link_host)
        if self._link_fresh:
            seq = getattr(view, "scan_seq", None)
            message = "C1 đang nhận dữ liệu · dùng chung Quan sát xe" + (f" · vòng {seq}" if seq is not None else "")
            color = theme.OK
            if error:
                message += f" · {error}"
                color = theme.WARN
        elif self._link_status == "connecting":
            message, color = "Đang kết nối Pi… Chờ dữ liệu C1.", theme.WARN
        elif self._link_status == "live":
            message, color = "Đã kết nối Pi · đang chờ vòng quét C1 mới.", theme.WARN
        elif error or self._link_status == "error":
            message, color = f"Chưa kết nối được: {error or getattr(view, 'detail', '')}", theme.DANGER
        elif self._central_requested:
            message, color = ("Đang tự đồng bộ Camera/C1 từ tab Kết nối xe…" if self._central_target else
                              "Kết nối xe đang mô phỏng · không mở C1 thật."), theme.WARN
        elif self._link_status in ("ended", "stopped"):
            message, color = "Luồng đã dừng · bấm Kết nối để thử lại.", theme.WARN
        else:
            message, color = "Bấm Kết nối ở tab Kết nối xe để tự đồng bộ, hoặc nhập IP để chỉ xem bản đồ.", theme.TEXT_DIM
        _set_text(self.connection_note, message)
        self.connection_note.setStyleSheet(f"color: {color};")

    def connect_pi(self):
        if self._worker is not None or self.capture is not None or self.live is not None:
            return
        self._refresh_connection()
        if self._central_requested:
            self._buttons()
            return
        target = self.host.text().strip()
        if not target:
            self._connection_error = "Nhập IP Raspberry Pi trước."
        else:
            self._connection_error = ""
            observer = self._get_observation()
            if observer is None:
                self._connection_error = self._connection_error or "Không có nguồn Quan sát xe trong cửa sổ này."
            else:
                try:
                    link = observer.mapping_connect(target)
                    if link is None:
                        raise RuntimeError("Chưa mở được luồng Quan sát xe.")
                    if self.settings is not None:
                        self.settings.setValue("ket_noi_xe/host", target)
                except (OSError, RuntimeError, ValueError) as exc:
                    self._connection_error = str(exc) or type(exc).__name__
        self.refresh()

    def open_observation(self):
        """Lối tắt tương thích; quy trình chính không cần rời trang bản đồ."""
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("quan_sat_pi")

    def _toggle_advanced(self, shown):
        self.advanced_contents.setVisible(shown)
        self.advanced_button.setText("Nâng cao ▾" if shown else "Nâng cao ▸")

    def _resolution_changed(self):
        cm = round(float(self.resolution.currentData()) * 100)
        _set_text(self.build_note, f"Lưới {cm} cm · dựng và kiểm vòng giữ lại.")
        self._mark_selection_changed()
        self._buttons()

    def _buttons(self, *_):
        busy = self._worker is not None or self.live is not None or self.capture is not None
        connected = self._link_status in ("connecting", "live")
        self.host.setEnabled(not busy and not connected and not self._central_requested)
        self.connect_button.setEnabled(self._provider is not None and not busy and not connected
                                       and not self._central_requested)
        self.connect_button.setText("Đang nối…" if self._link_status == "connecting" else
                                    "Đã kết nối" if connected else
                                    "Kết nối xe" if self._central_requested else "Kết nối")
        self.capture_button.setEnabled(self.capture is not None or
                                       (not busy and self._link_fresh and not self._external_recording))
        self.capture_button.setText("Hủy ghi" if self.capture is not None else "Ghi vị trí 15 giây")
        theme.set_role(self.capture_button, "stop" if self.capture is not None else "primary")
        for button in (self.latest_button, self.add_button, self.open_button):
            button.setEnabled(not busy)
        self.remove_button.setEnabled(not busy and self.list.currentRow() >= 0)
        self.list.setEnabled(not busy)
        self.resolution.setEnabled(not busy)
        self.build_button.setEnabled(not busy and bool(self.paths))
        self.build_button.setText("Đang theo dõi C1" if self.live is not None else
                                  "Đang xử lý…" if self._worker is not None else "Dựng bản đồ")
        repeatable = bool(self.result and self.result.report.get("repeatable"))
        self.live_button.setEnabled(self.live is not None or
                                    (not busy and self._link_fresh and repeatable and not self._selection_pending))
        self.live_button.setText("Dừng theo dõi" if self.live is not None else "Theo dõi C1 trực tiếp")
        self.replay_button.setEnabled(not busy and repeatable)
        if self.capture is None:
            self.capture_progress.hide()
            message, tone = self._capture_message, self._capture_tone
            if not message:
                message = "Giữ xe đứng yên trong lúc ghi." if self._link_fresh else "Kết nối C1 trước để ghi vị trí."
            if self._external_recording:
                message, tone = "Đang có lượt ghi khác; dừng lượt đó trước.", "warn"
            self._show_capture_message(message, tone)

    def _show_capture_message(self, message, tone):
        _set_text(self.capture_text, message)
        color = {"ok": theme.OK, "warn": theme.WARN, "bad": theme.DANGER}.get(tone, theme.TEXT_DIM)
        self.capture_text.setStyleSheet(f"color: {color};")

    def toggle_capture(self):
        if self.capture is not None:
            self._cancel_capture()
            return
        self._refresh_connection()
        if self._worker is not None or self.live is not None or not self._link_fresh or self._external_recording:
            self._buttons()
            return
        try:
            self.capture = self.capture_factory(self._link, self.record_root,
                                                duration_s=CAPTURE_SECONDS, clock=self._now).start()
        except (OSError, RuntimeError, ValueError) as exc:
            self.capture = None
            self._capture_message = f"Không thể bắt đầu ghi: {exc}"
            self._capture_tone = "bad"
        self.refresh()

    def _show_capture(self, snap):
        if snap.state == "recording":
            remaining = max(0.0, float(snap.remaining_s))
            self.capture_progress.setValue(round(1000 * (1 - min(remaining / CAPTURE_SECONDS, 1))))
            self.capture_progress.show()
            self._show_capture_message(f"Đang ghi · còn {remaining:.1f} s · {snap.count} vòng\nGiữ xe đứng yên.", "warn")
            return
        self.capture = None
        self._external_recording = False
        if snap.state == "done" and snap.accepted and snap.path is not None:
            before = len(self.paths)
            self.add_paths([snap.path])
            if len(self.paths) > before:
                self._capture_message = f"Đã ghi vị trí {len(self.paths)} · {snap.count} vòng. Di chuyển xe bằng tay đến vị trí tiếp theo."
                self._capture_tone = "ok"
            else:
                self._capture_message = "Lượt ghi kết thúc nhưng không có tệp mới để thêm."
                self._capture_tone = "warn"
        else:
            self._capture_message = str(snap.message or "Lượt ghi không đủ điều kiện, không thêm vào bản đồ.")
            self._capture_tone = "warn" if snap.state == "cancelled" else "bad"
        self._buttons()

    def _cancel_capture(self):
        if self.capture is None:
            return
        try:
            snap = self.capture.cancel()
            self._capture_message = str(getattr(snap, "message", "") or "Đã hủy lượt ghi, không thêm vào bản đồ.")
            self._capture_tone = "warn"
        except (OSError, RuntimeError, ValueError) as exc:
            self._capture_message = f"Lỗi đóng lượt ghi: {exc}"
            self._capture_tone = "bad"
        finally:
            self.capture = None
        self._refresh_connection()
        self._buttons()

    def _poll_capture(self):
        if self.capture is None:
            return
        try:
            self._show_capture(self.capture.poll(self._link))
        except (OSError, RuntimeError, ValueError) as exc:
            self._cancel_capture()
            self._capture_message = f"Lỗi ghi vị trí: {exc}"
            self._capture_tone = "bad"

    def _mark_selection_changed(self):
        if self.result is not None:
            self._selection_pending = True
            _set_text(self.map_summary, "Danh sách hoặc lưới đã đổi · dựng lại trước khi theo dõi.")
            set_tone(self.status, "Cần dựng lại", "warn")

    def _redraw_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for k, path in enumerate(self.paths, 1):
            self.list.addItem(f"Vị trí {k} · {path.name}")
            self.list.item(self.list.count() - 1).setToolTip(str(path))
        if self.paths:
            self.list.setCurrentRow(len(self.paths) - 1)
        self.list.blockSignals(False)
        text = f"{len(self.paths)} vị trí · tự lưu theo thứ tự ghi" if self.paths else "Chưa có vị trí nào."
        if self.paths and len(self.paths) < 3:
            text += " · nên ghi thêm"
        _set_text(self.files_note, text)
        self._buttons()

    def add_paths(self, files):
        before = len(self.paths)
        for path in files:
            path = Path(path).resolve()
            if path.suffix.lower() == ".npz" and path.is_file() and path not in self.paths:
                self.paths.append(path)
        if len(self.paths) != before:
            self._mark_selection_changed()
        self._redraw_list()

    def add_latest(self):
        latest = next((p for p in recordings_in(self.record_root) if p.resolve() not in self.paths), None)
        if latest is None:
            _set_text(self.files_note, "Chưa có bản ghi mới. Ghi một vị trí trước.")
            return
        self.add_paths([latest])

    def choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn các bản ghi LiDAR đứng yên", str(self.record_root), "LiDAR (*.npz)")
        self.add_paths(files)

    def remove_selected(self):
        i = self.list.currentRow()
        if i >= 0 and self.capture is None and self.live is None and self._worker is None:
            self.paths.pop(i)
            self._mark_selection_changed()
            self._redraw_list()


    def start_build(self):
        if self._worker is not None or self.live is not None or self.capture is not None or not self.paths:
            return
        paths = tuple(self.paths)
        cfg = replace(PREVIEW_CONFIG, resolution=float(self.resolution.currentData()))
        self._pixmap = QPixmap()
        self.preview.setText("Đang dựng bản đồ…")
        _set_text(self.map_summary, "Đang xây lưới và kiểm các vòng quét giữ lại.")
        self.report.setPlainText("Đang giữ riêng 30% vòng quét để kiểm định vị.")
        self.result = None
        self.replay = None
        self._selection_pending = False
        set_tone(self.status, "Đang xử lý", "warn")

        def job():
            try:
                self._finished.put(("preview", self.build(paths, config=cfg), ""))
            except Exception as exc:
                self._finished.put(("preview", None, str(exc) or type(exc).__name__))

        self._worker = threading.Thread(target=job, daemon=True, name="autopark-lidar-map-preview")
        self._worker.start()
        self._refresh_scan_preview()
        self._buttons()

    def choose_preview(self):
        folder = QFileDialog.getExistingDirectory(self, "Mở thư mục preview đã lưu", str(MAP_ROOT))
        if folder:
            self.start_open(Path(folder))

    def start_open(self, folder):
        if self._worker is not None or self.live is not None or self.capture is not None:
            return
        set_tone(self.status, "Đang mở bản đồ", "warn")
        _set_text(self.map_summary, "Đang kiểm bản đồ đã lưu…")
        def job():
            try:
                self._finished.put(("preview", open_preview(folder), ""))
            except Exception as exc:
                self._finished.put(("preview", None, str(exc) or type(exc).__name__))
        self._worker = threading.Thread(target=job, daemon=True)
        self._worker.start()
        self._refresh_scan_preview()
        self._buttons()

    def choose_replay(self):
        file, _ = QFileDialog.getOpenFileName(self, "Chọn bản ghi LiDAR để phát lại", str(self.record_root), "LiDAR (*.npz)")
        if file:
            self.start_replay(Path(file))

    def start_replay(self, path):
        if self.result is None or self._worker is not None or self.live is not None or self.capture is not None:
            return
        preview = self.result
        set_tone(self.status, "Đang phát lại", "warn")
        _set_text(self.map_summary, "Đang phát lại bản ghi để kiểm định vị.")
        self.report.setPlainText("Kiểm định vị offline, không mở thiết bị. Nếu trùng file dựng map chỉ dùng vòng giữ lại.")
        def job():
            try:
                self._finished.put(("replay", replay_preview(preview, path), ""))
            except Exception as exc:
                self._finished.put(("replay", None, str(exc) or type(exc).__name__))
        self._worker = threading.Thread(target=job, daemon=True)
        self._worker.start()
        self._buttons()

    def refresh(self):
        self._refresh_connection()
        self._poll_capture()
        if self.live is not None:
            if (self._link is not self._live_link or self._link_generation != self._live_generation
                    or self._link_status not in ("live", "connecting")):
                self._stop_live("Luồng C1 đã đổi hoặc dừng. Kết nối lại rồi bấm Theo dõi.")
            elif not self._link_fresh:
                _set_text(self.live_text, "Dữ liệu C1 cũ; tạm ẩn vị trí.")
                self.live_text.setStyleSheet(f"color: {theme.WARN};")
                self._fit_image()
            else:
                view = self.live.snapshot()
                if view.pose is None:
                    _set_text(self.live_text, f"{view.status} · {view.reason or 'không có vị trí hợp lệ'}")
                    self.live_text.setStyleSheet(f"color: {theme.WARN};")
                else:
                    x, y, yaw = view.pose
                    _set_text(self.live_text, f"C1 tương đối · x={x:.3f} m · y={y:.3f} m · hướng={degrees(yaw):.1f}° · "
                                             f"khớp {view.matched:.0%} · tuổi {view.age_s*1000:.0f} ms")
                    self.live_text.setStyleSheet(f"color: {theme.OK};")
                self._fit_image()
        if self._worker is not None:
            try:
                kind, result, error = self._finished.get_nowait()
            except queue.Empty:
                pass
            else:
                self._worker = None
                self._finish_worker(kind, result, error)
        self._refresh_scan_preview()
        self._buttons()

    def _refresh_scan_preview(self):
        """Tự đọc bản quét còn mới; không tự ghi, dựng bản đồ hoặc mở thêm luồng."""
        show_scan = (self.result is None and self._worker is None and self._pixmap.isNull()
                     and self._preview_scan is not None)
        if show_scan:
            if self.scan_preview.scan is not self._preview_scan:
                self.scan_preview.set_scan(self._preview_scan)
        elif self.scan_preview.scan is not None:
            self.scan_preview.set_scan(None, stale=True)
        target = self.scan_preview_page if show_scan else self.preview
        if self.preview_stack.currentWidget() is not target:
            self.preview_stack.setCurrentWidget(target)
            self.map_legend.setVisible(not show_scan)
            if not show_scan:
                self._fit_image()

    def _finish_worker(self, kind, result, error):
        if error:
            set_tone(self.status, "Không xử lý được", "bad")
            self.report.setPlainText(error + ("\nBản đồ cũ đã mở vẫn được giữ nguyên." if self.result is not None else ""))
            _set_text(self.map_summary, "Không xử lý được · xem chi tiết trong Nâng cao.")
            if self.result is None:
                self.preview.setText("Chưa có bản đồ")
            return
        if kind == "replay":
            self.replay = result
            r = result.report
            quality = r["tracking_after_lock_fraction"]
            set_tone(self.status, "Kết quả phát lại", "ok" if quality is not None and quality >= 0.8 else "warn")
            _set_text(self.map_summary, f"Phát lại · {r['accepted']}/{r['tested']} vị trí hợp lệ.")
            self.report.setPlainText("\n".join([
                "Kiểm trên phần giữ lại" if r["kind"] == "heldout_only" else "Kiểm trên bản ghi độc lập",
                f"Vị trí hợp lệ: {r['accepted']}/{r['tested']} ({r['accepted_fraction']:.1%})",
                f"Xác nhận ban đầu: {r['initial_confirmation_scans']} vòng chưa công bố vị trí",
                (f"Vị trí hợp lệ sau xác nhận: {r['tracking_after_lock_fraction']:.1%}"
                 if r["tracking_after_lock_fraction"] is not None else "Chưa xác nhận được vị trí"),
                f"Số lần bắt lại vị trí: {r['reacquisitions']}", f"Thời gian tính p95: {r['p95_compute_ms']:.1f} ms",
                "", *[f"{k}: {v}" for k, v in r["statuses"].items()], "", r["note"]]))
            self._pixmap = QPixmap(str(result.image))
            self._fit_image()
            self.output.setText(f"{result.out}\nVệt vàng: vòng định vị hợp lệ, không nối qua đoạn mất khớp")
            return
        self.result = result
        self.replay = None
        self._selection_pending = False
        if not self.paths:
            self.files_note.setText("Đã mở bản đồ lưu. Thêm bản ghi nếu muốn dựng bản đồ mới.")
        r = result.report
        set_tone(self.status, "Bản đồ xem thử" if r["map_ok"] else "Không ghép được", "ok" if r["repeatable"] else "warn")
        summary = (f"{len(r['placements'])} vị trí · kiểm lặp lại đạt. Sẵn sàng theo dõi C1 tương đối."
                   if r["repeatable"] else
                   "Kiểm lặp lại chưa đạt · ghi lại vị trí hoặc thêm chỗ đặt chồng lấp."
                   if r["map_ok"] else "Không ghép được bản đồ · xem chi tiết trong Nâng cao.")
        _set_text(self.map_summary, summary)
        _set_text(self.live_text, "Đưa xe về vị trí ghi đầu tiên rồi bấm Theo dõi." if r["repeatable"] else
                  "Chỉ theo dõi khi kiểm lặp lại đạt.")
        self.live_text.setStyleSheet(f"color: {theme.TEXT_DIM};")
        lines = ["Kiểm tra lặp lại đạt" if r["repeatable"] else "Kiểm tra lặp lại CHƯA đạt",
                 "Không phải độ chính xác tuyệt đối; không dùng để chạy thật.", ""]
        for i, p in enumerate(r["placements"], 1):
            lines.append(f"Chỗ {i}: {p['train_scans']} vòng dựng / {p['holdout_scans']} vòng giữ lại, "
                         f"{p['valid_beam_fraction']:.0%} tia hợp lệ")
            pose = p["relative_pose"]
            if pose is not None:
                lines.append(f"  LiDAR tương đối x={pose[0]:.3f} m, y={pose[1]:.3f} m, hướng={degrees(pose[2]):.1f}°")
            h = p["holdout"]
            if h:
                text = f"  Khớp: {h['ok']}/{h['tested']} vòng"
                if h["max_deviation_m"] is not None:
                    text += f" · tản tối đa {100*h['max_deviation_m']:.1f} cm / {h['max_deviation_deg']:.2f}°"
                lines.append(text)
        lines += ["", *r["reasons"], *r["warnings"]]
        self.report.setPlainText("\n".join(lines))
        self.output.setText(f"{result.out}\nGốc tương đối · session_ready=False")
        if result.image is not None:
            self._pixmap = QPixmap(str(result.image))
            self._fit_image()
        else:
            self._pixmap = QPixmap()
            self.preview.setText("Không có bản đồ hợp lệ")

    def _stop_live(self, message):
        tracker, self.live = self.live, None
        self._live_link = None
        self._live_generation = None
        if tracker is not None:
            tracker.stop()
        _set_text(self.live_text, message)
        self.live_text.setStyleSheet(f"color: {theme.TEXT_DIM};")
        self._fit_image()
        self._buttons()

    def toggle_live(self):
        if self.live is not None:
            self._stop_live("Đã dừng theo dõi C1.")
            return
        self._refresh_connection()
        if (self.result is None or not self.result.report.get("repeatable") or self._selection_pending
                or not self._link_fresh or self._worker is not None or self.capture is not None):
            self._buttons()
            return
        try:
            self.live = self.tracker_factory(self.result).start()
            self._live_link = self._link
            self._live_generation = self._link_generation
            if self.result.image is not None:
                self._pixmap = QPixmap(str(self.result.image))
            _set_text(self.live_text, "Chờ xác nhận vị trí từ C1…")
            self.live_text.setStyleSheet(f"color: {theme.WARN};")
            self._fit_image()
        except Exception as exc:
            self.live = None
            self._live_link = None
            self._live_generation = None
            _set_text(self.live_text, str(exc) or type(exc).__name__)
        self._buttons()

    def _fit_image(self):
        if not self._pixmap.isNull():
            pix = self._pixmap
            s = (self.live.snapshot() if self.live is not None and self._link_fresh
                 and self._live_link is self._link
                 and self._link_generation == self._live_generation else None)
            if s is not None and s.pose is not None and self.result is not None:
                import math
                grid = self.result.map_result.grid
                x, y, yaw = s.pose
                scale = max(1, int(600 / max(self.result.map_result.states.shape)))
                def point(a, b):
                    return QPointF((grid.y_max - b) / grid.resolution * scale, (grid.x_max - a) / grid.resolution * scale)
                pix = QPixmap(self._pixmap)
                painter = QPainter(pix)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(theme.ACCENT), 3))
                center = point(x, y)
                painter.drawLine(center, point(x + 0.22 * math.cos(yaw), y + 0.22 * math.sin(yaw)))
                painter.setBrush(QColor(theme.ACCENT))
                painter.drawEllipse(center, 5, 5)
                painter.end()
            self.preview.setPixmap(pix.scaled(self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_image()

    def closeEvent(self, event):
        self.timer.stop()
        if self.capture is not None:
            self._cancel_capture()
        if self.live is not None:
            self._stop_live("Đã dừng theo dõi C1.")
        event.accept()
