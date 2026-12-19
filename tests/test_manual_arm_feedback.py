"""Kiểm thử click và phím thật của Qt qua cổng nối tiếp giả, không mở xe."""
from dataclasses import replace
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from autopark.transport.firmware_model import MANUAL_DRIVE_113, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError
from autopark.ui.car_connection import CarConnection
from autopark.ui.manual_drive import ManualDriveWindow


@pytest.fixture
def manual_113():
    app = QApplication.instance() or QApplication([])
    clock = ManualClock()
    board = FirmwareModel(replace(MANUAL_DRIVE_113, boot_hold_ms=0))
    port = FirmwareSerialLoopback(board, clock)
    io = SerialVehicleIO(port, clock=clock, telemetry_period_ms=50)
    conn = CarConnection(clock=clock, auto_tick=False)
    host = QWidget()
    layout = QVBoxLayout(host)
    edit = QLineEdit()
    page = ManualDriveWindow(conn, clock=clock)
    page.timer.stop()
    layout.addWidget(edit)
    layout.addWidget(page)
    host.show()
    host.activateWindow()
    app.processEvents()

    def tick(n=1):
        for _ in range(n):
            port.advance(20)
            conn.tick()
            page.tick()
            app.processEvents()
        page._refresh_ui(force=True)

    try:
        io.connect()
        io.wait_ready()
        conn.io = io
        tick(6)
        page.speed.setValue(60)
        yield page, edit, io, tick
    finally:
        page.close()
        host.close()
        conn.shutdown()
        app.processEvents()


def test_manual_throttle_keyboard_steps(manual_113):
    page, _, io, tick = manual_113
    page.setFocus()
    tick()
    before = io.stats.commands_sent
    page.speed.setValue(61)
    assert page.speed.value() == 70
    for key, values in ((Qt.Key.Key_Down, range(60,-1,-10)), (Qt.Key.Key_Up, range(10,101,10))):
        for expected in values:
            QTest.keyClick(page,key)
            assert page.speed.value() == expected
            assert page.speed_label.text() == f"{expected}%"
    assert io.stats.commands_sent == before


def test_manual_arm_click_space_echo_and_stop(manual_113):
    page, edit, io, tick = manual_113
    hits = []
    shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), page.window(), activated=lambda: hits.append(True))
    edit.setFocus()
    QTest.mouseClick(page.arm_button, Qt.MouseButton.LeftButton)
    tick(6)
    assert page.hasFocus() and page.connection.can_drive()
    assert page.arm_button.text() == "Đã bật lái" and not page.arm_button.isEnabled()
    assert io.latest().speed_ref_mps == 0 and page.connection.manual_echo() is None

    QTest.keyPress(page, Qt.Key.Key_Space)
    assert page.forward_tile.property("on") and page.connection.manual_echo() is None
    tick(12)
    assert not hits and shortcut.isEnabled()
    assert io.latest().effort == pytest.approx(0.15)
    assert page.connection.manual_echo() == io.latest().last_cmd_seq
    assert "ESP32 đã nhận +60%" in page.drive_feedback.text()
    QTest.keyRelease(page, Qt.Key.Key_Space)
    assert page.connection.manual_echo() is None
    # Nhấn lại ngay, phản hồi của lần giữ trước không được tính cho lần mới.
    QTest.keyPress(page, Qt.Key.Key_Space)
    assert page.connection.manual_echo() is None
    QTest.keyRelease(page, Qt.Key.Key_Space)
    tick(10)
    assert io.latest().effort == 0 and not page.forward_tile.property("on")
    QTest.keyClick(page, Qt.Key.Key_Escape)
    tick(5)
    assert io.latest().state == State.DISARMED and page.arm_button.isEnabled()


def test_manual_arm_error_visible_and_no_queued_throttle(manual_113, monkeypatch):
    page, _, io, tick = manual_113

    def denied():
        raise VehicleIOError("ESP32 từ chối ARM")

    with monkeypatch.context() as patch:
        patch.setattr(io, "arm", denied)
        QTest.mouseClick(page.arm_button, Qt.MouseButton.LeftButton)
        assert "ESP32 từ chối ARM" in page.drive_feedback.text()
        assert page.arm_button.isEnabled()
        QTest.keyPress(page, Qt.Key.Key_Space)
        tick(5)
        assert not page.forward_tile.property("on") and io.stats.commands_sent == 0
    QTest.mouseClick(page.arm_button, Qt.MouseButton.LeftButton)
    tick(8)
    assert not page.connection.last_arm_error and page.connection.can_drive()
    assert io.latest().speed_ref_mps == 0 and not page.drive.forward
    QTest.keyRelease(page, Qt.Key.Key_Space)
    QTest.mouseClick(page.stop_button, Qt.MouseButton.LeftButton)
    tick(5)
    assert io.latest().state == State.DISARMED


def test_manual_feedback_requires_fresh_matching_session_and_active_flag(manual_113, monkeypatch):
    from autopark.transport.protocol import TelemetryFlag

    page, _, io, tick = manual_113
    QTest.mouseClick(page.arm_button, Qt.MouseButton.LeftButton)
    tick(5)
    QTest.keyPress(page, Qt.Key.Key_Space)
    tick(8)
    t = io.latest()
    assert page.connection.manual_echo() == t.last_cmd_seq
    with monkeypatch.context() as patch:
        patch.setattr(io, "session_id", io.session_id + 1)
        assert page.connection.manual_echo() is None
    with monkeypatch.context() as patch:
        patch.setattr(io, "telemetry_fresh", lambda: False)
        assert page.connection.manual_echo() is None
    with monkeypatch.context() as patch:
        patch.setattr(io, "latest", lambda: replace(t, flags=t.flags & ~TelemetryFlag.CMD_ACTIVE))
        assert page.connection.manual_echo() is None
    QTest.keyRelease(page, Qt.Key.Key_Space)


def test_manual_typing_and_modified_space_are_not_throttle(manual_113):
    page, edit, io, tick = manual_113
    QTest.mouseClick(page.arm_button, Qt.MouseButton.LeftButton)
    tick(5)
    edit.setFocus()
    QTest.keyPress(edit, Qt.Key.Key_Space)
    tick(6)
    assert io.latest().effort == 0 and not page.drive.forward
    QTest.keyRelease(edit, Qt.Key.Key_Space)
    page.setFocus()
    QTest.keyPress(page, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    tick(6)
    assert io.latest().effort == 0 and not page.drive.forward
    QTest.keyRelease(page, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)


def test_leaving_armed_manual_page_disarms_113_before_fsd_can_borrow(manual_113):
    page, _, io, tick = manual_113
    conn = page.connection
    assert conn.arm()
    QTest.keyPress(page, Qt.Key.Key_Space)
    tick(5)
    assert io.latest().state == State.RUNNING and io.latest().speed_ref_mps > 0
    page.hide()
    for _ in range(25):
        tick()
        if io.latest().state == State.DISARMED and io.latest().effort == 0:
            break
    assert io.latest().state == State.DISARMED and io.latest().effort == 0
    assert not conn.driving_allowed and not page.drive.forward
    owner = object()
    assert conn.acquire_autopark(owner) is io
    conn.release_autopark(owner)
    assert conn.io.connected
