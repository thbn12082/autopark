"""Threshold commissioning stays opt-in and finite; fake IO only."""
from dataclasses import replace
import json
from unittest.mock import Mock
import pytest

from autopark.application.motion_bench import BenchStep, ThresholdBenchStep, execute_step, main
from autopark.transport.firmware_model import FirmwareConfig, FirmwareInputs, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError
from autopark.transport.protocol import State
from tests.test_motion_bench import IO


def make_threshold_link():
    clock = ManualClock()
    fw = FirmwareModel(replace(FirmwareConfig(), fw_minor=6, boot_hold_ms=0, close_speed_loop=False,
        max_accel_mm_s2=1500, max_decel_mm_s2=1500, stop_decel_mm_s2=1500,
        deadzone_comp_permille=0, ff_permille_per_mps=2000, max_effort_permille=120, stall_effort_permille=120), now_ms=0)
    port = FirmwareSerialLoopback(fw, clock, inputs=lambda _: FirmwareInputs(speed_valid=True, steer_valid=True))
    return SerialVehicleIO(port, clock=clock), port, fw


@pytest.mark.parametrize('reset', ['disarm', 'connect', 'close'])
def test_threshold_grant_is_distinct_and_revoked(reset):
    io, port, fw = make_threshold_link()
    try:
        hello = io.connect()
        assert hello.threshold_bench and hello.bench_only and not hello.low_drive_bench
        assert hello.speed_source == 'mt6701'
        before = list(port.written)
        for kwargs in ({}, {'allow_low_drive_bench': True}, {'allow_threshold_bench': 1}):
            with pytest.raises(VehicleIOError): io.arm(**kwargs)
        with pytest.raises(VehicleIOError): io.send(.05, 0)
        assert port.written == before
        port.advance(10)
        io.arm(allow_threshold_bench=True)
        io.send(.06, 0)
        port.advance(100); io.poll(block=False)
        assert io.latest().effort == .12
        io.stop(); io.disarm(); port.advance(100); io.poll(block=False)
        assert fw.state == State.DISARMED and io.latest().effort == 0
        io.arm(allow_threshold_bench=True)
        getattr(io, reset)()
        before = list(port.written)
        with pytest.raises(VehicleIOError): io.send(.05, 0)
        assert port.written == before
    finally:
        io.close()


@pytest.mark.parametrize('mode,speed,pulse', [('neutral',None,1500),('forward',45,1545),
    ('forward',50,1550),('forward',55,1555),('forward',60,1560),('reverse',60,1440)])
@pytest.mark.parametrize('direction', [None, -1, 1])
def test_threshold_plan_is_offline_and_bounded(mode,speed,pulse,direction,monkeypatch,capsys):
    monkeypatch.setattr(SerialVehicleIO,'open',Mock(side_effect=AssertionError('offline only')))
    args = ['--profile','threshold','--mode',mode]
    if direction is not None: args += ['--esc-direction',str(direction)]
    if speed is not None: args += ['--speed-mm-s',str(speed)]
    assert main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan['dry_run'] and not plan['opens_connection'] and plan['required_firmware'] == '1.6'
    expected_direction = -1 if direction is None else direction
    assert plan['esc_direction'] == expected_direction
    assert plan['requested_esc_us'] == 1500 + expected_direction*(pulse-1500)
    assert abs(plan['expected_effort_permille']) <= 120
    assert plan['plan']['duration_s'] == .3
    assert plan['plan']['speed_abort_mps'] == .15 and plan['plan']['validity_s'] == .15
    assert plan['telemetry_period_ms'] == 20
    assert plan['minimum_motion_span_ms'] == 100
    assert plan['minimum_standstill_before_arm_ms'] == 200


@pytest.mark.parametrize('args', [['--mode','forward','--speed-mm-s','61'], ['--duration','.31'],
    ['--mode','left'], ['--duration','inf'], ['--duration','nan'], ['--esc-direction','0'],
    ['--telemetry-period-ms','1']])
def test_invalid_threshold_cli_stays_offline(args,monkeypatch):
    opener = Mock(side_effect=AssertionError('must not open'))
    monkeypatch.setattr(SerialVehicleIO, 'open', opener)
    try:
        result = main(['--profile','threshold',*args,'--execute','--wheels-raised','--pi','unused','--out','unused'])
    except SystemExit as exc:
        result = exc.code
    assert result != 0
    opener.assert_not_called()


@pytest.mark.parametrize('version', ['1.3','1.4','1.5','1.7'])
def test_threshold_refuses_other_firmware_before_arm(version):
    io = IO(); io.version = version
    report = execute_step(io,object(),ThresholdBenchStep(.05),require_threshold=True,clock=io.now,sleep=io.sleep)
    assert not report['ok'] and not report['arm_attempted'] and io.arm_count == 0


@pytest.mark.parametrize('problem', [None,'stale','overspeed','wrong_sign','missing_speed','fault','scheduler_gap','interrupt'])
def test_threshold_pulse_stops_once_on_completion_or_fault(problem):
    io = IO(problem); io.version = '1.6'; io.arm = Mock(wraps=io.arm)
    report = execute_step(io,object(),ThresholdBenchStep(.05),require_threshold=True,clock=io.now,sleep=io.sleep)
    assert report['ok'] == (problem is None), report
    io.arm.assert_called_once_with(timeout_s=.5,allow_threshold_bench=True)
    assert io.actions.count('STOP') == io.actions.count('DISARM') == 1
    assert not any(isinstance(a,tuple) for a in io.actions[io.actions.index('STOP'):])


@pytest.mark.parametrize('phase', ['pulse','stop'])
def test_threshold_effort_overrun_inside_batch_cannot_hide(phase):
    class Batch(IO):
        injected = False
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            eligible = self.enabled if phase == 'pulse' else 'DISARM' in self.actions
            if frames and eligible and not self.injected:
                self.injected = True
                return [replace(frames[0], effort=.121), *frames]
            return frames
    io = Batch(); io.version = '1.6'
    report = execute_step(io,object(),ThresholdBenchStep(.05),require_threshold=True,clock=io.now,sleep=io.sleep)
    assert io.injected and not report['ok'] and '120' in report['error'] and report['stopped_confirmed']


@pytest.mark.parametrize('step,low,threshold', [
    (ThresholdBenchStep(.06),False,False), (ThresholdBenchStep(.05),True,True),
    (BenchStep(.05,duration_s=.6),False,True), (BenchStep(steer_rad=.1,duration_s=.3),False,True)])
def test_wrong_step_selection_never_connects(step,low,threshold):
    io = IO(); io.version = '1.6'
    report = execute_step(io,object(),step,require_low_drive=low,require_threshold=threshold,clock=io.now,sleep=io.sleep)
    assert not report['ok'] and 'HELLO' not in io.actions and io.closed
