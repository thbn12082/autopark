"""Kiểm cách đọc mốc thời gian từ log và đồng hồ của công cụ, không mở thiết bị."""
import json

import pytest

from autopark.application.motion_bench import BenchStep, execute_step
from autopark.control.startup_taper import StartupTaper, StartupTaperPlan
from autopark.transport.speed_estimator import SpeedEstimator, SpeedEstimatorConfig
from tests.test_motion_bench import IO
from tools.analyse_startup_timing import analyse_trial, delta_ms


def test_default_bench_clock_uses_io_time_with_fake_sleep():
    io=IO()
    result=execute_step(io,object(),BenchStep(.03),sleep=io.sleep)
    assert result['ok'] and result['pulse_clock']=='vehicle_io'
    assert io.t<2. and io.closed


def test_command_log_separates_send_duration_from_recording_delay():
    class SlowWrite(IO):
        def send(self,*args,**kwargs):
            self.t+=.006
            return super().send(*args,**kwargs)
    io=SlowWrite(); rows=[]
    def record(row):
        rows.append(dict(host_io_time_s=io.now(),**row))
        if row['kind']=='command':io.t+=.004
    result=execute_step(io,object(),BenchStep(.03),sleep=io.sleep,record=record)
    assert result['ok'] and result['stopped_confirmed']
    commands=[x for x in rows if x['kind']=='command']
    assert commands
    for row in commands:
        assert row['send_finished_at_s']-row['send_started_at_s']==pytest.approx(.006)
        assert row['host_io_time_s']>=row['send_finished_at_s']
    for row in (x for x in rows if x['kind'] in ('stop','disarm')):
        assert row['request_finished_at_s']>=row['request_started_at_s']


def test_short_angle_step_can_make_three_moving_filtered_reports():
    estimator=SpeedEstimator(SpeedEstimatorConfig(um_per_rev=220980,direction=1))
    reported=[]
    for t in range(0,201,10):
        estimator.update(t,True,0 if t<100 else 67)
        if t%20==0:reported.append((t,estimator.speed_mm_s))
    moving=[(t,v) for t,v in reported if v>5]
    assert moving==[(100,18),(120,18),(140,18)]
    # Từ 100 ms góc đã đứng yên; báo tốc độ vẫn còn do cửa sổ 50 ms.
    taper=StartupTaper(.045,.3,StartupTaperPlan(.035))
    for t,v in reported:
        decision=taper.update(elapsed_s=t/1000,measured_speed_mps=v/1000,sequence=t//20,
                              device_time_ms=t,drive_active=True)
        assert decision.stage=='starting'
    assert not taper.confirmation['confirmed']
    assert reported[-1][1]==0


def test_analysis_keeps_host_and_board_clock_distinct(tmp_path):
    def tel(host,dev,seq,v,ref,effort):
        return dict(kind='telemetry',phase='pulse',host_io_time_s=host,device_time_ms=dev,
                    sequence=seq,speed_mps=v,speed_ref_mps=ref,effort=effort)
    events=[dict(kind='command',host_io_time_s=10.,speed_mps=.045,enable=True),
            tel(10.02,1000,1,0.,.045,.09),
            tel(10.18,1020,2,.018,.045,.09),
            dict(kind='throttle_decision',host_io_time_s=10.181,stage='holding',sample_sequence=2,elapsed_s=.175),
            dict(kind='command',host_io_time_s=10.182,speed_mps=.035,enable=True),
            tel(10.22,1040,3,.01,.035,.07),
            tel(10.22,1060,4,0.,.035,.07),
            dict(kind='stop',host_io_time_s=10.3)]
    (tmp_path/'events.jsonl').write_text('\n'.join(json.dumps(x) for x in events),encoding='utf-8')
    (tmp_path/'result.json').write_text(json.dumps(dict(plan=dict(speed_mps=.045,duration_s=.3),
        taper_plan=dict(hold_speed_mps=.035),arm_attempted=True,stopped_confirmed=True,ok=False)),encoding='utf-8')
    result=analyse_trial(tmp_path,'test')
    assert result['first_motion_host_ms']==pytest.approx(180)
    assert result['lower_request_to_echo_host_ms']==pytest.approx(38)
    assert result['full_start_to_lower_echo_board_ms']==40
    assert result['trigger_distinct_moving_samples']==1
    assert result['device_intervals_ms']==[20]


def test_delta_handles_wrap_but_rejects_clock_regression():
    assert delta_ms(4,0xfffffff0)==20
    with pytest.raises(ValueError):delta_ms(10,20)


def test_taper_decision_uses_same_session_clock_as_pulse_start():
    from autopark.application.motion_bench import HoldBenchStep
    from autopark.control.startup_taper import HoldCheckTaperPlan
    from tests.test_hold_bench import HoldIO
    io=HoldIO(); rows=[]
    result=execute_step(io,object(),HoldBenchStep(.045),require_threshold=True,
                        taper_plan=HoldCheckTaperPlan(.035),sleep=io.sleep,record=rows.append)
    assert result['ok']
    decision=next(r for r in rows if r['kind']=='throttle_decision' and r['stage']=='holding')
    sample=next(r for r in rows if r['kind']=='telemetry' and r['sequence']==decision['sample_sequence'])
    assert decision['elapsed_s']==pytest.approx(decision['decision_at_io_s']-result['pulse_started_at_io_s'])
    assert decision['sample_device_time_ms']==sample['device_time_ms']
    assert decision['sample_speed_mps']==sample['speed_mps']
