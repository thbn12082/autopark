"""Trang chỉ đọc ESP32: hồ sơ phần cứng độc lập với nguồn dữ liệu đang đo."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from autopark.application.sensor_monitor import (SENSOR_KEYS, SENSOR_NAMES, STALE_S, TOF_KEYS, SensorMonitor,
                                                  configured_speed_source, load_readiness, sensor_keys,
                                                  sensor_pin_description)
from autopark.transport.vehicle_io import (SPEED_SOURCE_MT6701,
                                           SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)
from autopark.ui import theme
from autopark.ui.car_connection import CarConnection, page_style, panel, set_tone


PROJECT_ROWS = (*TOF_KEYS, "bno085", SPEED_SOURCE_MT6701)
ALL_ROWS = (*PROJECT_ROWS, SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)
MODE_SETTING = "sensor_monitor/mode_v2"  # Không mang mặc định ASCII cũ sang trang bản mới.


def text_value(value, unit=""):
    if value is None:
        return "—"
    return f"{value:.1f}{' ' + unit if unit else ''}"


def _label(text="", *, name="", wrap=False, selectable=False):
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    if selectable:
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def _sensor_name(key):
    return SENSOR_NAMES[key]


def _set_value_color(label, color):
    style = f"color: {color};"
    if label.styleSheet() != style:
        label.setStyleSheet(style)


def _chip(text, tone="muted"):
    label = _label(text, name="sensorChip")
    set_tone(label, text, tone)
    return label


def _compact_panel(title):
    frame = panel(title)
    frame.layout().setContentsMargins(13, 8, 13, 9)
    frame.layout().setSpacing(5)
    return frame


class SensorMonitorPage(QWidget):
    """Tự hiển thị kết nối chung; chỉ mở phiên giám sát riêng khi chưa kết nối xe."""

    def __init__(self, connection: CarConnection, host: str = "", *, settings: QSettings | None = None,
                 monitor_factory=SensorMonitor):
        super().__init__()
        self.connection, self.settings, self.monitor_factory = connection, settings, monitor_factory
        self.monitor = None
        self._attempt_message = ""
        self._pending_start: tuple[str, str] | None = None
        self._host_user_edited = False
        self._host_saved_seen = self._saved_host()
        self.selected_speed_source = configured_speed_source()
        self.readiness = {}
        self.setObjectName("sensorMonitor")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_style("sensorMonitor") + f"""
QWidget#sensorMonitor QFrame#sensorCard {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER_SOFT}; border-radius: 18px; }}
QWidget#sensorMonitor QLabel#sensorName {{ font-size: 16px; font-weight: 600; }}
QWidget#sensorMonitor QLabel#sensorValue {{ font-family: {theme.MONO}; font-size: 38px; font-weight: 600; }}
QWidget#sensorMonitor QLabel#profileValue {{ font-size: 17px; font-weight: 600; }}
QWidget#sensorMonitor QLabel#sensorChip {{ font-size: 11px; font-weight: 600; padding: 4px 8px; border-radius: 8px;
    background: #1b2a36; color: {theme.TEXT_DIM}; }}
