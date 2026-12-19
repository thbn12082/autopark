"""Composition root của ứng dụng desktop; chỉ nơi này chọn các adapter Qt và thiết bị."""
from __future__ import annotations

from concurrent.futures import Future
import math
from pathlib import Path
import sys
import threading
import time
from typing import TYPE_CHECKING, Callable

from .pages import PageBuilders, ShellOptions, build_pages
from .services import AppServices, Resource

if TYPE_CHECKING:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QWidget
    from autopark.ui.car_connection import CarConnection
    from autopark.ui.shell import ShellWindow


SHUTDOWN_TIMEOUT_S = 5.0


def release_connection(connection: CarConnection, *, timeout_s: float = SHUTDOWN_TIMEOUT_S) -> Future[None]:
    """Dừng nhịp Qt trước khi giao riêng việc ngắt I/O cho luồng đóng.

    Chỉ gọi sau khi các trang đã đóng: không còn nơi phát lệnh hay đọc trạng thái. Giữ nguyên disconnect và
    các chốt dừng/DISARM của CarConnection. Luồng không phải daemon để tiến trình không bỏ dở việc dừng xe.
    Thời hạn bao gồm disconnect và chờ các reader nhả cổng; quá hạn báo lỗi, không coi cổng đã rảnh.
    """
    if not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("Thời hạn đóng phải là số hữu hạn lớn hơn 0.")
    deadline = time.monotonic() + timeout_s
    connection.timer.stop()
    result: Future[None] = Future()

    def check_deadline() -> None:
        if time.monotonic() >= deadline:
            raise TimeoutError("Hết thời hạn đóng kết nối: chưa xác nhận hoàn tất trong hạn; không cấp kết nối mới.")

    def release() -> None:
        try:
            connection.disconnect()
            check_deadline()
            # Hủy connector/reader chỉ phát yêu cầu đóng. Chờ chúng nhả cổng ở nền trước khi cho tạo phạm vi mới.
            while connection.connecting or connection.sensor_monitor_active:
                check_deadline()
                time.sleep(0.02)
            check_deadline()
        except BaseException as exc:
            result.set_exception(exc)
        else:
            result.set_result(None)

    threading.Thread(target=release, name="autopark-connection-release", daemon=False).start()
    return result


def create_services(*, connection: CarConnection | None = None,
                    settings: QSettings | None = None) -> AppServices[CarConnection, QSettings]:
    """Tài nguyên truyền vào được mượn; tài nguyên tự dựng thuộc phạm vi AppServices này."""
    def connection_resource():
        if connection is not None:
            return Resource(connection)
        from autopark.ui.car_connection import CarConnection

        owned = CarConnection()
        return Resource(owned, lambda: release_connection(owned))

    def settings_resource():
        if settings is not None:
            return settings
        from PySide6.QtCore import QSettings

        return QSettings("AutoPark", "AutoPark")

    return AppServices(connection_resource, settings_resource)


_default_services: AppServices | None = None


def default_services() -> AppServices:
    """Phạm vi mặc định duy nhất cho CLI cũ và app; không thay link khi link cũ còn đang đóng."""
    global _default_services
    if _default_services is not None and _default_services.closed:
        pending = _default_services.shutdown_future
        if not pending.done():
            raise RuntimeError("Kết nối cũ đang đóng; hãy chờ hoàn tất trước khi mở lại ứng dụng.")
        pending.result()
        _default_services = None
    if _default_services is None:
        from PySide6.QtWidgets import QApplication

        _default_services = create_services()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(_default_services.shutdown)
    return _default_services


def _parking(scenario: Path):
    from autopark.ui.simulation_parking import build_window

    return build_window(scenario)


def _connection(connection, host, settings):
    from .qt_pages import BorrowedCarConnectionPage

    return BorrowedCarConnectionPage(connection, host, settings=settings)


def _manual(connection):
    from autopark.ui.manual_drive import ManualDriveWindow

    return ManualDriveWindow(connection)


def _sensors(connection, host, settings):
    from autopark.ui.sensor_monitor import SensorMonitorPage

    return SensorMonitorPage(connection, host, settings=settings)


def _observation(host: str, connection: CarConnection, saved_host: Callable[[], str], auto_connect: bool):
    from autopark.ui.remote_sensor_view import RemoteSensorWindow

    # C1 và FSD 2D/3D tự giữ Session quan sát; không lấy Session hay link từ trang Đỗ xe SIM.
    return RemoteSensorWindow(host, camera_count=4, duration_s=3600.0, connection=connection,
                              check_esp32=False, saved_host=saved_host, auto_connect=auto_connect)


def desktop_page_builders() -> PageBuilders[CarConnection, QSettings, QWidget]:
    return PageBuilders(_parking, _connection, _manual, _sensors, _observation)


def build_window(options: ShellOptions | None = None, *, services: AppServices | None = None,
                 builders: PageBuilders | None = None, start_page: str | None = None,
                 owns_services: bool = False) -> ShellWindow:
    """Ghép cửa sổ thật; services được tiêm thuộc bên gọi, trừ khi chuyển quyền bằng owns_services."""
    from autopark.ui.shell import ShellWindow

    owned = services is None or owns_services
    services = services if services is not None else default_services()
    return ShellWindow(options, pages=build_pages(services, builders or desktop_page_builders()),
                       start_page=start_page, services=services,
                       on_closed=services.shutdown if owned else None)


def run_application(options: ShellOptions, *, start_page: str, ecoqos) -> int:
    from PySide6.QtWidgets import QApplication
    from autopark.ui.process_status import add_ecoqos_label

    app = QApplication.instance() or QApplication(sys.argv)
    window = build_window(options, start_page=start_page)
    window.show()
    if options.vehicle_trial:
        from autopark.ui.vehicle_trial import prepare_trial_window
        prepare_trial_window(window, options.host)
    add_ecoqos_label(window, ecoqos)
    return app.exec()


def run_cli(argv: list[str] | None = None, *, ecoqos=None) -> int:
    """Điểm vào thật: chính sách tiến trình, tham số, tài nguyên, rồi mới dựng giao diện."""
    from autopark.power_throttling import apply_ecoqos_policy
    from .cli import parse_args

    if ecoqos is None:
        ecoqos = apply_ecoqos_policy("ui.shell")
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.pi_fsd:
        from autopark.ui.pi_fsd import run_remote
        from autopark.transport.pi_console import remote_command
        return run_remote(remote_command(args.host), initial=remote_command(args.host, start_once=True))
    options = ShellOptions(args.scenario, args.host, vehicle_trial=args.thu_xe)
    return run_application(options, start_page="quan_sat_pi" if args.thu_xe else args.page, ecoqos=ecoqos)
