"""Phép kiểm duy trì 600 ms phải chọn riêng, có hạn khởi động và tự đóng phiên."""
from dataclasses import replace
import json

import pytest

from autopark.application.motion_bench import HoldBenchStep, ThresholdBenchStep, execute_step, main
from autopark.control.startup_taper import HoldCheckTaperPlan, StartupTaperPlan
from autopark.transport.vehicle_io import SerialVehicleIO
from tools.evaluate_startup_taper import simulate_case
from tests.test_motion_bench import IO


class HoldIO(IO):
    version = '1.6'
    period = .02

    def poll(self, **kwargs):
        frames = super().poll(**kwargs)
        if frames and self.problem != 'effort_overrun':
            frames[0].effort = self.v*2
        return frames


def run_hold(io, plan=None):
    return execute_step(io, object(), HoldBenchStep(.045), require_threshold=True,
                        taper_plan=plan or HoldCheckTaperPlan(.03), clock=io.now, sleep=io.sleep)


@pytest.mark.parametrize('hold', [.03,.035])
def test_separate_hold_step_completes_and_scores_stability(hold):
    io = HoldIO()
    result = run_hold(io,HoldCheckTaperPlan(hold))
    assert result['ok'], result
    assert result['hold_stability']['steady_window_pass'] and not result['physical_calibration_verified']
    assert result['hold_stability']['evaluated_span_ms'] >= 200
    assert io.arm_count == 1 and io.actions.count('STOP') == io.actions.count('DISARM') == 1
    assert result['stopped_confirmed'] and io.closed
    commands=[a[1] for a in io.actions if isinstance(a,tuple)]
    split=commands.index(hold)
    assert split>=4 and set(commands[:split])=={.045} and set(commands[split:])=={hold}


@pytest.mark.parametrize('problem', ['stale','overspeed','wrong_sign','missing_speed','fault','scheduler_gap','interrupt'])
def test_faults_never_cause_another_arm_or_enabled_command_after_stop(problem):
    io = HoldIO(problem)
    result = run_hold(io)
    assert not result['ok'] and result['stopped_confirmed'] and io.closed
    assert io.arm_count == 1 and io.actions.count('STOP') == io.actions.count('DISARM') == 1
    assert not any(isinstance(a,tuple) for a in io.actions[io.actions.index('STOP'):])


def test_no_start_caps_all_high_command_validities_to_startup_deadline():
    class NoStart(HoldIO):
        def __init__(self):
            super().__init__('no_motion'); self.sent=[]

        def send(self, speed, steer, **kwargs):
            self.sent.append((self.t,speed,kwargs['validity_s']))
            return super().send(speed,steer,**kwargs)

    io = NoStart()
    result = run_hold(io)
    assert not result['ok'] and not result['hold_command_sent']
    assert all(abs(speed)==.045 for _,speed,_ in io.sent)
    assert all(t-io.sent[0][0]+validity <= .22+1e-9 for t,_,validity in io.sent)
    assert result['stopped_confirmed'] and io.arm_count == 1


def test_oscillating_speed_fails_even_with_enough_moving_samples():
    class Oscillating(HoldIO):
        n = 0

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.v == .03:
                frames[0].speed_mps = .02 if self.n%2 else .04
                self.n += 1
            return frames

    result = run_hold(Oscillating())
    assert result['holding_response_observed'] and result['pulse_complete']
    assert not result['ok'] and result['hold_stability']['reason'] == 'speed_spread'


def test_post_stop_samples_cannot_fill_short_hold_window():
    class LateEcho(HoldIO):
        n = 0
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.v == .03:
                self.n += 1
                if self.n < 20:
                    frames[0].speed_ref_mps=.045; frames[0].effort=.09
            return frames

    result = run_hold(LateEcho())
    assert not result['ok'] and result['hold_stability']['reason'] == 'insufficient_hold_window'


@pytest.mark.parametrize('step,plan,threshold', [
    (ThresholdBenchStep(.045),HoldCheckTaperPlan(.03),True),
    (HoldBenchStep(.045),StartupTaperPlan(.03),True),
    (HoldBenchStep(.045),HoldCheckTaperPlan(.03),False),
    (HoldBenchStep(.045),HoldCheckTaperPlan(.04),True),
    (HoldBenchStep(.045),HoldCheckTaperPlan(.03,.25),True),
])
def test_wrong_mode_or_limits_refuse_before_connection(step,plan,threshold):
    io=HoldIO()
    result=execute_step(io,object(),step,taper_plan=plan,require_threshold=threshold,clock=io.now,sleep=io.sleep)
    assert not result['ok'] and not result['arm_attempted'] and 'HELLO' not in io.actions and io.closed