QWidget#sensorMonitor QLabel#sensorChip[tone="ok"] {{ background: #1f3a35; color: {theme.OK}; }}
QWidget#sensorMonitor QLabel#sensorChip[tone="warn"] {{ background: #3b3122; color: {theme.WARN}; }}
QWidget#sensorMonitor QLabel#sensorChip[tone="bad"] {{ background: #462d34; color: {theme.DANGER}; }}
QWidget#sensorMonitor QScrollArea {{ background: transparent; border: none; }}
QWidget#sensorMonitor QScrollArea > QWidget > QWidget {{ background: {theme.BG}; }}
QWidget#sensorMonitor QScrollBar:vertical {{ width: 7px; background: transparent; }}
QWidget#sensorMonitor QScrollBar::handle:vertical {{ background: #3c5363; border-radius: 3px; min-height: 30px; }}
QWidget#sensorMonitor QScrollBar::add-line:vertical, QWidget#sensorMonitor QScrollBar::sub-line:vertical {{ height: 0; }}
""")
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(18)

        head = QHBoxLayout()
        title = _label("Cảm biến ESP32", name="pageTitle")
        self.status = _label("Chưa bắt đầu", name="status")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(_chip("CHỈ ĐỌC"))
        head.addWidget(self.status)
        self.details_button = QPushButton("Chi tiết")
        self.details_button.setIcon(theme.icon("settings"))
        self.details_button.setCheckable(True)
        self.details_button.toggled.connect(self._set_details)
        head.addWidget(self.details_button)
        self.connect_shortcut = QPushButton("Kết nối xe")
        self.connect_shortcut.setObjectName("primary")
        self.connect_shortcut.clicked.connect(self._open_connection)
        head.addWidget(self.connect_shortcut)
        root.addLayout(head)
        self.page_hint = _label("Theo dõi dữ liệu qua Pi · không ARM, ga/lái hay nạp firmware.", name="pageHint", wrap=True)
        root.addWidget(self.page_hint)

        # Cấu hình dự kiến luôn nằm trên vùng cuộn, không đổi theo firmware đang trả dữ liệu.
        project = _compact_panel("CẤU HÌNH PHẦN CỨNG HIỆN TẠI · HỒ SƠ")
        profile_line = QGridLayout()
        profile_line.setHorizontalSpacing(14)
        profile_line.setVerticalSpacing(3)
        self.profile_text = _label("—", name="profileValue", wrap=True)
        self.profile_detail = _label("—", name="pageNote", wrap=True)
        self.mounted_text = _label("—", name="profileValue")
        self.calibrated_text = _label("—", name="profileValue")
        profile_line.addWidget(_label("Nguồn vận tốc dự kiến", name="teleKey"), 0, 0)
        profile_line.addWidget(self.profile_text, 1, 0)
        profile_line.addWidget(self.profile_detail, 2, 0)
        profile_line.addWidget(_label("Đã gá (người lắp báo)", name="teleKey", wrap=True), 0, 1)
        profile_line.addWidget(self.mounted_text, 1, 1)
        profile_line.addWidget(_label("Nghiệm thu", name="teleKey"), 0, 2)
        profile_line.addWidget(self.calibrated_text, 1, 2)
        self.calibrated_text.setToolTip("Mức nghiệm thu; không suy từ số đo")
        profile_line.setColumnStretch(0, 3)
        profile_line.setColumnStretch(1, 1)
        profile_line.setColumnStretch(2, 1)
        project.layout().addLayout(profile_line)
        root.addWidget(project)
        self.project_panel = project

        link = _compact_panel("KẾT NỐI · NGUỒN DỮ LIỆU THỰC TẾ")
        line = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem("AutoPark chính (HELLO/PING)", "main")
        self.mode.addItem("Kiểm tra cũ (ASCII)", "diag")
        self.mode.addItem("Mô phỏng (không cần xe)", "sim")
        self.host = QLineEdit(host or self._host_saved_seen)
        self.host.textEdited.connect(self._mark_host_edited)
        self.host.setPlaceholderText("IP Raspberry Pi")
        self.start_button = QPushButton("Bắt đầu đo")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.toggle)
        line.addWidget(self.mode)
        line.addWidget(self.host, 1)
        line.addWidget(self.start_button)
        link.layout().addLayout(line)
        actual = QHBoxLayout()
        self.firmware_text = _label("Firmware: chưa kết nối", name="sensorName", wrap=True)
        self.source_text = _label("Nguồn đo: chưa kết nối", name="sensorName", wrap=True)
        actual.addWidget(self.firmware_text, 1)
        actual.addWidget(self.source_text, 2)
        link.layout().addLayout(actual)
        self.link_text = _label("Kết nối tại tab Kết nối xe để tự nhận dữ liệu, hoặc Bắt đầu đo riêng.", name="pageNote", wrap=True)
        link.layout().addWidget(self.link_text)
        root.addWidget(link)
        self.link_panel = link

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body = QWidget()
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 6, 3)
        content.setSpacing(10)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)

        summary = _compact_panel("CHẤT LƯỢNG LIÊN KẾT · PHIÊN ĐO")
        sg = QGridLayout()
        sg.setHorizontalSpacing(14)
        sg.setVerticalSpacing(4)
        self.metrics = {}
        for i, (key, label) in enumerate((("total", "Bản ghi"), ("rate", "Tần số"), ("age", "Tuổi dữ liệu"),
                                         ("gap", "Khoảng hở max"), ("lost", "Mất / lỗi / reset"), ("imu", "Sự kiện IMU"))):
            k = _label(label, name="teleKey", wrap=True)
            value = _label("—", name="teleValue")
            sg.addWidget(k, 0, i)
            sg.addWidget(value, 1, i)
            sg.setColumnStretch(i, 1)
            self.metrics[key] = value
        summary.layout().addLayout(sg)
        content.addWidget(summary)
        self.summary_panel = summary

        data_head = QHBoxLayout()
        data_head.addWidget(_label("SỐ ĐO TRỰC TIẾP", name="section"))
        data_head.addStretch(1)
        self.live_caption = _label("120 giây gần nhất · chưa có phiên đo", name="pageNote")
        self.live_caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        data_head.addWidget(self.live_caption)
        content.addLayout(data_head)
        cards = QGridLayout()
        cards.setHorizontalSpacing(16)
        cards.setVerticalSpacing(16)
        cards.setColumnStretch(0, 1)
        cards.setColumnStretch(1, 1)
        self.rows = {}
        self.names = {}
        self.pin_labels = {}
        self.mount_badges = {}
        self.health_badges = {}
        self.cards = {}
        self.detail_widgets = []
        for i, key in enumerate(ALL_ROWS):
            card = self._make_sensor_card(key)
            position = min(i, len(PROJECT_ROWS)-1)  # one speed slot, labelled by the actual source
            cards.addWidget(card, position // 2, position % 2)
            card.setVisible(True)
        content.addLayout(cards)

        history = panel("HỒ SƠ / LỊCH SỬ KIỂM TRA · KHÔNG PHẢI DỮ LIỆU TRỰC TIẾP")
        history.layout().addWidget(_label("Mốc do người lắp báo hoặc kết quả đã ghi; không tự cập nhật theo phiên đo hiện tại.",
                                          name="pageNote", wrap=True))
        hg = QGridLayout()
        hg.setVerticalSpacing(8)
        hg.setHorizontalSpacing(16)
        hg.setColumnStretch(1, 3)
        self.history_labels = {}
        for i, key in enumerate(PROJECT_ROWS):
            name = _label(_sensor_name(key), name="sensorName", wrap=True)
            observation = _label("—", name="pageNote", wrap=True, selectable=True)
            hg.addWidget(name, i, 0, Qt.AlignmentFlag.AlignTop)
            hg.addWidget(observation, i, 1)
            self.history_labels[key] = observation
        history.layout().addLayout(hg)
        content.addWidget(history)
        self.history_panel = history
        self.notice = _label("", name="pageNote", wrap=True)
        content.addWidget(self.notice)
        # 07/12/2026: theo yêu cầu người dùng, trang chỉ hiện khung SỐ ĐO TRỰC TIẾP. Các khung khác vẫn được dựng và cập
        # nhật (số liệu dùng chung, test), nhưng ẩn; dữ liệu tự đến từ kết nối chung của tab Kết nối xe.
        for hidden in (self.page_hint, self.project_panel, self.link_panel, self.summary_panel, self.history_panel,
                       self.notice):
            hidden.setVisible(False)
        content.addStretch(1)

        self._load_profiles()
        if self.settings is not None:
            saved = self.settings.value(MODE_SETTING, "main")
            self.mode.setCurrentIndex(max(0, self.mode.findData(saved)))
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(200)
        self.refresh()

    def _open_connection(self):
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page("ket_noi_xe")

    def _set_details(self, checked):
        for widget in self.detail_widgets:
            widget.setVisible(checked)

    def _make_sensor_card(self, key):
        card = QFrame()
        card.setObjectName("sensorCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        box = QVBoxLayout(card)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(12)
        name = _label(_sensor_name(key), name="sensorName", wrap=True)
        pins = _label(sensor_pin_description(key), name="pageNote", wrap=True)
        self.names[key], self.pin_labels[key] = name, pins
        box.addWidget(name)
        box.addWidget(pins)
        pins.hide()
        self.detail_widgets.append(pins)
        card.setToolTip(sensor_pin_description(key))
        current = QHBoxLayout()
        current.setSpacing(10)
        value = _label("—", name="sensorValue", selectable=True)
        health = _chip("Chưa đo")
        health.setWordWrap(True)
        current.addWidget(value, 1)
        current.addWidget(health)
        box.addLayout(current)
        self.health_badges[key] = health

        detail = QWidget()
        grid = QGridLayout(detail)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        valid = _label("—", name="teleValue", selectable=True, wrap=True)
        stats = _label("—", name="teleValue", selectable=True, wrap=True)
        grid.addWidget(_label("Hợp lệ / mẫu cuối", name="teleKey"), 0, 0)
        grid.addWidget(_label("Khoảng đo / σ", name="teleKey"), 0, 1)
        grid.addWidget(valid, 1, 0)
        grid.addWidget(stats, 1, 1)
        box.addWidget(detail)
        detail.hide()
        self.detail_widgets.append(detail)
        badges = QHBoxLayout()
        badges.setSpacing(7)
        mounted, ready = _chip("Chưa xác nhận gá"), _chip("Chưa hiệu chuẩn", "warn")
        badges.addWidget(mounted)
        badges.addWidget(ready)
        badges.addStretch(1)
        box.addLayout(badges)
        mounted.hide()
        self.detail_widgets.append(mounted)
        self.mount_badges[key] = mounted
        self.rows[key] = (value, valid, stats, ready)
        self.cards[key] = card
        return card

    def _load_profiles(self):
        self.selected_speed_source = configured_speed_source()
        planned = load_readiness()
        self.readiness = dict(planned)
        for source in (SPEED_SOURCE_MT6701, SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN):
            self.readiness[source] = load_readiness(speed_source=source)[source]
        mounted = sum(bool(planned[k].mounted) for k in sensor_keys(self.selected_speed_source))
        calibrated = sum(bool(planned[k].ready) for k in sensor_keys(self.selected_speed_source))
        self.mounted_text.setText(f"{mounted}/6")
        self.calibrated_text.setText(f"{calibrated}/6")
        self.calibrated_text.setStyleSheet(f"color: {theme.OK if calibrated == 6 else theme.WARN};")
        source = self.selected_speed_source
        self.profile_text.setText(SENSOR_NAMES[source] + " · " + sensor_pin_description(source))
        detail = "ToF: trước, giữa đuôi, hai góc đuôi · BNO085"
        if all(planned[k].mounted is True for k in (*TOF_KEYS, "bno085")):
            detail = "Đã báo gá: " + detail
        if source == SPEED_SOURCE_MT6701:
            detail += "\n" + (planned[source].mount_note or "MT6701 · SDA8/SCL9")
        self.profile_detail.setText(detail)
        for key, label in self.history_labels.items():
            r = self.readiness[key]
            pieces = [r.mount_note, r.last_observation or r.reason]
            label.setText("\n".join(dict.fromkeys(piece for piece in pieces if piece)) or "Chưa có dữ liệu hồ sơ")
            label.setToolTip(r.reason)

    def _saved_host(self):
        if self.settings is None:
            return ""
        value = self.settings.value("ket_noi_xe/host", "")
        return value if isinstance(value, str) else ""

    def _mark_host_edited(self, _text):
        self._host_user_edited = True

    def _using_central(self):
        c = self.connection
        return bool(getattr(c, "requested", False) or c.connected or c.connecting)

    def _sync_central_inputs(self):
        """Phiên chung mới là nguồn sự thật cho IP/chế độ, không ghi lại QSettings."""
        mode = "sim" if getattr(self.connection, "mode", None) == "sim" else "main"
        target = getattr(self.connection, "target", "")
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(self.mode.findData(mode))
        if mode == "main" and target and self.host.text() != target:
            self.host.setText(target)
        self._host_user_edited = False
        return mode

    def _sync_saved_host(self):
        """Theo IP mới đã lưu từ trang khác; không ghi đè IP người dùng đang nhập."""
        if (self._using_central() or self.settings is None or self._host_user_edited or self._pending_start is not None
                or (self.monitor is not None and self.monitor.running)):
            return
        self.settings.sync()
        saved = self._saved_host().strip()
        if saved != self._host_saved_seen:
            self._host_saved_seen = saved
            if saved:
                self.host.setText(saved)

    def showEvent(self, event):
        self._sync_saved_host()
        super().showEvent(event)
        self.refresh()

    def _mode_changed(self):
        if self.monitor is not None and not self.monitor.running:
            self.monitor = None  # Không giữ stats của chế độ cũ sau khi chuyển chế độ.
        self._attempt_message = ""
        self.refresh()

    def _other_monitor_active(self):
        other = getattr(self.connection, "sensor_monitor_reader", None)
        return ((other is not None and other is not self.monitor and other.running)
                or (getattr(self.connection, "sensor_monitor_active", False)
                    and (other is None or other is not self.monitor)))

    def _clear_pending(self):
        if self._pending_start is not None:
            self._pending_start = None
            self.connection.sensor_monitor_pending = False

    def _start_monitor(self, host, mode):
        if self.settings is not None:
            if mode != "sim":
                self.settings.setValue("ket_noi_xe/host", host)
                self._host_saved_seen = host
                self._host_user_edited = False
            self.settings.setValue(MODE_SETTING, mode)
        self._load_profiles()
        self._attempt_message = ""
        # Chuyển giữ chỗ sang quyền đo thật mà không có khoảng trống cho overlay mở lại.
        self.connection.sensor_monitor_active = True
        self._clear_pending()
        try:
            self.monitor = self.monitor_factory(host, mode).start()
            self.connection.sensor_monitor_reader = self.monitor
        except Exception as exc:
            self.monitor = None
            self._attempt_message = str(exc) or type(exc).__name__
            self.connection.sensor_monitor_active = False

    def _advance_pending(self):
        if self._pending_start is None:
            return
        if self._using_central():
            # Kết nối chung ưu tiên, vì dữ liệu của nó cũng dùng được ở trang này.
            self._clear_pending()
            self._attempt_message = ""
            return
        if self._other_monitor_active():
            self._clear_pending()
            self._attempt_message = "Đang có phiên giám sát ESP32 khác."
            return
        if not getattr(self.connection, "tof_overlay_active", False):
            host, mode = self._pending_start
            self._start_monitor(host, mode)

    def toggle(self):
        if self._using_central():
            # Nút đang dùng chung chỉ là chỉ báo. Không được đóng cổng của Kết nối xe.
            self.refresh()
            return
        if self._pending_start is not None:
            self._clear_pending()
            self._attempt_message = "Đã hủy yêu cầu bắt đầu đo."
            self.refresh()
            return
        if self.monitor is not None and self.monitor.running:
            self.monitor.stop()
            self.refresh()
            return
        self._sync_saved_host()
        mode = self.mode.currentData()
        host = self.host.text().strip()
        if self._other_monitor_active() or getattr(self.connection, "sensor_monitor_pending", False):
            self._attempt_message = "Đang có phiên giám sát ESP32 khác."
            self.refresh()
            return
        if mode != "sim" and not host:
            self._attempt_message = "Chưa nhập IP Raspberry Pi."
            self.refresh()
            return
        if getattr(self.connection, "tof_overlay_active", False):
            # Chỉ đề nghị phiên ToF của chính app nhả cổng; không đóng phiên lái hay SSH khác.
            self._pending_start = (host, mode)
            self.connection.sensor_monitor_pending = True
            self._attempt_message = ""
            request_stop = getattr(self.connection, "request_tof_overlay_stop", None)
            try:
                requested = callable(request_stop) and request_stop()
            except Exception:
                requested = False
            if not requested and getattr(self.connection, "tof_overlay_active", False):
                self._clear_pending()
                self._attempt_message = "Chưa nhả được phiên ToF chỉ đọc; hãy tắt lớp ToF ở Quan sát xe rồi thử lại."
            self.refresh()
            return
        self._start_monitor(host, mode)
        self.refresh()

    def _register_reader(self, active):
        """Cho BEV/FSD đọc mẫu hiện có, giữ quyền cổng đến khi luồng thật sự dừng."""
        current = getattr(self.connection, "sensor_monitor_reader", None)
        if active:
            self.connection.sensor_monitor_reader = self.monitor
            self.connection.sensor_monitor_active = True
        elif current is None or current is self.monitor or not current.running:
            self.connection.sensor_monitor_reader = None
            self.connection.sensor_monitor_active = False

    def _show_profiles(self, mode):
        for key in ALL_ROWS:
            r = self.readiness[key]
            mounted = self.mount_badges[key]
            ready = self.rows[key][3]
            if key in (SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN):
                set_tone(mounted, "Không có hồ sơ gá", "muted")
            elif r.mounted is True:
                set_tone(mounted, "Đã gá", "ok")
            elif r.mounted is False:
                set_tone(mounted, "Chưa gá", "warn")
            else:
                set_tone(mounted, "Chưa xác nhận gá", "muted")
            mounted.setToolTip(r.mount_note)
            if mode == "sim" and key in (*TOF_KEYS, "bno085", SPEED_SOURCE_SIMULATED):
                set_tone(ready, "Mô phỏng · không nghiệm thu", "muted")
            elif r.ready:
                set_tone(ready, "Đã nghiệm thu", "ok")
            else:
                set_tone(ready, "Chưa hiệu chuẩn", "warn")
            ready.setToolTip(r.reason)

    def _clear_row(self, key, message):
        value, valid, stats, _ = self.rows[key]
        value.setText("—")
        _set_value_color(value, theme.TEXT_FAINT)
        value.setToolTip("")
        valid.setText("—")
        stats.setText("—")
        set_tone(self.health_badges[key], message, "muted")
        self.health_badges[key].setToolTip("")

    def _show_row(self, key, sensor, mode):
        reading = sensor.reading
        value, valid, stats, _ = self.rows[key]
        # Cấm coi khoảng cách không hợp lệ là khoảng trống; health của fw cũ là không biết.
        if key in TOF_KEYS:
            if reading.health is False:
                health, tone = "Mất phản hồi", "bad"
            elif reading.health is True:
                health, tone = ("Phản hồi tốt", "ok") if reading.valid else ("Ngoài tầm / chưa rõ", "warn")
            elif mode == "main":
                health, tone = ("Có số · health chưa biết", "warn") if reading.valid else ("Không hợp lệ · health chưa biết", "warn")
            else:
                health, tone = ("Mẫu hợp lệ", "ok") if reading.valid else ("Ngoài tầm / chưa rõ", "warn")
        elif key == SPEED_SOURCE_MT6701 and reading.valid and not self.readiness[key].ready:
            health, tone = "Số thô · chưa xác nhận", "warn"
        elif reading.valid:
            health, tone = "Có số đo", "ok"
        else:
            health, tone = "Chưa có dữ liệu hợp lệ", "warn"
        if mode == "sim":
            health, tone = "Mô phỏng", "muted"
        value.setText(text_value(reading.value, reading.unit))
        color = theme.TEXT if mode == "sim" and reading.valid else theme.OK if reading.valid and tone != "warn" else theme.WARN
        _set_value_color(value, color)
        value.setToolTip(reading.detail)
        set_tone(self.health_badges[key], health, tone)
        self.health_badges[key].setToolTip(reading.detail)
        if sensor.count:
            age_text = "Chưa có mẫu hợp lệ" if sensor.age is None else f"{sensor.age * 1000:.0f} ms trước"
            valid.setText(f"{sensor.valid}/{sensor.count} ({100 * sensor.valid / sensor.count:.0f}%)\n{age_text}")
        else:
            valid.setText("—")
        if sensor.minimum is not None:
            stats.setText(f"{sensor.minimum:.1f}–{sensor.maximum:.1f} {reading.unit}\nσ {sensor.deviation:.2f}")
        else:
            stats.setText("—")

    def _sync_reader(self):
        """Keep ownership/handoff progressing even while the page is hidden."""
        self._advance_pending()
        common = self._using_central()
        # self.monitor luôn là reader RIÊNG của trang, không bao giờ trỏ vào adapter chung.
        own_active = bool(self.monitor is not None and self.monitor.running)
        if common and own_active and not self.monitor.stopping:
            self.monitor.stop()
            own_active = self.monitor.running
        self._register_reader(own_active)
        return common, own_active

    def _tick(self):
        if self.isVisible():
            self.refresh()
        else:
            self._sync_reader()

    def refresh(self):
        common, own_active = self._sync_reader()
        pending = self._pending_start is not None
        self.connect_shortcut.setVisible(not self.connection.connected and not self.connection.connecting)
        if common:
            self._attempt_message = ""
            mode = self._sync_central_inputs()
            m = getattr(self.connection, "shared_sensor_monitor", None) if self.connection.connected else None
            # Chỉ đọc từ đúng adapter của phiên chung hiện tại, không giữ số của reader cũ.
            active = bool(m is not None and m.running)
            self.start_button.setEnabled(False)
            self.start_button.setText("Đang dùng chung" if self.connection.connected else "Chờ kết nối chung")
        else:
            m, active = self.monitor, own_active
            mode = m.mode if active else self.mode.currentData()
            stopping = bool(active and m.stopping)
            self.start_button.setEnabled(not stopping)
            self.start_button.setText("Hủy chờ" if pending else "Đang dừng…" if stopping else "Dừng đo" if active else "Bắt đầu đo")
        self.mode.setEnabled(not common and not active and not pending)
        self.host.setEnabled(not common and not active and not pending and self.mode.currentData() != "sim")
        stopping = bool(active and m.stopping)
        snapshot = m.snapshot() if m is not None else None
        # Chỉ hiển thị phiên đang mở như live. Phiên cũ/đã dừng/timeout không giữ số trên card.
        max_age = STALE_S if mode == "diag" else 0.5
        live = bool(active and not stopping and snapshot and snapshot.age is not None and snapshot.age <= max_age and not snapshot.error)
        source = (getattr(snapshot, "speed_source", SPEED_SOURCE_UNKNOWN) if active and snapshot is not None else SPEED_SOURCE_UNKNOWN)
        if source not in SENSOR_NAMES:
            source = SPEED_SOURCE_UNKNOWN
        show_sim = active and mode == "sim"
        show_unknown = live and mode == "main" and source == SPEED_SOURCE_UNKNOWN
        self.cards[SPEED_SOURCE_MT6701].setVisible(not show_sim and not show_unknown)
        self.cards[SPEED_SOURCE_SIMULATED].setVisible(show_sim)
        self.cards[SPEED_SOURCE_UNKNOWN].setVisible(show_unknown)

        if common:
            if self.connection.connecting:
                set_tone(self.status, "Đang kết nối chung", "warn")
                self.link_text.setText("Đang kết nối ở tab Kết nối xe. Dữ liệu sẽ tự hiện; không mở thêm cổng ESP32.")
            elif not self.connection.connected:
                set_tone(self.status, "Mất kết nối chung", "bad")
                self.link_text.setText(getattr(self.connection, "last_error", "") or
                                       "Chưa nhận được dữ liệu ESP32. Kiểm tra tại tab Kết nối xe.")
            elif live:
                set_tone(self.status, "Đang dùng chung", "ok")
                self.link_text.setText(f"{snapshot.connected_port or 'SSH'} · {snapshot.board} · Dùng chung Kết nối xe")
            else:
                stale = bool(snapshot and snapshot.age is not None and snapshot.age > max_age)
                set_tone(self.status, "Dữ liệu quá hạn" if stale else "Chờ dữ liệu chung", "warn")
                self.link_text.setText("Dữ liệu quá hạn; chờ bản ghi mới từ kết nối chung." if stale else
                                       "Đã kết nối xe; chờ telemetry chung. Không cần bấm Bắt đầu đo.")
        elif pending:
            set_tone(self.status, "Đang nhả cổng ToF…", "warn")
            self.link_text.setText("Đang dừng phiên ToF chỉ đọc của BEV/FSD. Sẽ tự bắt đầu đo ngay khi ESP32 nhả cổng; không cần bấm lại.")
        elif self._attempt_message and not active:
            set_tone(self.status, "Cổng đang dùng" if self.connection.connected or self.connection.connecting else "Chưa mở phiên", "warn")
            self.link_text.setText(self._attempt_message)
        elif snapshot is not None and snapshot.error:
            set_tone(self.status, "Lỗi phiên đo", "bad")
            self.link_text.setText(snapshot.error)
        elif stopping:
            set_tone(self.status, "Đang dừng đo", "warn")
            self.link_text.setText("Đang giải phóng cổng ESP32…")
        elif live:
            set_tone(self.status, "Đang nhận dữ liệu", "ok")
            self.link_text.setText(f"{snapshot.connected_port or 'SSH'} · {snapshot.board} · {snapshot.state}")
        elif active:
            stale = bool(snapshot and snapshot.age is not None and snapshot.age > max_age)
            set_tone(self.status, "Dữ liệu quá hạn" if stale else "Đang kết nối", "bad" if stale else "warn")
            self.link_text.setText("Dữ liệu quá hạn, ẩn giá trị cho đến khi có bản ghi mới." if stale else (snapshot.state if snapshot else "Đang mở SSH"))
        else:
            set_tone(self.status, "Đã dừng đo" if m is not None else "Chưa bắt đầu", "muted")
            self.link_text.setText("Đã dừng; không còn dữ liệu trực tiếp." if m is not None else
                                   "Bấm Bắt đầu đo để chạy mô phỏng." if mode == "sim" else
                                   "Kết nối tại tab Kết nối xe để tự nhận dữ liệu, hoặc nhập IP Pi rồi Bắt đầu đo riêng.")

        firmware_version = getattr(snapshot, "firmware_version", "") if active and snapshot else ""
        if active and mode == "sim":
            self.firmware_text.setText("Firmware: mô phỏng (không phải bo thật)")
            self.source_text.setText("Nguồn đo: mô phỏng")
        elif active and mode == "diag" and snapshot and snapshot.total:
            self.firmware_text.setText("Firmware: kiểm tra ASCII (không có HELLO)")
            self.source_text.setText("Nguồn đo: firmware kiểm tra cũ (ASCII)")
        elif firmware_version:
            suffix = " · chỉ đo" if firmware_version in ("1.2", "1.3") else ""
            self.firmware_text.setText(f"Firmware thực tế: v{firmware_version}{suffix}")
            self.source_text.setText(f"Nguồn đo: {_sensor_name(source)}" +
                                     (" · KHÔNG KHỚP hồ sơ" if source != self.selected_speed_source else ""))
        else:
            self.firmware_text.setText("Firmware: chưa nhận diện" if active else "Firmware: chưa kết nối")
            self.source_text.setText("Nguồn đo: chưa xác định" if active else "Nguồn đo: chưa kết nối")
        mismatch = bool(active and mode != "sim" and source != self.selected_speed_source and
                        (source != SPEED_SOURCE_UNKNOWN or firmware_version))
        _set_value_color(self.source_text, theme.WARN if mismatch else theme.TEXT)

        if live:
            self.metrics["total"].setText(str(snapshot.total))
            self.metrics["rate"].setText(f"{snapshot.rate:.1f} Hz")
            self.metrics["age"].setText(text_value(snapshot.age * 1000, "ms"))
            self.metrics["gap"].setText(text_value(snapshot.max_gap * 1000, "ms"))
            self.metrics["lost"].setText(f"{snapshot.missed} / {snapshot.malformed} / {snapshot.resets}")
            self.metrics["imu"].setText(text_value(snapshot.imu_rate, "Hz") if mode == "diag" else "—")
        else:
            for label in self.metrics.values():
                label.setText("—")

        self._show_profiles(mode)
        self.live_caption.setText((f"{snapshot.rate:.0f} Hz · {snapshot.total} mẫu" + (" · Mô phỏng" if mode == "sim" else ""))
                                  if live else "Chưa có dữ liệu trực tiếp")
        for key in ALL_ROWS:
            # Vị trí thứ năm của telemetry là một nguồn duy nhất. Chỉ gửi vào card đúng firmware.
            if key in TOF_KEYS or key == "bno085":
                index = SENSOR_KEYS.index(key)
            elif key == source:
                index = SENSOR_KEYS.index(SPEED_SOURCE_MT6701)
            else:
                index = None
            if live and index is not None:
                self._show_row(key, snapshot.sensors[index], mode)
            else:
                message = "Chưa đo" if not active else "Dữ liệu không trực tiếp"
                if key == SPEED_SOURCE_MT6701 and source != key:
                    message = "Chưa có dữ liệu MT6701"
                self._clear_row(key, message)

        if mode == "diag":
            self.notice.setText("ASCII: MT6701 hiển thị góc thô, BNO085 hiển thị hướng tương đối. Dùng firmware AutoPark chính để xem vận tốc.")
        elif mode == "sim":
            self.notice.setText("Mô phỏng không xác nhận phần cứng thật. Trang này không gửi lệnh ARM hoặc ga/lái. Hồ sơ không đổi theo dữ liệu mô phỏng.")
        else:
            self.notice.setText("Trang này không gửi lệnh ARM/lái. ToF không có số không phải vùng trống; v1.0 chưa phân biệt được health. "
                                "MT6701 đã gá nam châm; còn kiểm dấu tiến/lùi và hiệu chuẩn quãng đường. "
                                "Tần số/tỷ lệ tính trên bản ghi nhận; hồ sơ gá và hiệu chuẩn không tự thay đổi.")

    def closeEvent(self, event):
        self.timer.stop()
        self._clear_pending()
        if self.monitor is not None and self.monitor.running:
            self.monitor.stop()
            # SSH teardown may wait seconds. Keep the UI/central STOP loop free;
            # the release worker below retains ownership until the reader exits.
            self.monitor.join(0)
        active = bool(self.monitor is not None and self.monitor.running)
        self._register_reader(active)
        if active:
            # Nếu đóng widget trước khi SSH đã thoát, đừng trả khóa cổng quá sớm.
            connection, monitor = self.connection, self.monitor
            def release():
                while monitor.running:
                    time.sleep(0.05)
                if connection.sensor_monitor_reader is monitor:
                    connection.sensor_monitor_reader = None
                    connection.sensor_monitor_active = False
            threading.Thread(target=release, name="autopark-sensor-release", daemon=True).start()
        event.accept()
