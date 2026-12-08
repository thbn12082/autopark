"""AutoPark: một cửa sổ chung cho mọi công cụ (thêm 26/11/2026).

    python run_app.py [--page do_xe|ket_noi_xe|lai_tay|cam_bien_esp32|quan_sat_pi]
                      [--scenario KỊCH_BẢN.json] [--host IP_PI]

Thanh bên trái chọn trang. Mỗi trang là một công cụ có sẵn (cửa sổ cũ nhúng vào), dựng lần đầu khi bấm tới nó:

```
AutoPark
├── Đỗ xe
│   └── Đỗ xe ............ mô phỏng, tìm ô đỗ, tính đường; ngăn LiDAR thật, ghi cảm biến và camera tìm vùng trống
│                          dùng 4 camera trên xe qua Pi (ui.lidar_app, ui.camera_dock)
├── Xe thật
│   ├── Kết nối xe ....... kết nối chung tới ESP32 qua Pi (hoặc mô phỏng) cho các tab lái (ui.car_connection)
│   ├── Lái tay .......... vô lăng, Space tiến, W lùi, dùng kết nối của tab Kết nối xe (ui.manual_drive)
│   ├── Cảm biến ESP32 ... giám sát sáu cảm biến, không ARM (ui.sensor_monitor)
│   └── Quan sát xe ...... 4 camera + LiDAR từ Pi qua Wi-Fi, ghi LiDAR (ui.remote_sensor_view)
```

Ngày 01/12/2026 bỏ hai nhóm Hiệu chuẩn và Dữ liệu khỏi thanh bên theo yêu cầu người dùng. Các công cụ đó vẫn còn,
mở bằng dòng lệnh: nội tham `python -m autopark.ui.calib_app`, ngoại tham và ROI `python -m autopark.ui.roi_app`, bộ camera
`python -m autopark.ui.rig_app`, gán nhãn `python -m autopark.ui.label_app`, camera trên cao
`python -m autopark.ui.overhead_app`. Ngoại tham bốn camera bằng tờ ChArUco vẫn có nút "Hiệu chuẩn camera" ở trang Quan
sát xe.

Ngày 07/12/2026 bỏ trang Bản đồ LiDAR khỏi thanh bên theo yêu cầu người dùng; trang Quan sát Pi đổi tên thành Quan sát
xe (khóa trang vẫn là `quan_sat_pi`). Dựng bản đồ xem thử và phát lại định vị từ bản ghi vẫn chạy bằng dòng lệnh:
`python -m autopark.application.lidar_mapping --recording <bản ghi>.npz`.

Quan sát xe được dựng ngay khi mở app nhưng chỉ kết nối thiết bị theo yêu cầu của tab Kết nối xe, không tự kết nối IP
đã lưu. Trang dựng lỗi (thiếu dữ liệu,
thiếu thiết bị) hiện lý do và nút "Thử lại" thay vì làm sập cả ứng dụng. Các lệnh `python -m autopark.ui.<công cụ>` cũ
vẫn chạy được khi cần tham số riêng.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import sys
import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from autopark.power_throttling import apply_ecoqos_policy
from autopark.ui import theme

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SCENARIO = PROJECT_ROOT / "scenarios" / "thao_tac_cua_hep.json"


@dataclass(frozen=True)
class Page:
    key: str
    group: str
    title: str
    hint: str
    factory: Callable[["ShellOptions"], QWidget]
    eager: bool = False              # dựng ngay khi mở app (sau trang đầu), không chờ bấm tới


@dataclass(frozen=True)
class ShellOptions:
    scenario: Path | None = DEFAULT_SCENARIO
    host: str = ""
    auto_connect: bool = True        # Quan sát xe đồng bộ theo yêu cầu Kết nối xe (test tắt để không chạm mạng thật)


# ------------------------------------------------------------------------------------------------- dựng từng trang
def _parking(opts: ShellOptions) -> QWidget:
    from autopark.ui.lidar_app import build_window
    # ngăn camera tìm vùng trống (04/12/2026) chọn sẵn camera trên xe qua Pi; chỉ chạy khi bấm "Bật", ẩn cùng các ngăn
    # bên phải (F9)
    window, _dock = build_window(opts.scenario, port=None, recording=None, camera_ai={"pi": True})
    if hasattr(window, "set_shared_car_connection"):
        from autopark.ui.car_connection import shared_connection
        window.set_shared_car_connection(shared_connection())
    return window


def _pi_viewer(opts: ShellOptions) -> QWidget:
    from PySide6.QtCore import QSettings

    from autopark.ui.car_connection import shared_connection
    from autopark.ui.remote_sensor_view import RemoteSensorWindow

    def saved_host() -> str:                # IP đã lưu ở tab Kết nối xe
        value = QSettings("AutoPark", "AutoPark").value("ket_noi_xe/host", "")
        return value if isinstance(value, str) else ""

    # Dùng Pi đã yêu cầu ở tab Kết nối xe; không mở cổng ESP32 (tab Kết nối xe giữ nó); phiên xem 1 giờ.
    return RemoteSensorWindow(opts.host, camera_count=4, duration_s=3600.0, connection=shared_connection(),
                              check_esp32=False, saved_host=saved_host,
                              auto_connect=opts.auto_connect)


def _car_connection(opts: ShellOptions) -> QWidget:
    from PySide6.QtCore import QSettings

    from autopark.ui.car_connection import CarConnectionPage, shared_connection
    return CarConnectionPage(shared_connection(), opts.host, settings=QSettings("AutoPark", "AutoPark"))


def _manual_drive(opts: ShellOptions) -> QWidget:
    from autopark.ui.car_connection import shared_connection
    from autopark.ui.manual_drive import ManualDriveWindow
    return ManualDriveWindow(shared_connection())


def _sensor_monitor(opts: ShellOptions) -> QWidget:
    from PySide6.QtCore import QSettings
    from autopark.ui.car_connection import shared_connection
    from autopark.ui.sensor_monitor import SensorMonitorPage
    return SensorMonitorPage(shared_connection(), opts.host, settings=QSettings("AutoPark", "AutoPark"))


PAGES: tuple[Page, ...] = (
    Page("do_xe", "ĐỖ XE", "Đỗ xe", "Mô phỏng, tìm ô đỗ, tính đường, LiDAR thật", _parking),
    Page("ket_noi_xe", "XE THẬT", "Kết nối xe", "Kết nối tới ESP32 qua Pi, dùng chung cho các tab lái",
         _car_connection),
    Page("lai_tay", "XE THẬT", "Lái tay", "Vô lăng, Space tiến, W lùi, Esc dừng", _manual_drive),
    Page("cam_bien_esp32", "XE THẬT", "Cảm biến ESP32", "Giám sát số đo và trạng thái lắp đặt, không bật lái", _sensor_monitor),
    Page("quan_sat_pi", "XE THẬT", "Quan sát xe", "4 camera + LiDAR qua Wi-Fi, ghi LiDAR", _pi_viewer,
         eager=True),                # dựng sớm; không mở mạng tới khi người dùng yêu cầu kết nối
)

NAV_STYLE = f"""
QFrame#shellNav {{ background: #101824; border: none; border-right: 1px solid {theme.BORDER_SOFT}; }}
QFrame#shellNav QLabel {{ color: {theme.TEXT}; background: transparent; }}
QLabel#shellBrand {{ font-size: 23px; font-weight: 600; letter-spacing: -0.8px; }}
QLabel#shellGroup {{ color: {theme.TEXT_FAINT}; font-size: 10px; font-weight: 600; letter-spacing: 1.5px;
    padding: 14px 0 4px 6px; }}
