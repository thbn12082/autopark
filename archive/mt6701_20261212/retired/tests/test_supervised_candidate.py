"""Kiểm ứng viên ngoại tuyến; không mở Pi, không nhận quyền chạy sàn."""
from dataclasses import replace

import pytest

from autopark.application import preflight
from autopark.transport.firmware_model import FirmwareConfig, FirmwareInputs, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError


def make_link():
    clock = ManualClock()
    config = replace(FirmwareConfig(), fw_minor=8, boot_hold_ms=0,
        close_speed_loop=False, require_speed_feedback=True, max_speed_mm_s=45,
        max_effort_permille=90, stall_effort_permille=90, deadzone_comp_permille=0,
        max_validity_ms=150, max_accel_mm_s2=1500, max_decel_mm_s2=1500,
        stop_decel_mm_s2=1500)
    board = FirmwareModel(config, now_ms=0)
    port = FirmwareSerialLoopback(board, clock,
        inputs=lambda _: FirmwareInputs(speed_valid=True, steer_valid=True))
    return SerialVehicleIO(port, clock=clock), port, board


@pytest.mark.parametrize('grant', [{}, {'allow_low_drive_bench': True},
    {'allow_threshold_bench': True}, {'allow_trace_bench': True}])
def test_candidate_cannot_arm_with_any_existing_bench_grant(grant):
    io, port, board = make_link()
    try:
        hello = io.connect()
        port.advance(10)
        io.poll(block=False)
        assert hello.supervised_candidate and not hello.bench_only
        assert hello.speed_source == 'mt6701'
        sent = list(port.written)
        with pytest.raises(VehicleIOError, match='chưa nghiệm thu'):
            io.arm(**grant)
        for speed in (0, .045, -.045):
            with pytest.raises(VehicleIOError, match='chưa nghiệm thu'):
                io.send(speed, 0)
        assert port.written == sent
        assert board.state == State.DISARMED
        io.disarm()  # Chốt chạy không được cản lệnh đưa về trạng thái an toàn.
        io.stop()
    finally:
        io.close()


def test_candidate_preflight_does_not_claim_ready_when_measurements_are_good():
    io, port, _ = make_link()
    try:
        hello = io.connect()
        frames = []
        for _ in range(30):
            io.ping()
            port.advance(20)
            frames.extend(io.poll(block=False))
        checks = {c.name: c for c in preflight.board_checks(hello, frames)}
        assert checks['Chế độ firmware'].status == preflight.MISSING
        assert 'chưa nghiệm thu' in checks['Chế độ firmware'].detail
    finally:
        io.close()
