"""Bài quét một ARM, nhiều mức được chọn trước; tất cả I/O là giả hoặc mô phỏng."""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from autopark.application import throttle_sweep
from autopark.application.throttle_sweep import run_sweep,describe_plan,main
from autopark.application.motion_bench import execute_step,SweepBenchStep,ThresholdBenchStep
from autopark.control.throttle_sweep import ThrottleSweepPlan
from autopark.control.startup_taper import StartupTaperPlan
from autopark.evaluation.hold_stability import HoldSample
from autopark.evaluation.throttle_sweep import summarize_sweep
from autopark.transport.protocol import ParserStats
from autopark.transport.vehicle_io import LinkStats,SerialVehicleIO
from tests.test_motion_bench import IO


class SweepIO(IO):
    version='1.6'
    period=.02
    def __init__(self,problem=None):
        super().__init__(problem)
        self.stats=LinkStats()
        self.parser=SimpleNamespace(stats=ParserStats())
    def poll(self,**kwargs):
        frames=super().poll(**kwargs)
        if frames:frames[0].effort=self.v*2
        return frames


def run(io,plan=None,record=lambda row:None):
    return run_sweep(io,object(),plan or ThrottleSweepPlan(),clock=io.now,sleep=io.sleep,record=record)


def test_default_plan_is_finite_and_pwm_mapping_has_no_clipping():
    p=ThrottleSweepPlan()
    assert [x.pwm_us for x in p.levels()]==list(range(1500,1449,-5))
    assert p.duration_s==4.3 and p.max_command_mps==.05
    assert p.levels()[-1].effort_permille==100
    assert p.level_at(.3).pwm_us==1495
    assert p.level_at(.7).pwm_us==1490
    with pytest.raises(ValueError):p.level_at(p.duration_s)


def test_literal_fifty_microsecond_step_is_one_bounded_level():
    p=ThrottleSweepPlan(step_us=50)
    assert [x.pwm_us for x in p.levels()]==[1500,1450] and p.duration_s==.7


def test_positive_esc_candidate_changes_pwm_description_without_changing_velocity_sign():
    old=ThrottleSweepPlan();candidate=ThrottleSweepPlan(esc_direction=1)
    assert [x.pwm_us for x in candidate.levels()]==list(range(1500,1551,5))
    assert [x.command_mps for x in old.levels()]==[x.command_mps for x in candidate.levels()]
    assert [x.effort_permille for x in old.levels()]==[x.effort_permille for x in candidate.levels()]
    assert describe_plan(candidate)['esc_direction']==1
    assert candidate.duration_s==old.duration_s==4.3
    result=run(SweepIO(),candidate)
    assert result['ok'] and result['sweep_results'][-1]['requested_pwm_us']==1550


@pytest.mark.parametrize('direction',[0,2,-2,True,1.0,'1'])
def test_esc_direction_must_be_explicit_unit_integer(direction):
    with pytest.raises(ValueError):ThrottleSweepPlan(esc_direction=direction)


def test_cli_positive_direction_plan_is_read_only_and_accurate(capsys):
    assert main(['--esc-direction','1'])==0
    result=json.loads(capsys.readouterr().out)
    assert result['dry_run'] and not result['opens_connection']
    assert result['levels'][-1]['pwm_us']==1550 and result['esc_direction']==1


@pytest.mark.parametrize('span,step',[(100,50),(60,5),(50,1),(50,6),(50,0),(0,5),(50,100),(50,True),(50.0,5)])
def test_out_of_range_or_inexact_plan_is_rejected(span,step):
    with pytest.raises(ValueError):ThrottleSweepPlan(span,step)