QPushButton#shellItem {{ background: transparent; color: {theme.TEXT_DIM}; border: 1px solid transparent; border-radius: 11px;
    text-align: left; padding: 13px 12px; font-size: 14px; }}
QPushButton#shellItem:hover {{ background: {theme.SURFACE_2}; color: {theme.TEXT}; }}
QPushButton#shellItem:checked {{ background: {theme.SELECT}; color: {theme.ACCENT}; border-color: #35517A; font-weight: 600; }}
QLabel#shellHint {{ color: {theme.TEXT_FAINT}; font-size: 11px; }}
QLabel#shellConnection {{ color: {theme.TEXT_DIM}; font-size: 12px; padding: 12px 8px;
    background: {theme.SURFACE}; border-radius: 10px; }}
"""

ERROR_STYLE = f"""
QWidget#shellError {{ background: {theme.BG}; }}
QWidget#shellError QLabel {{ color: {theme.TEXT}; background: transparent; }}
QLabel#shellErrorTitle {{ font-size: 20px; font-weight: 500; }}
QLabel#shellErrorText {{ color: {theme.TEXT_DIM}; font-size: 13px; }}
QWidget#shellError QPushButton {{ color: {theme.TEXT}; background: #1b2a36; border: 1px solid {theme.BORDER};
    border-radius: 9px; padding: 9px 16px; }}
