"""One Connect click shares one fake real telemetry session and one fake Pi viewer across tabs."""
from __future__ import annotations

from dataclasses import replace
import os
import random

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from autopark.domain.sensors import SourceStamp, LidarScan
from autopark.transport.firmware_model import FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import SerialVehicleIO, SIM_FIRMWARE_DEFAULT
from autopark.ui.car_connection import CarConnection, CarConnectionPage
from autopark.ui.manual_drive import ManualDriveWindow
from autopark.ui.remote_sensor_view import RemoteSensorWindow
from autopark.ui.sensor_monitor import SensorMonitorPage
from autopark.ui.lidar_mapping import LidarMappingPage
from tests.test_remote_sensor_view import RecordingLink


def test_one_connect_click_synchronizes_manual_sensor_observer_and_mapping(tmp_path):
    app = QApplication.instance() or QApplication([])
    host = "192.0.2.101"
    clock = ManualClock()
    loop = FirmwareSerialLoopback(FirmwareModel(replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=100)), clock)
    io = SerialVehicleIO(loop, clock=clock, rng=random.Random(7))
    created = []

    class Connector:
        def __init__(self, mode, target):
            assert mode == "pi" and target == host
            created.append(self)
            self.result, self.step, self.pi_port = None, 0, "/dev/ttyACM0"
        def start(self):
            io.connect(timeout_s=1.0)
            io.wait_ready(timeout_s=2.0)
            self.result, self.step = (io, None), 4
            return self
        def done(self):
            return self.result is not None
        def cancel(self):
            io.close()

    def never(*args):
        raise AssertionError("must not open private sensor or additional ESP32 session")

    c = CarConnection(connector_factory=Connector, clock=clock, auto_tick=False)
    conn = CarConnectionPage(c, host)
    manual = ManualDriveWindow(c, clock=clock)
    sensors = SensorMonitorPage(c, host="192.0.2.99", monitor_factory=never)
    RecordingLink.made.clear()
    observer = RemoteSensorWindow("192.0.2.99", camera_count=4, link_factory=RecordingLink,
                                  connection=c, check_esp32=False, saved_host=lambda: "192.0.2.99",
                                  clock=clock, auto_connect=True)
    mapping = LidarMappingPage(host="192.0.2.99", record_root=tmp_path, clock=clock)
    mapping.set_observation_provider(lambda: observer)
    for page in (conn, manual, sensors, observer, mapping):
        page.timer.stop()
    try:
        assert observer.link is None and not RecordingLink.made and sensors.monitor is None
        conn.toggle()  # the only connection action in the test
        c.tick()
        for _ in range(8):
            loop.advance(20)
            c.tick()
        observer._sync_connection()
        assert len(created) == 1 and c.connected and c.requested and c.io is io
        assert not c.can_drive() and loop.firmware.state == State.DISARMED and io.stats.commands_sent == 0
        assert len(RecordingLink.made) == 1 and observer.link_host == host
        observer.link.state.status = "live"
        observer.link.state.scan = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0.,), (1.,))
        observer.link.state.scan_at, observer.link.state.scan_seq = clock(), 1
        observer.refresh()
        sensors.refresh()
        manual._refresh_ui(force=True)
        mapping.refresh()
        assert sensors.start_button.text() == "Đang dùng chung" and not sensors.start_button.isEnabled()
        assert sensors.host.text() == host and sensors.monitor is None
        assert sensors.firmware_text.text() != "Firmware: chưa kết nối"
        assert not manual.banner.isVisible() or c.connected
        assert manual.tele["state"].text() != "—" and not c.driving_allowed
        assert "tự đọc" in manual.telemetry_note.text() and "motor" in manual.telemetry_note.text()
        assert mapping.host.text() == host and mapping.capture_button.isEnabled()
        assert mapping.scan_preview.scan is observer.link.state.scan
        assert mapping.preview_stack.currentWidget() is mapping.scan_preview_page
        assert not mapping.paths  # live preview does not require recording
        assert len(RecordingLink.made) == len(created) == 1
        clock.advance_ms(700)  # Không có telemetry mới: tab Lái tay không được giữ số nhìn như live.
        manual._refresh_ui(force=True)
        assert manual.tele["tof"].text() == "—" and "chờ telemetry" in manual.telemetry_note.text()
        first_link = observer.link
        conn.toggle()
        observer._sync_connection()
        sensors.refresh()
        assert not c.requested and not c.connected and first_link.closed and observer.link is None
        assert sensors.rows["tof_front"][0].text() == "—"
    finally:
        for page in (mapping, observer, sensors, manual, conn):
            page.close()
        c.shutdown()
        app.processEvents()
