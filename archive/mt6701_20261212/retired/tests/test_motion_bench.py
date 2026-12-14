"""One-shot motor/servo preparation. Every IO below is simulated or a fake."""
from dataclasses import dataclass, replace
import math
from types import SimpleNamespace

import pytest

from autopark.application.motion_bench import BenchStep, execute_step, main
from autopark.domain.sensors import SourceStamp
from autopark.transport.protocol import State


@dataclass
class Hello:
    speed_source: str = 'mt6701'
    sensor_only: bool = False
    state: int = State.DISARMED
    firmware_version: str = '1.4'
    telemetry_period_s: float = .05


@dataclass
class Frame:
    stamp: SourceStamp
    sequence: int
    state: int = State.DISARMED
    fault: int = 0
    speed_mps: float | None = 0.
    steer_rad: float | None = 0.
    speed_ref_mps: float = 0.
    effort: float = 0.
    device_time_ms: int = 0


class IO:
    def __init__(self, problem=None):
        self.t=0.;self.last_tx_time=0.;self.connected=True;self.rearm_required=False
        self.state=State.DISARMED;self.v=0.;self.steer=0.;self.seq=0;self.frame=None
        self.actions=[];self.problem=problem;self.closed=False;self.arm_count=0
        self.last_sample=-1.;self.enabled=False
    def now(self):return self.t
    def sleep(self, dt):
        if self.enabled and self.problem=='scheduler_gap':self.t+=.8
        elif self.enabled and self.problem=='interrupt':raise KeyboardInterrupt()
        else:self.t+=dt
    def connect(self, **kwargs):
        self.actions.append('HELLO')
        return Hello(speed_source='unknown' if self.problem=='source' else 'mt6701',
                     firmware_version=getattr(self,'version','1.4'),
                     telemetry_period_s=getattr(self,'period',.05),
                     state=State.FAULT if self.problem=='initial_fault' else State.DISARMED)
    def check_limits(self, *args, **kwargs):return SimpleNamespace(ok=self.problem!='limits')
    def latest(self):return self.frame
    def events(self):return []
    def ping(self):self.actions.append('PING');self.last_tx_time=self.t
    def poll(self, **kwargs):
        if self.t-self.last_sample < getattr(self,'period',.05)-.001:return []
        self.last_sample=self.t;self.seq+=1
        seq=999 if self.problem=='duplicate_stop' and self.arm_count and not self.enabled else self.seq
        stamp=self.t-1 if self.enabled and self.problem=='stale' else self.t
        v=self.v
        if self.enabled and self.problem=='overspeed':v=.3
        if self.enabled and self.problem=='wrong_sign':v=-self.v
        if self.enabled and self.problem=='missing_speed':v=None
        if self.enabled and self.problem=='no_motion':v=0.
        fault=1 if self.enabled and self.problem=='fault' else 0
        effort=.09 if self.problem=='effort_overrun' else .02 if getattr(self,'version','1.4')=='1.5' else .1
        self.frame=Frame(SourceStamp('fake',stamp),seq,self.state,fault,v,self.steer,self.v,effort if self.v else 0.)
        self.frame.device_time_ms = round(self.t*1000)
        return [self.frame]
    def arm(self, **kwargs):
        self.actions.append('ARM');self.arm_count+=1;self.state=State.ARMED
        if self.problem=='lost_arm_ack':raise OSError('ACK lost')
    def send(self, speed, steer, **kwargs):
        self.actions.append(('COMMAND',speed,steer));self.v=speed;self.steer=steer
        self.last_tx_time=self.t;self.state=State.RUNNING;self.enabled=True
        return len(self.actions)
    def stop(self, **kwargs):
        self.actions.append('STOP');self.v=0.;self.enabled=False;self.state=State.ARMED
    def disarm(self, **kwargs):self.actions.append('DISARM');self.state=State.DISARMED
    def clear_fault(self, **kwargs):pytest.fail('Never clear a fault automatically')
    def close(self):self.closed=True