@pytest.mark.parametrize('no_motion',[False,True])
def test_all_levels_run_once_and_zero_response_is_a_measurement(no_motion):
    io=SweepIO('no_motion' if no_motion else None);events=[]
    r=run(io,record=events.append)
    assert r['ok'] and r['sweep_completed'],r
    assert io.arm_count==1 and io.actions.count('STOP')==io.actions.count('DISARM')==1 and io.closed
    assert [x['index'] for x in events if x['kind']=='sweep_level']==list(range(11))
    commanded=[x[1] for x in io.actions if isinstance(x,tuple)]
    assert sorted(set(commanded))==[i/1000 for i in range(0,51,5)]
    assert commanded==sorted(commanded)
    assert r['stopped_confirmed'] and not r['physical_calibration_verified']
    assert not any(isinstance(x,tuple) for x in io.actions[io.actions.index('STOP'):])
    if no_motion:assert all(row['status']=='no_motion' for row in r['sweep_results'][1:])


@pytest.mark.parametrize('problem',['stale','overspeed','wrong_sign','missing_speed','fault','scheduler_gap','interrupt'])
def test_fault_aborts_whole_sweep_without_new_arm(problem):
    io=SweepIO(problem);r=run(io)
    assert not r['ok'] and r['stopped_confirmed'] and io.closed
    assert io.arm_count==1 and io.actions.count('STOP')==io.actions.count('DISARM')==1
    assert not any(isinstance(x,tuple) for x in io.actions[io.actions.index('STOP'):])
    assert any(row['status']=='unreached' for row in r['sweep_results'][1:])


@pytest.mark.parametrize('counter',['crc','missing','dropped','bad','link'])
def test_new_communication_error_stops_before_next_level(counter):
    class Broken(SweepIO):
        broken=False
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.v>=.02 and not self.broken:
                self.broken=True
                if counter=='crc':self.parser.stats.crc+=1
                else:setattr(self.stats,{'missing':'device_messages_missed','dropped':'telemetry_unpolled_dropped',
                    'bad':'bad_values','link':'link_errors'}[counter],1)
            return frames
    io=Broken();r=run(io)
    assert not r['ok'] and 'mất dữ liệu' in r['error'] and r['stopped_confirmed']
    assert max(a[1] for a in io.actions if isinstance(a,tuple))==.02
    assert io.arm_count==1


def test_initial_crc_counter_is_preserved_separately_from_new_errors():
    io=SweepIO();io.parser.stats.crc=1
    r=run(io)
    assert r['ok'] and r['sweep_communication_at_connect_return']['parser_errors']==1
    assert r['sweep_communication_delta']['parser_errors']==0


def test_sensor_clock_gap_cannot_hide_behind_valid_latest_speed():
    class Gap(SweepIO):
        injected=False
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.v>=.02 and not self.injected:
                self.injected=True;frames[0].device_time_ms+=20
            return frames
    io=Gap();r=run(io)
    assert not r['ok'] and 'nhịp telemetry' in r['error'] and r['stopped_confirmed']


def test_motion_in_initial_neutral_refuses_all_nonzero_commands():
    class Moving(SweepIO):
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.enabled:frames[0].speed_mps=.01
            return frames
    io=Moving();r=run(io)
    assert not r['ok'] and 'trung tính' in r['error']
    assert {a[1] for a in io.actions if isinstance(a,tuple)}=={0.}


def test_guard_stops_rising_speed_before_it_exceeds_measured_limit():
    class Rising(SweepIO):
        n=0
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.v>=.025:
                frames[0].speed_mps=[.02,.07,.12][min(self.n,2)];self.n+=1
            return frames
    io=Rising();r=run(io)
    assert not r['ok'] and r['anticipatory_stop']['projected_mps']>.15
    assert r['maximum_nominal_speed_mps']<.15 and r['stopped_confirmed']
    assert max(a[1] for a in io.actions if isinstance(a,tuple))==.025


def test_slow_progress_log_does_not_send_a_level_after_expiry():
    io=SweepIO()
    def record(row):
        if row['kind']=='sweep_level' and row['index']==2:io.t+=.2
    r=run(io,record=record)
    assert not r['ok'] and r['stopped_confirmed']
    assert max(a[1] for a in io.actions if isinstance(a,tuple))==.005


@pytest.mark.parametrize('kwargs', [dict(speed_mps=.051),dict(speed_mps=-.05),dict(duration_s=4.4),
    dict(steer_rad=.1),dict(validity_s=.2)])
