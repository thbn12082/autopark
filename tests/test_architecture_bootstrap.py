"""Kiểm chứng ranh giới bootstrap, quyền sở hữu và vòng đời bằng tài nguyên ngoại tuyến."""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
import math
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from autopark.bootstrap import AppServices, Page, PageBuilders, Resource, ShellOptions, build_pages
from autopark.bootstrap.pages import DEFAULT_SCENARIO, PROJECT_ROOT


@dataclass
class FakeConnection:
    connected: bool = False
    is_sim: bool = False
    target: str = ""

    def status(self):
        return "Đã kết nối · tắt lái" if self.connected else "Chưa kết nối", "ok"


class MemorySettings:
    def __init__(self):
        self.values = {"ket_noi_xe/host": "pi-da-luu"}

    def value(self, key, default=""):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


@dataclass
class BuiltPage:
    key: str
    connection: FakeConnection | None = None
    settings: MemorySettings | None = None
    scenario: Path | None = None
    host: str = ""
    saved_host: object = None
    auto_connect: bool = False


def fake_builders():
    return PageBuilders(
        parking=lambda scenario: BuiltPage("do_xe", scenario=scenario),
        connection=lambda connection, host, settings: BuiltPage("ket_noi_xe", connection, settings, host=host),
        manual=lambda connection: BuiltPage("lai_tay", connection),
        sensors=lambda connection, host, settings: BuiltPage("cam_bien_esp32", connection, settings, host=host),
        observation=lambda host, connection, saved_host, auto_connect:
            BuiltPage("quan_sat_pi", connection, host=host, saved_host=saved_host, auto_connect=auto_connect),
    )