@pytest.mark.parametrize('kwargs', [dict(speed_mps=.046),dict(speed_mps=-.045),dict(duration_s=.601),
    dict(duration_s=.3),dict(steer_rad=.1),dict(validity_s=.2)])
def test_hold_step_cannot_widen_limits(kwargs):
    with pytest.raises(ValueError): HoldBenchStep(**{'speed_mps':.045,**kwargs})


@pytest.mark.parametrize('hold,pwm', [(30,1470),(35,1465)])
def test_hold_cli_plan_is_explicit_and_offline(hold,pwm,monkeypatch,capsys):
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Không mở thiết bị'))
    assert main(['--profile','threshold','--mode','forward','--hold-speed-mm-s',str(hold),'--check-hold'])==0
    plan=json.loads(capsys.readouterr().out)
    assert plan['plan']['duration_s']==.6 and not plan['opens_connection']
    assert plan['requested_esc_us']==1455 and plan['hold_requested_esc_us']==pwm
    assert plan['minimum_stable_span_ms']==200 and plan['startup_duration_cap_ms']==220


@pytest.mark.parametrize('args', [
    ['--profile','standard'], ['--mode','reverse'], ['--duration','.7'],
    ['--speed-mm-s','46'], ['--hold-speed-mm-s','36'], ['--startup-timeout-ms','240'],
    ['--telemetry-period-ms','50'],
])
def test_invalid_hold_cli_never_opens_hardware(args,monkeypatch):
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Không mở thiết bị'))
    try:
        result=main(['--profile','threshold','--mode','forward','--hold-speed-mm-s','30',
                     '--check-hold',*args,'--execute','--wheels-raised','--pi','unused','--out','unused'])
    except SystemExit as exc:
        result=exc.code
    assert result!=0


@pytest.mark.parametrize('hold',[30,35])
def test_protocol_and_firmware_model_reach_hold_check_and_disarm(hold):
    result=simulate_case((40,20,2.,1.5),1,hold,check_hold=True)
    assert result['commands'] and result['report']['hold_stability_check']
    assert result['command_and_cleanup_invariants_ok'] and result['report']['stopped_confirmed']
    assert not result['physical_acceptance']


@pytest.mark.parametrize('hold',[.03,.035])
def test_predictive_stop_still_precedes_long_hold_window(hold):
    class Rising(HoldIO):
        n=0
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps=[.013,.054,.105][min(self.n,2)]
                self.n+=1
            return frames
    io=Rising()
    result=run_hold(io,HoldCheckTaperPlan(hold))
    assert not result['ok'] and result['anticipatory_stop']['projected_mps']>.15
    assert result['maximum_nominal_speed_mps']<.15 and result['stopped_confirmed']
    assert io.arm_count==1


def test_hold_plan_cannot_open_hardware_without_raised_wheel_confirmation(monkeypatch,tmp_path):
    monkeypatch.setattr(SerialVehicleIO,'open',lambda *a,**k:pytest.fail('Không mở thiết bị'))
    with pytest.raises(SystemExit):
        main(['--profile','threshold','--mode','forward','--hold-speed-mm-s','30',
              '--check-hold','--execute','--pi','unused','--out',str(tmp_path/'run')])
    assert not (tmp_path/'run').exists()


def test_loss_of_motion_at_new_hold_level_is_reported_without_automatic_increase():
    class StopsUnderHold(HoldIO):
        n=0
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.v==.035:
                self.n+=1
                frames[0].speed_mps=.025 if self.n<=6 else 0.
            return frames
    io=StopsUnderHold()
    result=run_hold(io,HoldCheckTaperPlan(.035))
    assert result['hold_stability']['evaluated_span_ms']>=200
    assert not result['ok'] and result['hold_stability']['reason']=='stalled_or_wrong_direction'
    assert 'không giữ được chuyển động' in result['error']
    assert 'Chưa đủ 100 ms' not in result['error']
    commands=[a[1] for a in io.actions if isinstance(a,tuple)]
    split=commands.index(.035)
    assert split>=4 and set(commands[:split])=={.045} and set(commands[split:])=={.035}
    assert io.arm_count==1 and result['stopped_confirmed']