"""


class ErrorPage(QWidget):
    """Trang thay thế khi dựng công cụ lỗi: lý do và nút thử lại."""

    def __init__(self, page: Page, error: BaseException, retry: Callable[[], None]):
        super().__init__()
        self.setObjectName("shellError")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(ERROR_STYLE)
        self.error = error
        layout = QVBoxLayout(self)
        layout.setContentsMargins(60, 60, 60, 60)
        title = QLabel(f"Chưa mở được “{page.title}”")
        title.setObjectName("shellErrorTitle")
        message = str(error) or type(error).__name__
        cause = error
        while cause is not None and not isinstance(cause, ModuleNotFoundError):
            cause = cause.__cause__
        if cause is not None:
            message += ("\n\nThiếu gói Python. Trang này cần môi trường .venv-train: chạy cai_dat_train.cmd một lần, "
                        "rồi mở bằng .venv-train\\Scripts\\python.exe run_app.py.")
        text = QLabel(message)
        text.setObjectName("shellErrorText")
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.retry_button = QPushButton("Thử lại")
        self.retry_button.clicked.connect(retry)
        layout.addWidget(title)
        layout.addSpacing(10)
        layout.addWidget(text)
        layout.addSpacing(16)
        layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)


class ShellWindow(QMainWindow):
    """Cửa sổ AutoPark: thanh chọn trang bên trái, trang công cụ bên phải."""

    def __init__(self, options: ShellOptions | None = None, *, pages: tuple[Page, ...] = PAGES,
                 start_page: str | None = None):
        super().__init__()
        self.options = options or ShellOptions()
        self.pages = {p.key: p for p in pages}
        self.widgets: dict[str, QWidget] = {}
        self.current: str | None = None
        self.setWindowTitle("AutoPark")
        self.setStyleSheet(theme.TOOL_STYLE)
        self.setPalette(theme.dark_palette())

        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        nav = QFrame()
        nav.setObjectName("shellNav")
        nav.setFixedWidth(216)
        self.nav = nav
        nav.setStyleSheet(NAV_STYLE)
        col = QVBoxLayout(nav)
        col.setContentsMargins(14, 26, 14, 18)
        col.setSpacing(6)
        branding = QHBoxLayout()
        branding.setSpacing(10)
        mark = QLabel("P")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(36, 36)
        mark.setStyleSheet(f"background:{theme.ACCENT};color:#102344;border-radius:11px;font-size:24px;font-weight:700;")
        brand = QLabel("AutoPark")
        brand.setObjectName("shellBrand")
        branding.addWidget(mark)
        branding.addWidget(brand)
        branding.addStretch()
        col.addLayout(branding)
        col.addSpacing(26)
        self.buttons: dict[str, QPushButton] = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        last_group = None
        icons = {"do_xe": "route", "ket_noi_xe": "wifi", "lai_tay": "wheel",
                 "cam_bien_esp32": "sensor", "quan_sat_pi": "eye"}
        labels = {"cam_bien_esp32": "Cảm biến", "ket_noi_xe": "Kết nối xe"}
        for index, page in enumerate(pages):
            if page.group != last_group:
                label = QLabel(page.group)
                label.setObjectName("shellGroup")
                col.addWidget(label)
                last_group = page.group
            button = QPushButton("  " + labels.get(page.key, page.title))
            button.setObjectName("shellItem")
            button.setCheckable(True)
            button.setIcon(theme.icon(icons.get(page.key, "grid"), theme.TEXT_DIM))
            button.setIconSize(QSize(22, 22))
            button.setToolTip(f"{page.hint} · Ctrl+{index+1}")
            button.setAccessibleName(page.title)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, key=page.key: self.show_page(key))
            self.group.addButton(button)
            self.buttons[page.key] = button
            col.addWidget(button)
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index+1}"), self)
            shortcut.activated.connect(lambda key=page.key: self.show_page(key))
        col.addStretch(1)
        self.hint = QLabel("")
        self.hint.setObjectName("shellHint")
        self.hint.setWordWrap(True)
        self.hint.hide()  # Help stays in navigation tooltips.
        self.connection_status = QLabel("●  Chưa kết nối")
        self.connection_status.setObjectName("shellConnection")
        self.connection_status.setWordWrap(True)
        col.addWidget(self.connection_status)
        self.connection_timer = QTimer(self)
        self.connection_timer.timeout.connect(self._refresh_connection_status)
        self.connection_timer.start(400)
        self.stack = QStackedWidget()
        row.addWidget(nav)
        row.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.resize(1440, 900)
        self.show_page(start_page or pages[0].key)
        eager = [p.key for p in pages if p.eager]
        if eager:                    # sau khi cửa sổ hiện: trang đầu không phải chờ các trang dựng sẵn
            QTimer.singleShot(0, lambda: [self.page_widget(key) for key in eager])

    # ------------------------------------------------------------------ trang
    def page_widget(self, key: str) -> QWidget:
        """Trang đã dựng (dựng nếu chưa có). Lỗi khi dựng thành ErrorPage, không ném ra ngoài."""
        widget = self.widgets.get(key)
        if widget is not None:
            return widget
        page = self.pages[key]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            widget = page.factory(self.options)
            if isinstance(widget, QMainWindow):
                widget.setWindowFlags(Qt.WindowType.Widget)     # nhúng cửa sổ cũ, giữ menu, ngăn, thanh trạng thái
        except SystemExit as exc:                               # argparse của công cụ cũ báo lỗi bằng SystemExit
            widget = ErrorPage(page, RuntimeError(f"Tham số không hợp lệ (mã {exc.code})."), lambda: self.retry(key))
        except Exception as exc:
            traceback.print_exc()
            widget = ErrorPage(page, exc, lambda: self.retry(key))
        finally:
            QApplication.restoreOverrideCursor()
        self.widgets[key] = widget
        self.stack.addWidget(widget)
        fsd = getattr(widget, "fsd_beta", None)
        if key == "quan_sat_pi" and "do_xe" in self.pages and fsd is not None and hasattr(fsd, "set_parking_provider"):
            # Lái từ tab FSD (07/12/2026): thanh lái điều khiển phiên của trang Đỗ xe; dựng trang đó khi cần, không chuyển trang.
            fsd.set_parking_provider(lambda: self.page_widget("do_xe"))
        if key == "ban_do_lidar" and "quan_sat_pi" in self.pages and hasattr(widget, "set_observation_provider"):
            # Dùng page_widget, KHÔNG dùng show_page: cùng một RemoteSensorWindow và giữ nguyên trang đang xem.
            widget.set_observation_provider(lambda: self.page_widget("quan_sat_pi"))
        return widget

    def show_page(self, key: str) -> QWidget:
        widget = self.page_widget(key)
        self.stack.setCurrentWidget(widget)
        self.buttons[key].setChecked(True)
        self.current = key
        self.hint.setText(self.pages[key].hint)
        return widget

    def _refresh_connection_status(self) -> None:
        # Read shared state only. Navigation never opens a port or enables driving.
        from autopark.ui.car_connection import _shared
        if _shared is None:
            return
        text, tone = _shared.status()
        source = ("Mô phỏng · " if _shared.is_sim else "Xe thật · ") if _shared.connected else ""
        self.connection_status.setText("●  " + source + text.replace("Đã kết nối · ", ""))
        self.connection_status.setToolTip(_shared.target or text)
        color = {"ok": theme.OK, "warn": theme.WARN, "bad": theme.DANGER}.get(tone, theme.TEXT_DIM)
        self.connection_status.setStyleSheet(f"color: {color};")

    def retry(self, key: str) -> QWidget:
        old = self.widgets.pop(key, None)
        if old is not None:
            self.stack.removeWidget(old)
            old.deleteLater()
        return self.show_page(key)

    # ------------------------------------------------------------------ đóng
    def closeEvent(self, event) -> None:
        """Đóng từng công cụ đã mở (dừng camera, LiDAR, ghi tệp). Công cụ nào từ chối đóng thì giữ cửa sổ."""
        for key, widget in list(self.widgets.items()):
            if isinstance(widget, ErrorPage):
                continue
            if not widget.close():
                self.show_page(key)
                event.ignore()
                return
        super().closeEvent(event)


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="run_app.py", description=__doc__.split("\n")[0])
    p.add_argument("--page", choices=[page.key for page in PAGES], default=PAGES[0].key, help="trang mở khi khởi động")
    p.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO, help="kịch bản cho trang Đỗ xe")
    p.add_argument("--host", default="", help="địa chỉ IP của Pi cho trang Quan sát xe")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    ecoqos = apply_ecoqos_policy("ui.shell")     # trước mọi việc khác (power_throttling.py)
    from autopark.ui.process_status import add_ecoqos_label

    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    app = QApplication.instance() or QApplication(sys.argv)
    window = ShellWindow(ShellOptions(args.scenario, args.host), start_page=args.page)
    window.show()
    add_ecoqos_label(window, ecoqos)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