def run(io, step=None):
    return execute_step(io,object(),step or BenchStep(.03),clock=io.now,sleep=io.sleep)


@pytest.mark.parametrize('step',[BenchStep(),BenchStep(.03),BenchStep(-.03),BenchStep(steer_rad=.15)])
def test_finite_step_has_one_arm_and_confirmed_disarm(step):
    io=IO();r=run(io,step)
    assert r['ok'] and r['stopped_confirmed'] and io.closed
    assert io.arm_count==1 and io.actions.count('STOP')==io.actions.count('DISARM')==1
    assert not r['physical_calibration_verified']
    assert 1 <= len([a for a in io.actions if isinstance(a,tuple)]) <= 21
    assert io.t < 2.


@pytest.mark.parametrize('problem',['source','initial_fault','limits'])
def test_preconditions_refuse_without_arm(problem):
    io=IO(problem);r=run(io)
    assert not r['ok'] and not r['arm_attempted'] and io.arm_count==0 and io.closed
    assert 'STOP' not in io.actions and not any(isinstance(a,tuple) for a in io.actions)


@pytest.mark.parametrize('problem',['stale','overspeed','wrong_sign','missing_speed','fault','scheduler_gap','interrupt'])
def test_failure_stops_once_and_never_sends_enabled_commands_after_stop(problem):
    io=IO(problem);r=run(io)
    assert not r['ok'] and r['error'] and io.closed and io.arm_count==1
    stop=io.actions.index('STOP')
    assert 'DISARM' in io.actions[stop:]
    assert not any(isinstance(a,tuple) for a in io.actions[stop:])
    if problem=='scheduler_gap':assert len([a for a in io.actions if isinstance(a,tuple)])==1


def test_lost_arm_ack_still_attempts_disabling_outputs():
    io=IO('lost_arm_ack');r=run(io)
    assert r['arm_attempted'] and not r['ok'] and r['stopped_confirmed']
    assert io.actions.count('ARM')==1 and 'STOP' in io.actions and 'DISARM' in io.actions
    assert not any(isinstance(a,tuple) for a in io.actions)


def test_repeated_stopped_frame_is_not_three_confirmations():
    io=IO('duplicate_stop');r=run(io)
    assert not r['stopped_confirmed'] and not r['ok'] and io.t<3.


def test_no_motion_does_not_cause_an_automatic_ramp_or_second_trial():
    io=IO('no_motion');r=run(io)
    assert r['pulse_complete'] and not r['ok'] and r['stopped_confirmed']
    assert io.arm_count==1
    assert all(a[1]==.03 for a in io.actions if isinstance(a,tuple))


@pytest.mark.parametrize('kwargs',[dict(duration_s=math.inf),dict(duration_s=math.nan),dict(duration_s=1),
    dict(speed_mps=.2),dict(steer_rad=.3),dict(speed_mps=.03,steer_rad=.1),dict(validity_s=.4),
    dict(max_age_s=1),dict(speed_abort_mps=1),dict(duration_s=True)])
def test_limits_cannot_be_widened(kwargs):
    with pytest.raises(ValueError):BenchStep(**kwargs)


def test_default_cli_never_opens_io(monkeypatch,capsys):
    from autopark.transport.vehicle_io import SerialVehicleIO
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Dry run opened hardware'))
    assert main(['--mode','forward'])==0
    assert '"opens_connection": false' in capsys.readouterr().out


def test_execute_requires_known_raised_wheels_before_opening_io(monkeypatch,tmp_path):
    from autopark.transport.vehicle_io import SerialVehicleIO
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Unconfirmed setup opened hardware'))
    with pytest.raises(SystemExit):main(['--execute','--pi','example','--out',str(tmp_path/'unused')])
    assert not (tmp_path/'unused').exists()


