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
