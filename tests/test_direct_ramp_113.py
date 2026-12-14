"""Đối chiếu dốc ga 1.13 trên cổng giả, không mở thiết bị thật."""
from dataclasses import replace

import pytest

from autopark.transport.firmware_model import MANUAL_DRIVE_113, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import SerialVehicleIO, compare_limits, send_manual_fraction
from tests.test_fsd_c1_drive import CFG


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("percent,peak", [(48, 120), (60, 150), (80, 200), (100, 250)])
def test_pwm_rise_only(sign, percent, peak):
    clock = ManualClock()
    board = FirmwareModel(replace(MANUAL_DRIVE_113, boot_hold_ms=0))
    port = FirmwareSerialLoopback(board, clock)
    io = SerialVehicleIO(port, clock=clock, telemetry_period_ms=20)
    try:
        hello = io.connect()
        assert io.wait_ready() == State.DISARMED
        assert hello.limits.max_accel_mps2 == 3.0
        assert io.check_limits(CFG).ok
        assert CFG.max_accel == 1.5
        io.arm()
        send_manual_fraction(io, sign * percent / 100, 0., validity_s=.20)
        for tick in range(1, 13):
            port.advance(10)
            io.poll(block=False)
            assert board.effort_permille == sign * min(30 * tick, peak)
        io.stop()
        io.disarm()
        for tick in range(1, 19):
            port.advance(10)
            io.poll(block=False)
            assert board.effort_permille == sign * max(peak - 15 * tick, 0)
        assert board.state == State.DISARMED and not board.rejects
    finally:
        io.close()


@pytest.mark.parametrize("field,bad", [
    ("max_accel_mps2", 3.001), ("max_accel_mps2", 1.5), ("max_speed_mps", .251),
    ("max_decel_mps2", 1.4), ("stop_decel_mps2", 1.4),
    ("max_steer_rad", .48), ("max_steer_rate_rad_s", 2.0),
])
def test_direct_ramp_does_not_mask_other_limit_failures(field, bad):
    clock = ManualClock()
    io = SerialVehicleIO(FirmwareSerialLoopback(FirmwareModel(MANUAL_DRIVE_113), clock), clock=clock)
    try:
        limits = io.connect().limits
        assert io.check_limits(CFG).ok
        assert compare_limits(limits, CFG).risky
        check = compare_limits(replace(limits, **{field: bad}), CFG, direct_113=True)
        assert [m.name for m in check.risky] == [field]
        assert io.stats.commands_sent == 0
    finally:
        io.close()
