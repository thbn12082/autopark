"""Tái hiện mất nguồn C1 trong lúc dựng bản đồ, chỉ dùng dữ liệu và cửa sổ giả lập."""
import os
from unittest.mock import Mock
import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.fsd_2d_panel import Fsd2DPanel
from tests.test_fsd_drive import live_scans
from tests.test_review_slot_lifecycle import DeferredExecutor

def test_inflight_map_is_discarded_when_c1_epoch_changes():
    app = QApplication.instance() or QApplication([])
    fsd = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: 100.)
    window = Fsd2DPanel(fsd)
    for widget in (fsd, window):
        for timer in widget.findChildren(QTimer): timer.stop()
    picker = window.slot_picker
    picker._executor = DeferredExecutor()
    apply = Mock(return_value=False)
    window.use_real_lidar_map = apply
    scan = live_scans(1)[0]
    try:
        fsd.submit(scan, (0, 0, 0), 1, received_at=100.)
        window.receive_scan(scan, fresh=True)
        assert picker.load_recordings(['memory.npz'])
        future = picker._executor.future
        fsd.clear_scan('Giả lập nguồn cũ bị ngắt')
        fsd.submit(scan, (0, 0, 0), 2, received_at=100.)
        window.receive_scan(scan, fresh=True)
        future.set_result((object(), window.session.scenario))
        assert picker.poll()
        apply.assert_not_called()
    finally:
        window.close(); fsd.shutdown(); fsd.close(); app.processEvents()


def test_new_source_can_restart_failed_auto_map_once():
    app = QApplication.instance() or QApplication([])
    fsd = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: 100.)
    window = Fsd2DPanel(fsd)
    for widget in (fsd, window):
        for timer in widget.findChildren(QTimer): timer.stop()
    fsd.live_scans = lambda: ([], None)
    request = Mock(return_value=True)
    fsd.drive_bar.find_live = request
    scan = live_scans(1)[0]
    try:
        fsd.submit(scan, (0, 0, 0), 1, received_at=100.)
        window.receive_scan(scan, fresh=True, allow_auto_map=True)
        assert request.call_count == 1 and window._auto_map_attempted
        fsd.clear_scan('Nguồn cũ mất kết nối')
        fsd.submit(scan, (0, 0, 0), 2, received_at=100.)
        for _ in range(3): window.receive_scan(scan, fresh=True, allow_auto_map=True)
        assert request.call_count == 2
    finally:
        window.close(); fsd.shutdown(); fsd.close(); app.processEvents()


def test_same_source_scan_ticks_keep_inflight_map_valid():
    app = QApplication.instance() or QApplication([])
    fsd = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: 100.)
    window = Fsd2DPanel(fsd)
    for widget in (fsd, window):
        for timer in widget.findChildren(QTimer): timer.stop()
    picker = window.slot_picker
    picker._executor = DeferredExecutor()
    apply = Mock(return_value=False)
    window.use_real_lidar_map = apply
    scans = live_scans(2)
    try:
        fsd.submit(scans[0], (0, 0, 0), 1, received_at=100.)
        window.receive_scan(scans[0], fresh=True)
        assert picker.load_recordings(['memory.npz'])
        fsd.submit(scans[1], (0, 0, 0), 1, received_at=100.)
        window.receive_scan(scans[1], fresh=True)
        result = (object(), window.session.scenario)
        picker._executor.future.set_result(result)
        assert picker.poll()
        apply.assert_called_once_with(*result)
    finally:
        window.close(); fsd.shutdown(); fsd.close(); app.processEvents()


def test_native_close_error_keeps_connection_reserved():
    from autopark.ui.car_connection import CarConnection
    from tests.test_review_connection_lifecycle import SlowIO
    app = QApplication.instance() or QApplication([])
    connection, io = CarConnection(auto_tick=False), SlowIO()
    connection.io = io
    def fail():
        raise OSError('Cổng giả chưa đóng được')
    io.close = fail
    try:
        future = connection.request_disconnect()
        with pytest.raises(OSError):
            future.result(timeout=1)
        assert connection.disconnecting
        assert not connection.connect_to('pi', '192.0.2.2')
    finally:
        connection.timer.stop()
        connection.io = None
        app.processEvents()
