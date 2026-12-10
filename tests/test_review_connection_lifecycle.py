"""Đóng kết nối chậm phải giữ UI chạy và giữ quyền cổng tới khi I/O đóng xong."""
import os
import threading
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtWidgets import QApplication
from autopark.ui.car_connection import CarConnection, CarConnectionPage
from autopark.transport.protocol import State


class SlowIO:
    """I/O giả với cổng đóng theo tín hiệu của test, tuyệt đối không mở thiết bị."""
    connected = True
    rearm_required = False
    hello = None

    def __init__(self):
        self.entered, self.release, self.exited = (threading.Event() for _ in range(3))
        self.calls = []

    def latest(self):
        return SimpleNamespace(state=State.DISARMED, stamp=SimpleNamespace(t=1.))

    def stop(self):
        self.calls.append('stop')

    def disarm(self, **kwargs):
        self.calls.append('disarm')

    def close(self):
        self.calls.append('close')
        self.entered.set()
        self.release.wait(.5)
        self.connected = False
        self.exited.set()


def test_disconnect_button_returns_before_native_close_finishes(monkeypatch):
    app = QApplication.instance() or QApplication([])
    connection = CarConnection(auto_tick=False)
    page = CarConnectionPage(connection)
    page.timer.stop()
    monkeypatch.setattr(page, 'refresh', lambda: None)
    io = SlowIO()
    connection.io = io
    try:
        page.toggle()
        assert io.entered.wait(.2)
        assert not io.exited.is_set(), 'UI đã bị chặn tới khi I/O đóng xong'
        assert not connection.can_arm() and not connection.can_drive()
    finally:
        io.release.set()
        connection.disconnect()
        page.close()
        app.processEvents()


def test_pending_disconnect_blocks_new_reader_and_preserves_stop_disarm_order():
    app = QApplication.instance() or QApplication([])
    factory = Mock()
    connection = CarConnection(connector_factory=factory, auto_tick=False)
    io = SlowIO()
    connection.io, connection.driving_allowed = io, True
    try:
        future = connection.request_disconnect()
        assert io.entered.wait(.2)
        assert not future.cancel()
        assert connection.request_disconnect() is future
        assert connection.connecting and not connection.connected
        assert not connection.connect_to('pi', '192.0.2.1')
        assert not connection.reserve_tof_overlay(object())
        assert not connection.arm() and not connection.driving_allowed
        assert connection.autopark_blocker() is not None
        connection.tick()
        connection.send_now()
        factory.assert_not_called()
        assert io.calls == ['stop', 'disarm', 'close']
        io.release.set()
        future.result(timeout=1)
        assert not connection.connecting and connection.io is None
    finally:
        io.release.set()
        connection.shutdown()
        app.processEvents()


def test_lost_connection_retires_io_without_blocking_ui():
    app = QApplication.instance() or QApplication([])
    connection, io = CarConnection(auto_tick=False), SlowIO()
    connection.io = io
    try:
        connection._lost_io(io)
        assert io.entered.wait(.2) and not io.exited.is_set()
        assert not connection.connected and connection.connecting
        io.release.set()
        connection._disconnect_future.result(timeout=1)
        assert connection.lost and connection.io is None
        assert connection.status() == ('Mất kết nối', 'bad')
    finally:
        io.release.set()
        connection.shutdown()
        app.processEvents()


def test_autopark_owner_keeps_synchronous_close_and_single_io_owner():
    app = QApplication.instance() or QApplication([])
    connection, io = CarConnection(auto_tick=False), SlowIO()
    io.release.set()
    connection.io, connection._autopark_owner = io, object()
    try:
        result = connection.request_disconnect()
        assert result.done() and io.exited.is_set()
        assert io.calls == ['stop', 'disarm', 'close']
        assert connection.io is None and not connection.autopark_active
    finally:
        connection.shutdown()
        app.processEvents()


def test_failed_close_keeps_port_reserved(monkeypatch):
    app = QApplication.instance() or QApplication([])
    connection, io = CarConnection(auto_tick=False), SlowIO()
    connection.io = io
    def fail():
        raise RuntimeError('Lỗi đóng I/O giả')
    monkeypatch.setattr(io, 'close', fail)
    try:
        result = connection.request_disconnect()
        with pytest.raises(RuntimeError, match='Lỗi đóng'):
            result.result(timeout=1)
        assert connection.disconnecting and not connection.connected
        assert not connection.connect_to('pi', '192.0.2.1')
        assert not connection.arm() and not connection.reserve_tof_overlay(object())
        assert connection.status()[1] == 'bad'
    finally:
        connection.timer.stop()
        connection.io = None
        app.processEvents()
