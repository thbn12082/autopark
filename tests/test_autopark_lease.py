"""Phiên Đỗ xe mượn độc quyền kết nối chung (07/12/2026): không mở cổng thứ hai, không đóng cổng chung, Lái tay khóa."""
from __future__ import annotations

from dataclasses import replace
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from autopark.application.vehicle_link import DriveMode, VehicleLink  # noqa: E402
from autopark.transport.firmware_model import FirmwareModel  # noqa: E402
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock  # noqa: E402
from autopark.transport.protocol import State  # noqa: E402
from autopark.transport.vehicle_io import SerialVehicleIO, SIM_FIRMWARE_DEFAULT  # noqa: E402
from autopark.ui.car_connection import CarConnection  # noqa: E402

HOST = "192.0.2.77"


@pytest.fixture
def connected(qapp=None):
    QApplication.instance() or QApplication([])
    clock = ManualClock()
    loop = FirmwareSerialLoopback(FirmwareModel(replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=100)), clock)
    io = SerialVehicleIO(loop, clock=clock, rng=random.Random(5))

    class Connector:
        def __init__(self, mode, target):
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

    c = CarConnection(connector_factory=Connector, clock=clock, auto_tick=False)
    c.connect_to("pi", HOST)
    for _ in range(5):
        clock.advance_ms(20)
        c.tick()
    assert c.io is io and c.autopark_blocker() is None
    yield c, io, clock
    c.shutdown()


def test_lease_blocks_manual_drive_and_the_connection_tick(connected):
    c, io, clock = connected
    c.command_source = lambda: (0.2, 0.1)
    owner = object()
    assert c.acquire_autopark(owner) is io
    assert c.autopark_active and not c.can_arm() and not c.arm()
    assert "Đỗ xe" in c.status()[0]
    sent = io.stats.commands_sent
    tx = io.last_tx_time
    for _ in range(10):
        clock.advance_ms(20)
        c.tick()                                     # nhịp chung không gửi lệnh, không ping, không đọc mất khung
        c.send_now()
    assert io.stats.commands_sent == sent and io.last_tx_time == tx
    with pytest.raises(RuntimeError):
        c.acquire_autopark(object())                 # một chủ duy nhất
    c.release_autopark(object())                     # chủ khác không trả được
    assert c.autopark_active
    c.release_autopark(owner)
    assert not c.autopark_active and c.autopark_blocker() is None


def test_lease_refused_while_manual_driving_is_armed(connected):
    c, io, clock = connected
    assert c.arm()
    for _ in range(3):
        clock.advance_ms(20)
        c.tick()
    assert "Lái tay" in c.autopark_blocker()
    with pytest.raises(RuntimeError):
        c.acquire_autopark(object())
    c.stop()
    for _ in range(20):                              # chờ telemetry báo DISARMED
        clock.advance_ms(20)
        c.tick()
    assert c.autopark_blocker() is None


def test_borrowed_link_stops_the_car_and_releases_without_closing_the_shared_port(connected):
    c, io, clock = connected
    owner = object()
    link = VehicleLink.shared(DriveMode.VEHICLE_IO, c.acquire_autopark(owner), lambda: c.release_autopark(owner))
    assert link.borrowed and link.hardware_actuators
    assert link.release_port() is None and io.connected            # không đóng cổng chung giữa các lần chạy
    disarms = io.stats.requests_sent
    link.close()
    assert io.connected and io.transport is not None and c.io is io    # SSH chung còn nguyên
    assert io.stats.requests_sent > disarms                             # đã gửi DISARM trước khi trả
    assert not c.autopark_active and not link.borrowed


def test_disconnect_while_leased_stops_the_car(connected):
    c, io, clock = connected
    c.acquire_autopark(object())
    requests = io.stats.requests_sent
    c.disconnect()
    assert not c.autopark_active and c.io is None
    assert io.stats.requests_sent > requests                            # enable=0 + DISARM trước khi đóng


def test_parking_owner_updates_shared_sensor_history_without_a_second_poll(connected):
    from types import SimpleNamespace
    from autopark.application.vehicle_link import NoPoseSource
    from autopark.ui.main_window import MainWindow
    c, io, clock = connected
    monitor = c.shared_sensor_monitor
    owner = SimpleNamespace(_shared_car_connection=c,
                            session=SimpleNamespace(drive_mode=DriveMode.VEHICLE_IO),
                            pose_choice=lambda: "lidar_real", lidar_pose_source=NoPoseSource())
    link = MainWindow._shared_autopark_link(owner)
    before = monitor.total
    requests, commands = io.stats.requests_sent, io.stats.commands_sent
    try:
        io.transport.advance(220)  # several telemetry frames in one pending batch
        c.tick()                   # parked connection does not consume the owner's batch
        assert monitor.total == before
        link.refresh()
        assert len(link.telemetry_rows) >= 3
        assert monitor.total - before == len(link.telemetry_rows)
        assert monitor.latest_sample().seq == io.latest().sequence
        assert monitor.snapshot().age == pytest.approx(0)
        assert io.stats.requests_sent == requests and io.stats.commands_sent == commands
        assert io.poll(block=False) == []  # already consumed exactly once by parking
        link.refresh()
        assert monitor.total - before == len(link.telemetry_rows)
    finally:
        link.close()
    assert io.connected and not c.autopark_active
    total = monitor.total
    io.transport.advance(100)
    c.tick()
    assert monitor.total > total  # normal observation resumes after the lease


def test_broken_display_observer_cannot_interrupt_telemetry_or_disarm(connected):
    c, io, clock = connected
    owner = object()
    calls = []
    def broken(frames):
        calls.append(len(frames))
        raise RuntimeError("display failed")
    link = VehicleLink.shared(DriveMode.VEHICLE_IO, c.acquire_autopark(owner), lambda: c.release_autopark(owner),
                              telemetry_observer=broken)
    io.transport.advance(100)
    link.refresh()
    first = len(link.telemetry_rows)
    io.transport.advance(100)
    link.refresh()
    assert len(link.telemetry_rows) > first and len(calls) == 1
    assert any(e["code"] == "TELEMETRY_OBSERVER_ERROR" for e in link.event_rows)
    requests = io.stats.requests_sent
    link.close()
    assert io.stats.requests_sent > requests and not c.autopark_active and io.connected