def test_import_and_factory_registration_do_not_import_qt_or_hardware():
    script = '''
import importlib.abc
import sys
class RejectAdapters(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"PySide6", "serial", "cv2"} or fullname.startswith(("autopark.ui", "autopark.rig")):
            raise AssertionError(fullname)
sys.meta_path.insert(0, RejectAdapters())
import autopark.bootstrap
from autopark.bootstrap import desktop
from autopark.bootstrap.compat import PAGES
desktop.create_services()
desktop.desktop_page_builders()
import run_app
assert len(PAGES) == 5
'''
    result = subprocess.run([sys.executable, "-X", "utf8", "-c", script], cwd=PROJECT_ROOT,
                            capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_page_factories_are_lazy_and_simulation_never_acquires_connection():
    calls = []
    connection, settings = FakeConnection(), MemorySettings()
    services = AppServices(lambda: calls.append("connection") or Resource(connection),
                           lambda: calls.append("settings") or settings)
    pages = {page.key: page for page in build_pages(services, fake_builders())}
    assert calls == [] and services.connection_state() is None
    sim = pages["do_xe"].factory(ShellOptions(scenario=None))
    assert sim.scenario == DEFAULT_SCENARIO and sim.connection is None and calls == []
    pages["lai_tay"].factory(ShellOptions())
    assert calls == ["connection"]
    pages["cam_bien_esp32"].factory(ShellOptions())
    assert calls == ["connection", "settings"]


def test_all_vehicle_pages_share_identity_settings_and_requested_options():
    connection, settings = FakeConnection(), MemorySettings()
    services = AppServices(lambda: Resource(connection), lambda: settings)
    options = ShellOptions(host="pi-chi-dinh", auto_connect=False)
    pages = {page.key: page.factory(options) for page in build_pages(services, fake_builders())}
    assert pages["do_xe"].connection is None
    assert all(page.connection is connection for key, page in pages.items() if key != "do_xe")
    assert pages["ket_noi_xe"].settings is pages["cam_bien_esp32"].settings is settings
    observation = pages["quan_sat_pi"]
    assert observation.host == options.host and observation.auto_connect is False
    assert observation.saved_host() == "pi-da-luu"
    settings.setValue("ket_noi_xe/host", "pi-moi")
    assert observation.saved_host() == "pi-moi"
    settings.values["ket_noi_xe/host"] = 123
    assert observation.saved_host() == ""


def test_shutdown_without_resources_does_not_construct_them():
    def forbidden():
        pytest.fail("Không được dựng tài nguyên chỉ để đóng")

    services = AppServices(forbidden, forbidden)
    finished = services.shutdown()
    assert finished.done() and finished.result() is None
    assert services.shutdown() is finished


def test_owned_shutdown_is_nonblocking_idempotent_and_disallows_reopening():
    released = Future()
    calls = []
    services = AppServices(lambda: Resource(FakeConnection(), lambda: calls.append("release") or released),
                           MemorySettings)
    services.connection
    result = services.shutdown()
    assert calls == ["release"] and not result.done()
    assert services.shutdown() is result and calls == ["release"]
    assert services.connection_state() is None
    with pytest.raises(RuntimeError, match="đã đóng"):
        services.connection
    with pytest.raises(RuntimeError, match="đã đóng"):
        services.settings
    released.set_result(None)
    assert result.result() is None


def test_borrowed_shutdown_leaves_connection_available_to_its_owner():
    connection = FakeConnection(connected=True, target="địa chỉ giả")
    services = AppServices(lambda: Resource(connection), MemorySettings)
    assert services.connection is connection
    state = services.connection_state()
    assert state.connected and state.target == connection.target
    assert services.shutdown().result() is None
    assert connection.connected


def test_failed_creation_can_retry_without_replacing_a_live_resource():
    attempts = []
    connection = FakeConnection()

    def create():
        attempts.append(1)
        if len(attempts) == 1:
            raise ValueError("Lỗi dựng giả")
        return Resource(connection)

    services = AppServices(create, MemorySettings)
    with pytest.raises(ValueError, match="Lỗi dựng"):
        services.connection
    assert services.connection_state() is None
    assert services.connection is services.connection is connection and len(attempts) == 2


def test_cleanup_error_is_reported_once_without_silently_reopening():
    pending = Future()
    services = AppServices(lambda: Resource(FakeConnection(), lambda: pending), MemorySettings)
    services.connection
    result = services.shutdown()
    pending.set_exception(OSError("Lỗi đóng giả"))
    with pytest.raises(OSError, match="Lỗi đóng"):
        result.result()
    assert services.shutdown() is result


def test_default_scope_cannot_replace_connection_while_release_is_pending(monkeypatch):
    from autopark.bootstrap import desktop

    pending = Future()
    services = AppServices(lambda: Resource(FakeConnection(), lambda: pending), MemorySettings)
    services.connection
    services.shutdown()
    monkeypatch.setattr(desktop, "_default_services", services)
    with pytest.raises(RuntimeError, match="đang đóng"):
        desktop.default_services()
    pending.set_exception(OSError("Chưa nhả cổng"))
    with pytest.raises(OSError, match="Chưa nhả cổng"):
        desktop.default_services()


def test_release_adapter_stops_qt_timer_before_background_disconnect():
    from autopark.bootstrap.desktop import release_connection

    entered, proceed = threading.Event(), threading.Event()
    calls = []
    main_thread = threading.get_ident()

    class FakeTimer:
        def stop(self):
            calls.append(("stop", threading.get_ident()))

    class DisconnectingConnection:
        timer = FakeTimer()
        connecting = sensor_monitor_active = tof_overlay_active = False

        def disconnect(self):
            calls.append(("disconnect", threading.get_ident()))
            entered.set()
            assert proceed.wait(5)

    try:
        result = release_connection(DisconnectingConnection())
        assert entered.wait(2) and not result.done()
        assert calls[0] == ("stop", main_thread)
        assert calls[1][0] == "disconnect" and calls[1][1] != main_thread
    finally:
        proceed.set()
    assert result.result(timeout=2) is None


@pytest.mark.parametrize("owner", ["connector", "sensor", "tof"])
def test_release_does_not_finish_before_existing_port_owner_exits(owner):
    from autopark.bootstrap.desktop import release_connection

    entered, exited = threading.Event(), threading.Event()

    class FakeTimer:
        def stop(self):
            pass

    class RetiringConnection:
        timer = FakeTimer()

        def disconnect(self):
            pass

        def active(self, kind):
            if kind == owner:
                entered.set()
                return not exited.is_set()
            return False

        @property
        def connecting(self):
            return self.active("connector")

        @property
        def sensor_monitor_active(self):
            return self.active("sensor")

        @property
        def tof_overlay_active(self):
            return self.active("tof")

    try:
        result = release_connection(RetiringConnection())
        assert entered.wait(2) and not result.done()
    finally:
        exited.set()
    assert result.result(timeout=2) is None


def test_busy_owner_times_out_without_leaking_shutdown_thread_or_releasing_port(monkeypatch):
    from autopark.bootstrap import desktop

    workers = []
    real_thread = threading.Thread

    def track_thread(*args, **kwargs):
        worker = real_thread(*args, **kwargs)
        workers.append(worker)
        return worker

    class FakeTimer:
        stopped = False

        def stop(self):
            self.stopped = True

    class StuckConnection:
        timer = FakeTimer()
        connecting = True
        sensor_monitor_active = tof_overlay_active = False

        def disconnect(self):
            pass

    monkeypatch.setattr(desktop.threading, "Thread", track_thread)
    connection = StuckConnection()
    services = AppServices(lambda: Resource(connection, lambda: desktop.release_connection(connection, timeout_s=.02)),
                           MemorySettings)
    services.connection
    result = services.shutdown()
    assert connection.timer.stopped
    with pytest.raises(TimeoutError, match="không cấp kết nối mới"):
        result.result(timeout=2)
    for worker in workers:
        worker.join(timeout=1)
        assert not worker.is_alive()
    assert connection.connecting
    monkeypatch.setattr(desktop, "_default_services", services)
    with pytest.raises(TimeoutError, match="không cấp kết nối mới"):
        desktop.default_services()


@pytest.mark.parametrize("late_phase", ["disconnect", "final_check"])
def test_total_observed_deadline_rejects_late_completion_even_without_busy_flags(monkeypatch, late_phase):
    from autopark.bootstrap import desktop

    now = [100.0]
    monkeypatch.setattr(desktop.time, "monotonic", lambda: now[0])

    class FakeTimer:
        def stop(self):
            pass

    class LateConnection:
        timer = FakeTimer()
        sensor_monitor_active = tof_overlay_active = False

        def disconnect(self):
            if late_phase == "disconnect":
                now[0] = 106.0

        @property
        def connecting(self):
            if late_phase == "final_check":
                now[0] = 106.0
            return False

    connection = LateConnection()
    services = AppServices(lambda: Resource(connection, lambda: desktop.release_connection(connection)), MemorySettings)
    services.connection
    result = services.shutdown()
    with pytest.raises(TimeoutError, match="không cấp kết nối mới"):
        result.result(timeout=2)
    monkeypatch.setattr(desktop, "_default_services", services)
    with pytest.raises(TimeoutError, match="không cấp kết nối mới"):
        desktop.default_services()


@pytest.mark.parametrize("timeout", [math.nan, math.inf, -math.inf, 0.0, -1.0])
def test_invalid_shutdown_timeout_is_rejected_before_timer_or_worker_side_effects(monkeypatch, timeout):
    from autopark.bootstrap import desktop

    def forbidden(*args, **kwargs):
        pytest.fail("Thời hạn không hợp lệ không được dừng timer, tạo thread hoặc chạm I/O")

    class FakeTimer:
        stop = forbidden

    class UntouchedConnection:
        timer = FakeTimer()
        disconnect = forbidden

    monkeypatch.setattr(desktop.threading, "Thread", forbidden)
    with pytest.raises(ValueError, match="hữu hạn lớn hơn 0"):
        desktop.release_connection(UntouchedConnection(), timeout_s=timeout)


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_actual_connection_disconnect_uses_only_fake_io_in_worker_and_qt_signals_are_queued(qapp):
    from PySide6.QtCore import QObject, Slot, qInstallMessageHandler
    from autopark.bootstrap.desktop import release_connection
    from autopark.ui.car_connection import CarConnection

    calls, messages, received = [], [], []
    main_thread = threading.get_ident()

    class FakeIO:
        connected = True

        def stop(self):
            calls.append(("stop", threading.get_ident()))

        def disarm(self, *, timeout_s):
            calls.append(("disarm", threading.get_ident()))

        def close(self):
            calls.append(("close", threading.get_ident()))

    class FakeMonitor:
        def finish(self, reason):
            calls.append(("finish", threading.get_ident()))

    class FakeConnector:
        def cancel(self):
            calls.append(("cancel", threading.get_ident()))

        def done(self):
            return True

    class LogReceiver(QObject):
        @Slot(str)
        def receive(self, line):
            received.append((line, threading.get_ident()))

    connection, receiver = CarConnection(), LogReceiver()
    connection.logged.connect(receiver.receive)
    connection.io, connection.connector = FakeIO(), FakeConnector()
    connection.shared_sensor_monitor = FakeMonitor()
    connection.driving_allowed = True
    old_handler = qInstallMessageHandler(lambda mode, context, message: messages.append(message))
    try:
        assert connection.timer.isActive()
        result = release_connection(connection)
        assert not connection.timer.isActive()
        result.result(timeout=2)
        qapp.processEvents()
        assert [name for name, _ in calls] == ["cancel", "finish", "stop", "disarm", "close"]
        assert all(thread_id != main_thread for _, thread_id in calls)
        assert received and all(thread_id == main_thread for _, thread_id in received)
        assert not any("QObject" in message or "QTimer" in message for message in messages)
        assert not connection.connected and not connection.driving_allowed
    finally:
        qInstallMessageHandler(old_handler)
        connection.shutdown()


def test_desktop_composition_injects_the_same_link_into_actual_pages(qapp, monkeypatch):
    from autopark.bootstrap import desktop
    from autopark.ui.car_connection import CarConnection

    def forbidden(*args, **kwargs):
        pytest.fail("Phép thử không được mở thiết bị hoặc lấy singleton ngầm")

    connection = CarConnection(connector_factory=forbidden, auto_tick=False)
    monkeypatch.setattr(connection, "connect_to", forbidden)
    monkeypatch.setattr(connection, "arm", forbidden)
    monkeypatch.setattr(desktop, "default_services", forbidden)
    settings = MemorySettings()
    services = desktop.create_services(connection=connection, settings=settings)
    window = desktop.build_window(ShellOptions(auto_connect=False), services=services, start_page="ket_noi_xe")
    try:
        pages = {key: window.page_widget(key) for key in window.pages}
        assert all(page.connection is connection for key, page in pages.items() if key != "do_xe")
        assert pages["ket_noi_xe"].settings is pages["cam_bien_esp32"].settings is settings
        simulation, observer = pages["do_xe"], pages["quan_sat_pi"]
        assert simulation._shared_car_connection is None
        assert observer.link is None and observer.check_esp32 is False
        assert observer.fsd_2d.session is not simulation.session
        assert observer.fsd_beta.drive_bar.bridge.window is observer.fsd_2d
        assert not connection.connected and not connection.requested
    finally:
        window.close()
        connection.shutdown()
    assert not services.closed


def test_embedded_connection_retry_and_close_refusal_preserve_shared_owner(qapp):
    from PySide6.QtWidgets import QWidget
    from autopark.bootstrap.qt_pages import BorrowedCarConnectionPage
    from autopark.ui.car_connection import CarConnection
    from autopark.ui.shell import ShellWindow

    connection = CarConnection(auto_tick=False)
    released = []

    def release():
        released.append(connection)
        done = Future()
        done.set_result(None)
        return done

    services = AppServices(lambda: Resource(connection, release), MemorySettings)

    class RefusingPage(QWidget):
        allow_close = False

        def closeEvent(self, event):
            event.accept() if self.allow_close else event.ignore()

    pages = (Page("connection", "G", "Kết nối", "", lambda _: BorrowedCarConnectionPage(services.connection)),
             Page("refuse", "G", "Từ chối", "", lambda _: RefusingPage()))
    window = ShellWindow(pages=pages, services=services, on_closed=services.shutdown)
    try:
        first = window.widgets["connection"]
        second = window.retry("connection")
        assert first is not second and not first.timer.isActive() and released == []
        refused = window.show_page("refuse")
        assert window.retry("refuse") is refused
        assert not window.close() and window.current == "refuse" and not services.closed
        assert released == [] and "connection" not in window.widgets
        third = window.show_page("connection")
        assert third is not second and third.connection is connection and third.timer.isActive()
        refused.allow_close = True
        assert window.close() and services.closed and released == [connection]
        window.close()
        assert released == [connection]
    finally:
        refused = window.widgets.get("refuse")
        if refused is not None:
            refused.allow_close = True
        window.close()
        connection.shutdown()


def test_failed_page_retry_reuses_services_and_closes_them_only_at_shell_exit(qapp):
    from PySide6.QtWidgets import QWidget
    from autopark.ui.shell import ErrorPage, ShellWindow

    connection, settings = FakeConnection(), MemorySettings()
    calls, resources = [], []
    services = AppServices(lambda: resources.append(connection) or Resource(connection), lambda: settings)

    def factory(_):
        calls.append(services.connection)
        if len(calls) == 1:
            raise ValueError("Lỗi trang giả")
        return QWidget()

    window = ShellWindow(pages=(Page("test", "G", "Thử", "", factory),), services=services,
                         on_closed=services.shutdown)
    try:
        assert isinstance(window.widgets["test"], ErrorPage)
        assert not isinstance(window.retry("test"), ErrorPage)
        assert calls == [connection, connection] and resources == [connection] and not services.closed
    finally:
        window.close()
    assert services.closed


def test_pending_eager_callback_cannot_recreate_pages_after_close(qapp):
    from PySide6.QtWidgets import QWidget
    from autopark.ui.shell import ShellWindow

    calls = []
    window = ShellWindow(pages=(Page("a", "G", "A", "", lambda _: QWidget()),
                                Page("b", "G", "B", "", lambda _: calls.append("b") or QWidget(), eager=True)))
    window.close()
    qapp.processEvents()
    assert calls == [] and window.widgets == {}


def test_shell_status_reads_injected_scope_without_creating_a_connection(qapp):
    from PySide6.QtWidgets import QWidget
    from autopark.ui.shell import ShellWindow

    calls = []
    connection = FakeConnection(connected=True, is_sim=True, target="sim")
    services = AppServices(lambda: calls.append(1) or Resource(connection), MemorySettings)
    window = ShellWindow(pages=(Page("a", "G", "A", "", lambda _: QWidget()),), services=services)
    try:
        window._refresh_connection_status()
        assert calls == []
        services.connection
        window._refresh_connection_status()
        assert "Mô phỏng" in window.connection_status.text() and "tắt lái" in window.connection_status.text()
        assert window.connection_status.toolTip() == "sim"
    finally:
        window.close()


def test_legacy_shared_connection_returns_bootstrap_owned_identity(qapp, monkeypatch):
    from autopark.bootstrap import desktop
    from autopark.ui import car_connection

    connection = FakeConnection()
    services = AppServices(lambda: Resource(connection), MemorySettings)
    monkeypatch.setattr(desktop, "default_services", lambda: services)
    monkeypatch.setattr(car_connection, "_shared", None)
    assert car_connection.shared_connection() is services.connection is connection
    assert car_connection.shared_connection() is connection


@pytest.mark.parametrize("entry", ["bootstrap", "legacy"])
def test_legacy_cli_reaches_composition_root_with_unchanged_arguments(qapp, monkeypatch, entry):
    from autopark.bootstrap import desktop
    from autopark import power_throttling
    from autopark.ui import shell

    calls = []
    policy = object()
    monkeypatch.setattr(shell, "apply_ecoqos_policy", lambda name: policy)
    monkeypatch.setattr(power_throttling, "apply_ecoqos_policy", lambda name: policy)
    monkeypatch.setattr(desktop, "run_application",
                        lambda options, **kwargs: calls.append((options, kwargs)) or 17)
    run = desktop.run_cli if entry == "bootstrap" else shell.main
    assert run(["--page", "quan_sat_pi", "--host", "pi-gia", "--scenario", "gia.json"]) == 17
    options, extra = calls[0]
    assert options.scenario == Path("gia.json") and options.host == "pi-gia"
    assert extra == {"start_page": "quan_sat_pi", "ecoqos": policy}
