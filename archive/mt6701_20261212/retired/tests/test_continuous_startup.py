"""Khóa xác nhận chuyển động theo mẫu mới và đồng hồ bo, không phát lệnh thật."""
from dataclasses import replace
import pytest

from autopark.application.motion_bench import execute_step, HoldBenchStep, ThresholdBenchStep
from autopark.control.startup_taper import StartupTaper, StartupTaperPlan, HoldCheckTaperPlan
from tests.test_hold_bench import HoldIO
from tests.test_startup_taper import sample


def controller():
    return StartupTaper(.045,.6,HoldCheckTaperPlan(.035))


def test_four_distinct_contiguous_samples_are_required():
    t=controller()
    for i in range(3):
        assert sample(t,.1+i*.02,.02).stage=='starting'
    assert sample(t,.16,.02).stage=='holding'
    assert t.confirmation['samples']==4 and t.confirmation['span_ms']==60


def test_duplicate_at_later_host_time_never_builds_motion_evidence():
    t=controller()
    sample(t,.1,.02,seq=1,dev=100)
    for now in (.12,.14,.16,.18,.20):
        assert sample(t,now,.02,seq=1,dev=100).stage=='starting'
    assert t.confirmation['samples']==1
    assert sample(t,.22,.02,seq=1,dev=100).reason=='startup_timeout'


@pytest.mark.parametrize('speed,active', [(0.,True),(.005,True),(-.001,True),(.02,False)])
def test_loss_of_motion_or_start_reference_resets_window(speed,active):
    t=controller()
    sample(t,.04,.02);sample(t,.06,.02);sample(t,.08,.02)
    assert sample(t,.10,speed,active=active).stage=='starting'
    assert t.confirmation['samples']==0
    for now in (.12,.14,.16):assert sample(t,now,.02).stage=='starting'
    assert sample(t,.18,.02).stage=='holding'
    assert t.confirmation['span_ms']==60


def test_sample_gap_starts_a_new_window_instead_of_bridging_it():
    t=controller()
    sample(t,.04,.02);sample(t,.06,.02)
    assert sample(t,.10,.02).stage=='starting'
    assert t.confirmation['samples']==1
    assert sample(t,.12,.02).stage=='starting'
    assert sample(t,.14,.02).stage=='starting'
    assert sample(t,.16,.02).stage=='holding'


def test_fourth_sample_at_deadline_cannot_confirm_motion():
    t=controller()
    for now in (.16,.18,.20):assert sample(t,now,.02).stage=='starting'
    assert sample(t,.22,.02).reason=='startup_timeout'
    assert not t.confirmation['confirmed']


def test_batched_host_times_and_wrapped_device_clock_use_real_sample_span():
    t=controller()
    for i in range(4):
        decision=sample(t,.10,.02,seq=(65534+i)&0xffff,dev=(0xfffffff0+20*i)&0xffffffff)
        assert decision.stage==('holding' if i==3 else 'starting')
    assert t.confirmation['span_ms']==60


@pytest.mark.parametrize('seq,dev,speed,reason', [
    (1,100,.03,'conflicting_duplicate'),(2,100,.02,'sample_order_error'),
    (2,90,.02,'sample_order_error'),(0,120,.02,'sample_order_error'),
    (True,120,.02,'invalid_sample_identity'),(2,-1,.02,'invalid_sample_identity'),
    (2,120,-.02,'wrong_direction'),
])
def test_invalid_samples_stop_and_never_reopen_startup(seq,dev,speed,reason):
    t=controller();sample(t,.1,.02,seq=1,dev=100)
    decision=sample(t,.12,speed,seq=seq,dev=dev)
    assert decision.stage=='stopped' and decision.reason==reason
    assert sample(t,.14,.02,seq=3,dev=140).command_mps==0.


def run(io, *, short=False, record=lambda r:None):
    step=ThresholdBenchStep(.045) if short else HoldBenchStep(.045)
    plan=StartupTaperPlan(.035) if short else HoldCheckTaperPlan(.035)
    return execute_step(io,object(),step,require_threshold=True,taper_plan=plan,
                        clock=io.now,sleep=io.sleep,record=record)


def test_predictive_guard_wins_on_the_fourth_qualifying_sample():
    class Rising(HoldIO):
        n=0
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps=[.006,.006,.006,.08][min(self.n,3)];self.n+=1
            return frames
    io=Rising();result=run(io)
    assert result['anticipatory_stop']['projected_mps']>.15
    assert not result['startup_confirmation']['confirmed'] and not result['hold_command_sent']
    assert io.arm_count==1 and result['stopped_confirmed']


@pytest.mark.parametrize('last_zero',[False,True])
def test_batched_confirmation_must_still_hold_at_time_of_command(last_zero):
    class Batch(HoldIO):
        injected=False
        def poll(self,**kwargs):
            if self.enabled and not self.injected:
                self.injected=True
                count=5 if last_zero else 4
                self.t+=(count-1)*.02
                frames=super().poll(**kwargs)
                base=frames[0]
                result=[replace(base,sequence=base.sequence+i,
                    device_time_ms=base.device_time_ms-(count-1-i)*20,
                    speed_mps=0. if last_zero and i==count-1 else .02) for i in range(count)]
                self.seq=result[-1].sequence;self.frame=result[-1]
                return result
            return super().poll(**kwargs)
    io=Batch();result=run(io)
    if last_zero:
        assert not result['hold_command_sent'] and 'trước khi gửi' in result['error']
        assert len([a for a in io.actions if isinstance(a,tuple)])==1
    else:
        assert result['hold_command_sent'] and result['startup_confirmation']['confirmed']
    assert result['stopped_confirmed'] and io.arm_count==1


@pytest.mark.parametrize('short',[False,True])
def test_high_commands_expire_by_startup_deadline_without_motion(short):
    io=HoldIO('no_motion');rows=[]
    result=run(io,short=short,record=lambda row:rows.append(dict(t=io.now(),**row)))
    commands=[r for r in rows if r['kind']=='command']
    assert result['taper_stop_reason']=='startup_timeout'
    assert all(r['speed_mps']==.045 for r in commands)
    assert all(r['t']-commands[0]['t']+r['validity_s']<=.22+1e-9 for r in commands)
    assert not result['hold_command_sent'] and result['stopped_confirmed']


def test_continuous_rule_cannot_be_bypassed_by_extended_timeout():
    with pytest.raises(ValueError):StartupTaper(.045,.3,StartupTaperPlan(.035,.24))


def test_logging_delay_after_confirmation_cannot_restart_expired_short_command():
    class LateStart(HoldIO):
        started=None
        def send(self,*args,**kwargs):
            if self.started is None:self.started=self.t
            return super().send(*args,**kwargs)
        def poll(self,**kwargs):
            frames=super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps=.02 if self.t-self.started>=.119 else 0.
            return frames
    io=LateStart()
    def record(row):
        if row['kind']=='throttle_decision' and row['stage']=='holding':io.t+=.06
    result=run(io,record=record)
    assert result['startup_confirmation']['confirmed'] and not result['hold_command_sent']
    assert not result['ok'] and 'hết hạn' in result['error']
    assert {a[1] for a in io.actions if isinstance(a,tuple)}=={.045}
    assert result['stopped_confirmed'] and io.arm_count==1
