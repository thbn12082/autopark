"""Trang chỉ đọc dữ liệu sáu cảm biến ESP32, không bật lái."""
from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from autopark.application.sensor_monitor import (SENSOR_KEYS, SENSOR_NAMES, STALE_S, SensorMonitor,
                                                  configured_speed_source, load_readiness)
from autopark.transport.vehicle_io import (SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL,
                                           SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)
from autopark.ui import theme
from autopark.ui.car_connection import CarConnection, page_style, panel, set_tone


def text_value(value, unit=""):
    if value is None:
        return "—"
    return f"{value:.1f}{' ' + unit if unit else ''}"


class SensorMonitorPage(QWidget):
    """Không dùng Connector của Lái tay (Connector tự ARM). Mỗi lần đo là một cổng riêng, độc quyền."""

    def __init__(self, connection: CarConnection, host: str = "", *, settings: QSettings | None = None,
                 monitor_factory=SensorMonitor):
        super().__init__()
        self.connection, self.settings, self.monitor_factory = connection, settings, monitor_factory
        self.monitor = None
        self.selected_speed_source = configured_speed_source()
        self._shown_speed_source = self.selected_speed_source
        self.readiness = load_readiness()
        self.setObjectName("sensorMonitor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_style("sensorMonitor"))
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("Cảm biến ESP32")
        title.setObjectName("pageTitle")
        self.status = QLabel("Chưa bắt đầu")
        self.status.setObjectName("status")
        head.addWidget(title)
        head.addWidget(self.status)
        head.addStretch(1)
        root.addLayout(head)
        hint = QLabel("Kiểm tra tại chỗ qua Pi · không ARM · không gửi lệnh ga/lái · không thay firmware")
        hint.setObjectName("pageHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        link = panel("KẾT NỐI CHỈ ĐỌC")
        line = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem("Firmware kiểm tra (ASCII)", "diag")
        self.mode.addItem("Firmware AutoPark chính", "main")
        self.mode.addItem("Mô phỏng (không cần xe)", "sim")
        self.host = QLineEdit(host or self._saved_host())
        self.host.setPlaceholderText("IP Raspberry Pi")
        self.start_button = QPushButton("Bắt đầu đo")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.toggle)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        line.addWidget(self.mode)
        line.addWidget(self.host, 1)
        line.addWidget(self.start_button)
        link.layout().addLayout(line)
        self.link_text = QLabel("Nhập IP Pi rồi bấm Bắt đầu đo.")
        self.link_text.setObjectName("pageNote")
        self.link_text.setWordWrap(True)
        link.layout().addWidget(self.link_text)
        root.addWidget(link)

        summary = panel("CHẤT LƯỢNG LIÊN KẾT")
        sg = QGridLayout()
        self.metrics = {}
        for i, (key, label) in enumerate((("total", "Bản ghi"), ("rate", "Tần số bản ghi"), ("age", "Tuổi dữ liệu"),
                                         ("gap", "Khoảng hở lớn nhất"), ("lost", "Mất / lỗi / reset"), ("imu", "Sự kiện IMU"))):
            k = QLabel(label)
            k.setObjectName("teleKey")
            value = QLabel("—")
            value.setObjectName("teleValue")
            sg.addWidget(k, 0, i)
            sg.addWidget(value, 1, i)
            sg.setColumnStretch(i, 1)
            self.metrics[key] = value
        summary.layout().addLayout(sg)
        root.addWidget(summary)

        data = panel("6 CẢM BIẾN · THỐNG KÊ 120 GIÂY GẦN NHẤT")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        for col, name in enumerate(("Cảm biến", "Số đo mới", "Hợp lệ", "Khoảng / σ", "Trạng thái lắp đặt")):
            h = QLabel(name)
            h.setObjectName("section")
            grid.addWidget(h, 0, col)
        self.rows = {}
        self.names = {}
        for i, key in enumerate(SENSOR_KEYS, 1):
            name = QLabel(SENSOR_NAMES[key])
            self.names[key] = name
            value, valid, stats, ready = (QLabel("—") for _ in range(4))
            for label in (value, valid, stats):
                label.setObjectName("teleValue")
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            ready.setWordWrap(True)
            ready.setObjectName("pageNote")
            for col, label in enumerate((name, value, valid, stats, ready)):
                grid.addWidget(label, i, col)
            self.rows[key] = (value, valid, stats, ready)
        grid.setColumnStretch(4, 3)
        grid.setColumnStretch(3, 1)
        data.layout().addLayout(grid)
        root.addWidget(data)
        self.notice = QLabel("Chưa đủ điều kiện tự chạy. Có dữ liệu không đồng nghĩa cảm biến đã gá và hiệu chuẩn.")
        self.notice.setObjectName("pageNote")
        self.notice.setWordWrap(True)
        root.addWidget(self.notice)
        root.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)
        if self.settings is not None:
            saved = self.settings.value("sensor_monitor/mode", "diag")
            self.mode.setCurrentIndex(max(0, self.mode.findData(saved)))
        self.refresh()

    def _saved_host(self):
        if self.settings is None:
            return ""
        value = self.settings.value("ket_noi_xe/host", "")
        return value if isinstance(value, str) else ""

    def _mode_changed(self):
        self.host.setEnabled(self.mode.currentData() != "sim")
        self.refresh()

    def toggle(self):
        if self.monitor is not None and self.monitor.running:
            self.monitor.stop()
            self.start_button.setEnabled(False)
            return
        mode = self.mode.currentData()
        host = self.host.text().strip()
        if self.connection.connected or self.connection.connecting:
            self.link_text.setText("Ngắt kết nối điều khiển xe trước khi mở cổng giám sát.")
            set_tone(self.status, "Cổng đang dùng", "warn")
            return
        if mode != "sim" and not host:
            self.link_text.setText("Chưa nhập IP Raspberry Pi.")
            return
        if self.settings is not None and mode != "sim":
            self.settings.setValue("ket_noi_xe/host", host)
        if self.settings is not None:
            self.settings.setValue("sensor_monitor/mode", mode)
        self.selected_speed_source = configured_speed_source()
        self._shown_speed_source = None  # tải hồ sơ lại theo nguồn mà HELLO/ASCII thực sự nhận diện
        self.connection.sensor_monitor_active = True
        try:
            self.monitor = self.monitor_factory(host, mode).start()
        except Exception as exc:
            self.connection.sensor_monitor_active = False
            self.link_text.setText(str(exc))
            return
        self.refresh()

    def refresh(self):
        m = self.monitor
        active = m is not None and m.running
        self.connection.sensor_monitor_active = active
        self.mode.setEnabled(not active)
        self.host.setEnabled(not active and self.mode.currentData() != "sim")
        stopping = bool(active and m.stopping)
        self.start_button.setEnabled(not stopping)
        self.start_button.setText("Đang dừng…" if stopping else "Dừng đo" if active else "Bắt đầu đo")
        mode = m.mode if m is not None else self.mode.currentData()
        snapshot = m.snapshot() if m is not None else None
        speed_source = (SPEED_SOURCE_MT6701 if mode == "diag" else SPEED_SOURCE_SIMULATED if mode == "sim" else
                        getattr(snapshot, "speed_source", SPEED_SOURCE_UNKNOWN) if snapshot is not None else
                        self.selected_speed_source)
        if speed_source != self._shown_speed_source:
            self._shown_speed_source = speed_source
            self.readiness = load_readiness(speed_source=speed_source)
        self.names[SPEED_SOURCE_MT6701].setText(SENSOR_NAMES[speed_source])
        max_age = STALE_S if mode == "diag" else 0.5
        live = bool(active and snapshot and snapshot.age is not None and snapshot.age <= max_age and not snapshot.error)
        if snapshot is not None:
            s = snapshot
            tone = "ok" if live else "bad" if s.error or (active and s.age is not None and s.age > max_age) else "warn"
            set_tone(self.status, "Đang nhận dữ liệu" if live else ("Dữ liệu quá hạn" if active and s.age is not None else s.state), tone)
            if s.error:
                self.link_text.setText(s.error)
            else:
                self.link_text.setText(f"{s.connected_port or 'Đang mở SSH'} · {s.board} · {s.state}")
            self.metrics["total"].setText(str(s.total))
            self.metrics["rate"].setText(f"{s.rate:.1f} Hz")
            self.metrics["age"].setText(text_value(None if s.age is None else s.age * 1000, "ms"))
            self.metrics["gap"].setText(text_value(s.max_gap * 1000, "ms"))
            self.metrics["lost"].setText(f"{s.missed} / {s.malformed} / {s.resets}")
            self.metrics["imu"].setText(text_value(s.imu_rate, "Hz") if mode == "diag" else "—")
        for i, key in enumerate(SENSOR_KEYS):
            value, valid, stats, ready = self.rows[key]
            r = self.readiness[speed_source if key == SPEED_SOURCE_MT6701 else key]
            mismatch = key == SPEED_SOURCE_MT6701 and speed_source != self.selected_speed_source and mode != "sim"
            ready.setText("Mô phỏng — không phải cảm biến thật" if mode == "sim" else
                          "CHƯA · Nguồn đo không khớp hồ sơ " + SENSOR_NAMES[self.selected_speed_source] if mismatch else
                          "Đã nghiệm thu" if r.ready else "CHƯA · " + r.reason)
            ready.setStyleSheet(f"color: {theme.OK if (r.ready and not mismatch) or mode == 'sim' else theme.WARN};")
            if snapshot is None:
                continue
            sensor = snapshot.sensors[i]
            reading = sensor.reading
            if live:
                value_text = text_value(reading.value, reading.unit)
                if key.startswith("tof_") and mode == "main":
                    label = ("Mất phản hồi" if reading.health is False else
                             "Phản hồi tốt" if reading.health is True and reading.valid else
                             "Ngoài tầm / chưa rõ" if reading.health is True else "Health chưa biết (fw cũ)")
                    value_text += "\n" + label
                elif not reading.valid:
                    value_text += "\nKhông hợp lệ"
                value.setText(value_text)
            else:
                value.setText("—")
            value.setToolTip(reading.detail)
            value.setStyleSheet(f"color: {theme.OK if live and reading.valid else theme.WARN};")
            age_text = "Chưa có mẫu" if sensor.age is None else f"{sensor.age * 1000:.0f} ms trước"
            valid.setText((f"{sensor.valid}/{sensor.count} ({100 * sensor.valid / sensor.count:.0f}%)\n"
                           f"{age_text}") if sensor.count else "—")
            if sensor.minimum is not None:
                stats.setText(f"{sensor.minimum:.1f}–{sensor.maximum:.1f} {reading.unit}\nσ {sensor.deviation:.2f}")
            else:
                stats.setText("—")
        if mode == "diag":
            self.notice.setText("MT6701 hiển thị góc thô; BNO085 là góc hướng tương đối. Tỷ lệ trên bản ghi, không chứng minh tần số đọc từng ToF. Chưa đủ điều kiện tự chạy.")
        elif mode == "sim":
            self.notice.setText("Mô phỏng không xác nhận độ ổn định của phần cứng. Không có lệnh ARM hoặc ga/lái.")
        else:
            speed_hint = (" Encoder quang 1.2 chỉ đo; quay bánh thử A/B, 0 mm/s không chứng minh dây còn tốt."
                          if speed_source == SPEED_SOURCE_OPTICAL else "")
            self.notice.setText("Firmware chính chỉ HELLO/PING. ToF '—' có thể ngoài tầm hoặc thiếu dữ liệu, không phải vùng trống. Tình trạng gá/hiệu chuẩn không tự thay đổi theo telemetry." + speed_hint)

    def closeEvent(self, event):
        self.timer.stop()
        if self.monitor is not None and self.monitor.running:
            self.monitor.stop()
            self.monitor.join(4)
        self.connection.sensor_monitor_active = False
        event.accept()
