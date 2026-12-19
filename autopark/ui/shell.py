"""AutoPark: một cửa sổ chung cho mọi công cụ (thêm 26/11/2026).

    python run_app.py [--page do_xe|ket_noi_xe|lai_tay|cam_bien_esp32|quan_sat_pi]
                      [--scenario KỊCH_BẢN.json] [--host IP_PI]

Thanh bên trái chọn trang. Mỗi trang là một công cụ có sẵn (cửa sổ cũ nhúng vào), dựng lần đầu khi bấm tới nó:

```
AutoPark
├── Đỗ xe
│   └── Đỗ xe ............ chỉ sa bàn và xe mô phỏng, tìm ô và lập đường; Session độc lập
├── Xe thật
│   ├── Kết nối xe ....... kết nối chung tới ESP32 qua Pi cho các tab lái (ui.car_connection)
│   ├── Lái tay .......... vô lăng, Space tiến, W lùi, dùng kết nối của tab Kết nối xe (ui.manual_drive)
│   ├── Cảm biến ESP32 ... giám sát sáu cảm biến, không ARM (ui.sensor_monitor)
│   └── Quan sát xe ...... camera/C1, BEV, FSD 2D và FSD 3D; hai FSD dùng cùng Session C1 riêng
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

import traceback
from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from autopark.power_throttling import apply_ecoqos_policy
from autopark.bootstrap.cli import parse_args
from autopark.bootstrap.compat import PAGES
from autopark.bootstrap.pages import DEFAULT_SCENARIO, PROJECT_ROOT, Page, ShellOptions
from autopark.bootstrap.services import AppServices
from autopark.ui import theme

NAV_STYLE = f"""
QFrame#shellNav {{ background: #101824; border: none; border-right: 1px solid {theme.BORDER_SOFT}; }}
QFrame#shellNav QLabel {{ color: {theme.TEXT}; background: transparent; }}
QLabel#shellBrand {{ font-size: 23px; font-weight: 600; letter-spacing: -0.8px; }}
QFrame#shellSeparator {{ background: {theme.BORDER_SOFT}; border: none; }}
QPushButton#shellItem {{ background: transparent; color: {theme.TEXT_DIM}; border: 1px solid transparent; border-radius: 11px;
    text-align: left; padding: 13px 12px; font-size: 14px; }}
QPushButton#shellItem:hover {{ background: {theme.SURFACE_2}; color: {theme.TEXT}; }}
QPushButton#shellItem:checked {{ background: {theme.SELECT}; color: {theme.ACCENT}; border-color: #35517A; font-weight: 600; }}
QLabel#shellHint {{ color: {theme.TEXT_FAINT}; font-size: 11px; }}
QLabel#shellConnection {{ color: {theme.TEXT_DIM}; font-size: 13px; padding: 10px 8px;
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
                 start_page: str | None = None, services: AppServices | None = None,
                 on_closed: Callable[[], object] | None = None):
        super().__init__()
        if pages is PAGES:
            # Cầu tương thích cho ShellWindow() cũ; app chính luôn truyền danh mục đã ghép từ bootstrap.
            from autopark.bootstrap.desktop import default_services, desktop_page_builders
            from autopark.bootstrap.pages import build_pages

            if services is None:
                services = default_services()
                on_closed = on_closed or services.shutdown
            pages = build_pages(services, desktop_page_builders())
        if not pages:
            raise ValueError("Cửa sổ cần ít nhất một trang.")
        self.services = services
        self._on_closed = on_closed
        self._closed = False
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
        nav.setFixedWidth(196)
        self.nav = nav
        nav.setStyleSheet(NAV_STYLE)
        col = QVBoxLayout(nav)
        col.setContentsMargins(12, 20, 12, 16)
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
        col.addSpacing(18)
        self.buttons: dict[str, QPushButton] = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        last_group = None
        icons = {"do_xe": "route", "ket_noi_xe": "wifi", "lai_tay": "wheel",
                 "cam_bien_esp32": "sensor", "quan_sat_pi": "eye"}
        labels = {"cam_bien_esp32": "Cảm biến", "ket_noi_xe": "Kết nối xe"}
        for index, page in enumerate(pages):
            if last_group is not None and page.group != last_group:
                separator = QFrame()
                separator.setObjectName("shellSeparator")
                separator.setFixedHeight(1)
                col.addSpacing(4)
                col.addWidget(separator)
                col.addSpacing(4)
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
        self.hint.hide()  # Gợi ý nằm trong chú thích của nút điều hướng.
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
            QTimer.singleShot(0, lambda: self._build_eager_pages(eager))

    def _build_eager_pages(self, keys: list[str]) -> None:
        if not self._closed:
            for key in keys:
                self.page_widget(key)

    # ------------------------------------------------------------------ trang
    def page_widget(self, key: str) -> QWidget:
        """Trang đã dựng (dựng nếu chưa có). Lỗi khi dựng thành ErrorPage, không ném ra ngoài."""
        if self._closed:
            raise RuntimeError("Cửa sổ đã đóng; không thể dựng lại trang.")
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
        # Chỉ trang bản đồ cũ mượn nguồn quan sát; Session C1/FSD không nối với trang mô phỏng.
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
        state = self.services.connection_state() if self.services is not None else None
        if state is None:
            return
        source = ("Mô phỏng · " if state.is_sim else "Xe thật · ") if state.connected else ""
        color = {"ok": theme.OK, "warn": theme.WARN, "bad": theme.DANGER}.get(state.tone, theme.TEXT_DIM)
        key = ("●  " + source + state.text.replace("Đã kết nối · ", ""), state.target or state.text, color)
        if key == getattr(self, "_connection_display_key", None):
            return
        self._connection_display_key = key
        self.connection_status.setText(key[0])
        self.connection_status.setToolTip(key[1])
        self.connection_status.setStyleSheet(f"color: {color};")

    def retry(self, key: str) -> QWidget:
        old = self.widgets.get(key)
        if old is not None:
            if not old.close():
                return self.show_page(key)
            self._discard_page(key, old)
        return self.show_page(key)

    def _discard_page(self, key: str, widget: QWidget) -> None:
        self.widgets.pop(key, None)
        self.stack.removeWidget(widget)
        widget.deleteLater()

    # ------------------------------------------------------------------ đóng
    def closeEvent(self, event) -> None:
        """Đóng các trang trước; chỉ trả tài nguyên về chủ sở hữu khi mọi trang đồng ý đóng."""
        if self._closed:
            event.accept()
            return
        for key, widget in list(self.widgets.items()):
            if not widget.close():
                self.show_page(key)
                event.ignore()
                return
            # Trang đã đóng có thể đã dừng timer/worker; lần điều hướng sau phải dựng lại nếu trang khác từ chối.
            self._discard_page(key, widget)
        self._closed = True
        self.connection_timer.stop()
        if self._on_closed is not None:
            self._on_closed()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    ecoqos = apply_ecoqos_policy("ui.shell")     # trước mọi việc khác (power_throttling.py)
    from autopark.bootstrap.desktop import run_cli

    return run_cli(argv, ecoqos=ecoqos)


if __name__ == "__main__":
    raise SystemExit(main())