@pytest.mark.parametrize('speed',[0.,.03,-.03])
def test_actual_protocol_and_firmware_model_execute_and_disarm(speed):
    from pathlib import Path
    from autopark.application.preflight import car_like_sim_config
    from autopark.storage.scenario_store import load_vehicle_config
    from autopark.transport.vehicle_io import SimVehicleIO
    cfg=load_vehicle_config(Path(__file__).resolve().parents[1]/'configs/vehicle_measured.json')
    sim=car_like_sim_config()
    sim=replace(sim,firmware=replace(sim.firmware,fw_minor=4,boot_hold_ms=0,close_speed_loop=False))
    inner=SimVehicleIO(cfg,sim)
    class Buffered:
        def __init__(self):self.pending=[]
        def __getattr__(self,name):return getattr(inner,name)
        def poll(self,**kwargs):
            result=self.pending+inner.poll(**kwargs);self.pending=[];return result
        def sleep(self,dt):self.pending.extend(inner.advance(dt))
    io=Buffered()
    report=execute_step(io,cfg,BenchStep(speed),clock=io.now,sleep=io.sleep)
    assert report['ok'], report
    assert report['stopped_confirmed'] and inner.firmware.state==State.DISARMED
    assert inner.latest().effort==0

@pytest.mark.parametrize('version,required',[('1.4',True),('1.5',False),('1.6',True)])
def test_bench_profile_mismatch_is_rejected_before_arm(version,required):
    io=IO();io.version=version
    result=execute_step(io,object(),BenchStep(.01),require_low_drive=required,clock=io.now,sleep=io.sleep)
    assert not result['ok'] and not result['arm_attempted'] and io.arm_count==0 and io.closed

def test_selected_low_drive_passes_explicit_arm_permission_once():
    from unittest.mock import Mock
    io=IO();io.version='1.5';io.arm=Mock(wraps=io.arm)
    result=execute_step(io,object(),BenchStep(.01),require_low_drive=True,clock=io.now,sleep=io.sleep)
    assert result['ok'] and result['stopped_confirmed']
    io.arm.assert_called_once_with(timeout_s=.5,allow_low_drive_bench=True)

def test_low_drive_effort_overrun_stops_and_disarms():
    io=IO('effort_overrun');io.version='1.5'
    result=execute_step(io,object(),BenchStep(.01),require_low_drive=True,clock=io.now,sleep=io.sleep)
    assert not result['ok'] and '80' in result['error']
    assert result['stopped_confirmed'] and io.arm_count==1
    assert io.actions.count('STOP')==1 and io.actions.count('DISARM')==1

@pytest.mark.parametrize('coast_speed,expected_ok',[(.12,True),(.2,False)])
def test_peak_metric_includes_coasting_after_stop(coast_speed,expected_ok):
    class CoastIO(IO):
        coast=3
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            # Chỉ giả lập quán tính sau STOP, không chèn chuyển động vào đoạn
            # ARMED trước lệnh motor đầu tiên.
            if frames and 'STOP' in self.actions and not self.enabled and self.coast:
                frames[0].speed_mps=coast_speed
                self.coast-=1
            return frames
    io=CoastIO();result=run(io)
    assert result['ok']==expected_ok and result['maximum_nominal_speed_mps']==coast_speed
    assert result['stopped_confirmed']


@pytest.mark.parametrize('bad', ['overspeed', 'wrong_sign', 'missing_speed', 'fault', 'effort'])
def test_bad_sample_inside_receive_batch_cannot_hide_behind_good_latest(bad):
    class BatchIO(IO):
        injected = False
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled and not self.injected:
                self.injected = True
                self.actions_at_failure = len(self.actions)
                values = {'overspeed': dict(speed_mps=.2), 'wrong_sign': dict(speed_mps=-.03),
                          'missing_speed': dict(speed_mps=None), 'fault': dict(fault=1),
                          'effort': dict(effort=.09)}[bad]
                return [replace(frames[0], sequence=frames[0].sequence - 1, **values), *frames]
            return frames
    io = BatchIO(); io.version = '1.5'
    result = execute_step(io, object(), BenchStep(.01), require_low_drive=True,
                          clock=io.now, sleep=io.sleep)
    assert io.injected and not result['ok'] and result['error']
    assert not result['pulse_complete'] and result['stopped_confirmed']
    assert not any(isinstance(a, tuple) for a in io.actions[io.actions_at_failure:])
    assert io.actions.count('STOP') == io.actions.count('DISARM') == 1


