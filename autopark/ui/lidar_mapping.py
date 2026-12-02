"""Bản đồ LiDAR: dựng và kiểm định vị offline từ những chỗ đặt C1 đứng yên."""
from __future__ import annotations

from pathlib import Path
from dataclasses import replace
import queue
import threading

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from autopark.application.lidar_mapping import (MAP_ROOT, RECORD_ROOT, PREVIEW_CONFIG, LivePreviewTracker, build_preview,
                                               open_preview, recordings_in, replay_preview)
from autopark.ui.car_connection import page_style, panel, set_tone
from autopark.ui import theme


class LidarMappingPage(QWidget):
    """Không mở cổng LiDAR; dùng file từ Quan sát Pi, không đổi chốt chạy thật."""

    def __init__(self, *, record_root: Path = RECORD_ROOT, build=build_preview):
        super().__init__()
        self.record_root, self.build = Path(record_root), build
        self.paths: list[Path] = []
        self.result = None
        self.live = None
        self.replay = None
        self._worker = None
        self._finished = queue.SimpleQueue()
        self._pixmap = QPixmap()
        self.setObjectName("lidarMapping")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_style("lidarMapping"))
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Bản đồ LiDAR")
        title.setObjectName("pageTitle")
        self.status = QLabel("Chưa có bản đồ")
        self.status.setObjectName("status")
        head.addWidget(title)
        head.addWidget(self.status)
        head.addStretch(1)
        root.addLayout(head)
        hint = QLabel("Bản đồ xem thử từ C1 · không điều khiển xe · không dùng để tự chạy khi chưa có mốc neo và hiệu chuẩn")
        hint.setObjectName("pageHint")
        hint.setWordWrap(True)
        root.addWidget(hint)
        body = QHBoxLayout()
        left = QVBoxLayout()
        files = panel("CHỖ ĐẶT C1 (ĐỨNG YÊN)")
        note = QLabel("Ghi từng vị trí trong Quan sát Pi: giữ xe đứng yên 10–15 giây rồi dừng ghi. "
                      "Di chuyển bằng tay giữa các vị trí; cần vùng quét chồng lấp.")
        note.setWordWrap(True)
        note.setObjectName("pageNote")
        files.layout().addWidget(note)
        self.list = QListWidget()
        self.list.setMinimumHeight(120)
        files.layout().addWidget(self.list)
        self.latest_button = QPushButton("Thêm bản ghi mới nhất")
        self.latest_button.clicked.connect(self.add_latest)
        self.add_button = QPushButton("Chọn tệp .npz…")
        self.add_button.clicked.connect(self.choose_files)
        self.remove_button = QPushButton("Bỏ chọn")
        self.remove_button.clicked.connect(self.remove_selected)
        self.record_button = QPushButton("Mở Quan sát Pi")
        self.record_button.clicked.connect(self.open_observation)
        for button in (self.latest_button, self.add_button, self.remove_button, self.record_button):
            files.layout().addWidget(button)
        self.open_button = QPushButton("Mở bản đồ đã lưu…")
        self.open_button.clicked.connect(self.choose_preview)
        files.layout().addWidget(self.open_button)
        self.resolution = QComboBox()
        self.resolution.addItem("Lưới 4 cm · xem thử nhanh", 0.04)
        self.resolution.addItem("Lưới 2 cm · chi tiết", 0.02)
        self.resolution.addItem("Lưới 5 cm · gọn hơn", 0.05)
        files.layout().addWidget(self.resolution)
        self.build_button = QPushButton("Dựng bản đồ xem thử")
        self.build_button.setObjectName("primary")
        self.build_button.clicked.connect(self.start_build)
        files.layout().addWidget(self.build_button)
        self.files_note = QLabel("Chưa chọn bản ghi.")
        self.files_note.setObjectName("pageNote")
        self.files_note.setWordWrap(True)
        files.layout().addWidget(self.files_note)
        left.addWidget(files)
        report_box = panel("KIỂM ĐỊNH VỊ TRÊN VÒNG GIỮ LẠI")
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlainText("Chưa có kết quả. 30% vòng sau mỗi chỗ đặt được giữ riêng để kiểm độ lặp lại.")
        self.report.setMinimumHeight(150)
        report_box.layout().addWidget(self.report)
        left.addWidget(report_box, 1)
        body.addLayout(left, 2)
        map_box = panel("BẢN ĐỒ TƯƠNG ĐỐI")
        self.preview = QLabel("Chọn bản ghi để xem bản đồ.")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(320, 290)
        self.preview.setStyleSheet(f"color: {theme.TEXT_DIM};")
        map_box.layout().addWidget(self.preview, 1)
        self.live_button = QPushButton("Theo dõi C1 trực tiếp")
        self.live_button.setEnabled(False)
        self.live_button.clicked.connect(self.toggle_live)
        map_box.layout().addWidget(self.live_button)
        self.replay_button = QPushButton("Phát lại bản ghi để kiểm định vị…")
        self.replay_button.clicked.connect(self.choose_replay)
        map_box.layout().addWidget(self.replay_button)
        self.live_text = QLabel("Đặt C1 tại chỗ ghi đầu tiên để bắt đầu khớp tương đối.")
        self.live_text.setObjectName("pageNote")
        self.live_text.setWordWrap(True)
        map_box.layout().addWidget(self.live_text)
        self.output = QLabel("Gốc tại LiDAR ở chỗ đặt đầu tiên · ô chưa biết không coi là trống")
        self.output.setWordWrap(True)
        self.output.setObjectName("pageNote")
        self.output.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        map_box.layout().addWidget(self.output)
        body.addWidget(map_box, 3)
        root.addLayout(body, 1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)
        self._buttons()

    def open_observation(self):
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("quan_sat_pi")

    def _buttons(self):
        busy = self._worker is not None or self.live is not None
        for button in (self.latest_button, self.add_button, self.remove_button, self.open_button):
            button.setEnabled(not busy)
        self.resolution.setEnabled(not busy)
        self.build_button.setEnabled(not busy and bool(self.paths))
        self.build_button.setText("Đang theo dõi C1" if self.live is not None else
                                  "Đang dựng và kiểm…" if self._worker is not None else "Dựng bản đồ xem thử")
        self.live_button.setEnabled(self._worker is None and (self.live is not None or
                                        bool(self.result and self.result.report["repeatable"])))
        self.live_button.setText("Dừng theo dõi" if self.live is not None else "Theo dõi C1 trực tiếp")
        self.replay_button.setEnabled(not busy and bool(self.result and self.result.report["repeatable"]))

    def add_paths(self, files):
        for path in files:
            path = Path(path).resolve()
            if path.suffix.lower() == ".npz" and path.is_file() and path not in self.paths:
                self.paths.append(path)
                self.list.addItem(f"{len(self.paths)} · {path.name}")
                self.list.item(self.list.count() - 1).setToolTip(str(path))
        self.files_note.setText(f"{len(self.paths)} chỗ đặt, dùng thứ tự trong danh sách." if self.paths else "Chưa chọn bản ghi.")
        self._buttons()

    def add_latest(self):
        latest = next((p for p in recordings_in(self.record_root) if p.resolve() not in self.paths), None)
        if latest is None:
            self.files_note.setText("Không tìm thấy bản ghi mới trong runs/lidar_pi; ghi một lượt trong Quan sát Pi trước.")
            return
        self.add_paths([latest])

    def choose_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn các bản ghi LiDAR đứng yên", str(self.record_root), "LiDAR (*.npz)")
        self.add_paths(files)

    def remove_selected(self):
        i = self.list.currentRow()
        if i >= 0:
            self.paths.pop(i)
            self.list.clear()
            for k, path in enumerate(self.paths, 1):
                self.list.addItem(f"{k} · {path.name}")
                self.list.item(self.list.count() - 1).setToolTip(str(path))
            self.files_note.setText(f"{len(self.paths)} chỗ đặt · không xóa tệp gốc")
        self._buttons()

    def start_build(self):
        if self._worker is not None or self.live is not None or not self.paths:
            return
        paths = tuple(self.paths)
        cfg = replace(PREVIEW_CONFIG, resolution=float(self.resolution.currentData()))
        self._pixmap = QPixmap()
        self.preview.setText("Đang xây lưới và khớp các chỗ đặt…")
        self.report.setPlainText("Đang giữ riêng 30% vòng quét để kiểm định vị.")
        self.result = None
        self.replay = None
        set_tone(self.status, "Đang xử lý", "warn")

        def job():
            try:
                self._finished.put(("preview", self.build(paths, config=cfg), ""))
            except Exception as exc:
                self._finished.put(("preview", None, str(exc) or type(exc).__name__))

        self._worker = threading.Thread(target=job, daemon=True, name="autopark-lidar-map-preview")
        self._worker.start()
        self._buttons()

    def choose_preview(self):
        folder = QFileDialog.getExistingDirectory(self, "Mở thư mục preview đã lưu", str(MAP_ROOT))
        if folder:
            self.start_open(Path(folder))

    def start_open(self, folder):
        if self._worker is not None or self.live is not None:
            return
        set_tone(self.status, "Đang mở bản đồ", "warn")
        def job():
            try:
                self._finished.put(("preview", open_preview(folder), ""))
            except Exception as exc:
                self._finished.put(("preview", None, str(exc) or type(exc).__name__))
        self._worker = threading.Thread(target=job, daemon=True)
        self._worker.start()
        self._buttons()

    def choose_replay(self):
        file, _ = QFileDialog.getOpenFileName(self, "Chọn bản ghi LiDAR để phát lại", str(self.record_root), "LiDAR (*.npz)")
        if file:
            self.start_replay(Path(file))

    def start_replay(self, path):
        if self.result is None or self._worker is not None or self.live is not None:
            return
        preview = self.result
        set_tone(self.status, "Đang phát lại", "warn")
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
        if self.live is not None:
            s = self.live.snapshot()
            if s.pose is None:
                self.live_text.setText(f"{s.status} · {s.reason or 'không có vị trí hợp lệ'}")
                self.live_text.setStyleSheet(f"color: {theme.WARN};")
            else:
                from math import degrees
                x, y, yaw = s.pose
                self.live_text.setText(f"C1 tương đối · x={x:.3f} m · y={y:.3f} m · hướng={degrees(yaw):.1f}° · "
                                       f"khớp {s.matched:.0%} · tuổi {s.age_s*1000:.0f} ms")
                self.live_text.setStyleSheet(f"color: {theme.OK};")
            self._fit_image()
        if self._worker is None:
            return
        try:
            kind, result, error = self._finished.get_nowait()
        except queue.Empty:
            return
        self._worker = None
        self._buttons()
        if error:
            set_tone(self.status, "Không xử lý được", "bad")
            self.report.setPlainText(error + ("\nBản đồ cũ đã mở vẫn được giữ nguyên." if self.result is not None else ""))
            if self.result is None:
                self.preview.setText("Chưa có bản đồ")
            return
        if kind == "replay":
            self.replay = result
            r = result.report
            quality = r["tracking_after_lock_fraction"]
            set_tone(self.status, "Kết quả phát lại", "ok" if quality is not None and quality >= 0.8 else "warn")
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
        self._buttons()
        if not self.paths:
            self.files_note.setText("Đã mở bản đồ lưu. Thêm bản ghi nếu muốn dựng bản đồ mới.")
        r = result.report
        set_tone(self.status, "Bản đồ xem thử" if r["map_ok"] else "Không ghép được", "ok" if r["repeatable"] else "warn")
        lines = ["Kiểm tra lặp lại đạt" if r["repeatable"] else "Kiểm tra lặp lại CHƯA đạt",
                 "Không phải độ chính xác tuyệt đối; không dùng để chạy thật.", ""]
        for i, p in enumerate(r["placements"], 1):
            lines.append(f"Chỗ {i}: {p['train_scans']} vòng dựng / {p['holdout_scans']} vòng giữ lại, "
                         f"{p['valid_beam_fraction']:.0%} tia hợp lệ")
            pose = p["relative_pose"]
            if pose is not None:
                from math import degrees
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
            self.preview.setText("Không có bản đồ hợp lệ")

    def toggle_live(self):
        if self.live is not None:
            self.live.stop()
            self.live = None
            self.live_text.setText("Đã dừng theo dõi C1.")
            self._fit_image()
            self._buttons()
            return
        if self.result is None:
            return
        try:
            self.live = LivePreviewTracker(self.result).start()
            if self.result.image is not None:
                self._pixmap = QPixmap(str(self.result.image))
            self.live_text.setText("Chờ dữ liệu từ Quan sát Pi…")
        except Exception as exc:
            self.live_text.setText(str(exc))
        self._buttons()

    def _fit_image(self):
        if not self._pixmap.isNull():
            pix = self._pixmap
            s = self.live.snapshot() if self.live is not None else None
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
        if self.live is not None:
            self.live.stop()
            self.live = None
        event.accept()