def test_sweep_step_limits(kwargs):
    with pytest.raises(ValueError):SweepBenchStep(**{'speed_mps':.05,**kwargs})


@pytest.mark.parametrize('wrong', ['profile','no_plan','step','taper','mismatch','period','firmware'])
def test_wrong_mode_or_board_cannot_arm(wrong):
    io=SweepIO();plan=ThrottleSweepPlan();step=SweepBenchStep(.05)
    if wrong=='period':io.period=.05
    if wrong=='firmware':io.version='1.4'
    if wrong=='step':step=ThresholdBenchStep(.05)
    if wrong=='mismatch':step=SweepBenchStep(.04)
    r=execute_step(io,object(),step,require_threshold=wrong!='profile',
        sweep_plan=None if wrong=='no_plan' else plan,
        taper_plan=StartupTaperPlan(.03) if wrong=='taper' else None,clock=io.now,sleep=io.sleep)
    assert not r['ok'] and not r['arm_attempted'] and io.closed


def test_unreached_levels_are_not_reported_as_zero_speed():
    rows=summarize_sweep([],ThrottleSweepPlan())
    assert all(r['status']=='unreached' and r['mean_speed_mm_s'] is None for r in rows)


def test_short_partial_level_cannot_pass_as_stable():
    rows=[HoldSample(i*20,i,3,.03,.03,.06) for i in range(4)]
    r=summarize_sweep(rows,ThrottleSweepPlan())[6]
    assert r['status']=='insufficient_data' and not r['short_window_stable']


def test_cli_default_plan_and_invalid_requests_never_open_hardware(monkeypatch,capsys):
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Không mở thiết bị'))
    assert main([])==0
    assert json.loads(capsys.readouterr().out)['duration_s']==4.3
    for args in [['--span-us','100','--step-us','50'],['--step-us','3'],['--execute']]:
        with pytest.raises(SystemExit):main(args)


def test_cli_writes_all_levels_in_one_report_without_hardware(monkeypatch,tmp_path):
    io=SweepIO('no_motion');original=run_sweep
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:io)
    monkeypatch.setattr(throttle_sweep,'run_sweep',lambda io,cfg,plan,**kw:
        original(io,cfg,plan,clock=io.now,sleep=io.sleep,**kw))
    out=tmp_path/'sweep'
    assert main(['--execute','--wheels-raised','--operator-present','--pi','fake','--out',str(out)])==0
    r=json.loads((out/'result.json').read_text(encoding='utf-8'))
    assert r['sweep_completed'] and len(r['sweep_results'])==11 and io.arm_count==1
    assert (out/'levels.csv').exists() and (out/'events.jsonl').exists()


@pytest.mark.parametrize('plant',[(40,20,2.,1.5),(40,150,10.,3.),(110,20,2.,1.5)])
def test_real_protocol_and_firmware_model_stop_and_close_once(plant):
    from tools.evaluate_throttle_sweep import simulate_sweep
    result=simulate_sweep(plant)
    assert result['arm_attempts']==1 and result['command_cleanup_invariants_ok']
    assert not result['physical_acceptance']


def test_bad_sample_in_batch_cannot_hide_before_a_good_latest():
    class BadBatch(SweepIO):
        injected=False
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.v>=.02 and not self.injected:
                self.injected=True
                return [replace(frames[0],speed_mps=.2),*frames]
            return frames
    io=BadBatch();r=run(io)
    assert not r['ok'] and r['abort_speed_mps']==.2 and r['stopped_confirmed']
    assert max(a[1] for a in io.actions if isinstance(a,tuple))==.02


def test_stop_phase_errors_do_not_disappear_from_completed_result():
    class BadStop(SweepIO):
        injected=False
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and 'STOP' in self.actions and not self.injected:
                self.injected=True;self.parser.stats.crc+=1
            return frames
    r=run(BadStop())
    assert not r['sweep_completed'] and r['stopped_confirmed']
    assert r['sweep_communication_delta']['parser_errors']==1