def test_overspeed_in_stop_batch_is_not_hidden_by_stationary_latest():
    class StopBatchIO(IO):
        injected = False
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and 'DISARM' in self.actions and not self.injected:
                self.injected = True
                return [replace(frames[0], speed_mps=.2), *frames]
            return frames
    io = StopBatchIO(); result = run(io)
    assert io.injected and not result['ok'] and result['stopped_confirmed']
    assert result['abort_speed_mps'] == .2


@pytest.mark.parametrize('values', [dict(fault=1), dict(speed_mps=None), dict(effort=.09)])
def test_stop_phase_fault_stays_in_result_after_stationary_recovery(values):
    class StopFaultIO(IO):
        injected = False
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and 'DISARM' in self.actions and not self.injected:
                self.injected = True
                return [replace(frames[0], **values), *frames]
            return frames
    io = StopFaultIO(); io.version = '1.5'
    result = execute_step(io, object(), BenchStep(.01), require_low_drive=True,
                          clock=io.now, sleep=io.sleep)
    assert io.injected and not result['ok'] and result['error'] and result['stopped_confirmed']


def test_acceleration_guard_stops_before_current_sample_exceeds_speed_limit():
    class Accelerating(IO):
        index = 0
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps = [.007, .113, .226][min(self.index, 2)]
                self.index += 1
            return frames
    io = Accelerating()
    report = run(io)
    assert not report['ok'] and report['stopped_confirmed']
    assert report['maximum_nominal_speed_mps'] < .15
    assert report['anticipatory_stop']['projected_mps'] > .15
    assert not any(isinstance(a, tuple) for a in io.actions[io.actions.index('STOP'):])


def test_coast_samples_are_reported_but_do_not_replace_required_pulse_samples():
    class CoastOnly(IO):
        remaining = 3
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps = 0.
            elif frames and 'DISARM' in self.actions and self.remaining:
                frames[0].speed_mps = .03
                self.remaining -= 1
            return frames
    io = CoastOnly()
    report = run(io)
    assert not report['ok'] and report['stopped_confirmed'] and not report['motion_observed']
    assert report['moving_samples'] == 0
    assert report['nonzero_speed_samples_by_phase']['stop_confirmation'] == 3
    assert '0/3' in report['error']


def test_zero_response_is_reported_separately_from_short_motion_response():
    report = run(IO('no_motion'))
    assert not report['ok'] and 'Không có mẫu tốc độ' in report['error']
    assert not any(report['nonzero_speed_samples_by_phase'].values())


def test_faster_telemetry_keeps_full_observation_durations():
    io = IO(); io.period = .02
    report = run(io)
    assert report['ok'] and report['stopped_confirmed']
    assert report['prepare_sample_requirement'] == 11
    assert report['motion_sample_requirement'] == 6
    assert report['prepare_span_ms'] >= 200
    assert report['motion_span_ms'] >= 100 and report['stopped_span_ms'] >= 100


def test_fast_short_movement_does_not_pass_with_only_three_samples():
    class Short(IO):
        active = 0
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled:
                self.active += 1
                frames[0].speed_mps = .01 if self.active <= 3 else 0.
            return frames
    io = Short(); io.period = .02
    report = run(io)
    assert not report['ok'] and report['stopped_confirmed']
    assert report['moving_samples'] == 3 and report['motion_sample_requirement'] == 6
    assert report['motion_span_ms'] < 100


def test_bad_board_clock_still_returns_failure_report_after_disarm():
    class ClockRegression(IO):
        active = 0
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled:
                self.active += 1
                frames[0].speed_mps = .01
                if self.active == 2:
                    frames[0].device_time_ms = 0
            return frames
    io = ClockRegression()
    report = run(io)
    assert not report['ok'] and report['stopped_confirmed'] and io.closed
    assert report['motion_span_ms'] is None and 'Đồng hồ' in report['error']
