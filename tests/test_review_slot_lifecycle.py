"""Tác vụ nền không được ghi đè sa bàn mới hoặc cập nhật cửa sổ đã đóng."""
import copy
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtWidgets import QApplication
from autopark.ui.app import build_window
from tests.test_slot_picker_ui import SCENARIO


class DeferredExecutor:
    """Giữ công việc để test quyết định thứ tự trả kết quả, không dùng luồng hoặc thiết bị."""
    def __init__(self):
        self.future = None
        self.args = None

    def submit(self, function, *args, **kwargs):
        self.future = Future()
        self.future.set_running_or_notify_cancel()
        self.args = args
        return self.future

    def shutdown(self, **kwargs):
        pass


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    window = build_window(SCENARIO)
    window._timer.stop()
    window.slot_picker._executor = DeferredExecutor()
    yield window
    window.close()
    app.processEvents()


@pytest.mark.parametrize('operation', ['map', 'slots'])
def test_old_result_cannot_replace_same_size_new_scenario(window, operation, monkeypatch):
    picker, session = window.slot_picker, window.session
    apply = Mock(return_value=True)
    monkeypatch.setattr(window, 'use_real_lidar_map', apply)
    display = Mock()
    monkeypatch.setattr(picker, 'show', display)
    old = session.scenario
    assert picker.load_recordings(['memory.npz']) if operation == 'map' else picker.start()
    future = picker._executor.future
    replacement = copy.deepcopy(old)
    replacement.name = 'Sa bàn mới, cùng kích thước và xe'
    session.replace_scenario(replacement, session.cfg)
    future.set_result((SimpleNamespace(), old) if operation == 'map' else [])
    assert picker.poll()
    apply.assert_not_called()
    display.assert_not_called()
    assert session.scenario is replacement and not picker.busy


@pytest.mark.parametrize('operation', ['map', 'slots'])
def test_closed_picker_ignores_late_worker_and_refuses_restart(window, operation, monkeypatch):
    picker = window.slot_picker
    apply = Mock(return_value=True)
    monkeypatch.setattr(window, 'use_real_lidar_map', apply)
    display = Mock()
    monkeypatch.setattr(picker, 'show', display)
    assert picker.load_recordings(['memory.npz']) if operation == 'map' else picker.start()
    future = picker._executor.future
    picker.close()
    future.set_result((SimpleNamespace(), window.session.scenario) if operation == 'map' else [])
    assert not picker.poll()
    apply.assert_not_called()
    display.assert_not_called()
    assert not picker.start() and not picker.load_recordings(['memory.npz'])


def test_worker_receives_configuration_snapshot(window):
    picker = window.slot_picker
    assert picker.start()
    worker_cfg = picker._executor.args[1]
    assert worker_cfg == window.session.cfg
    assert worker_cfg is not window.session.cfg
