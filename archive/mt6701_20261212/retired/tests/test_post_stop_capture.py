"""Quan sát lâu sau STOP giữ đúng lệnh và không bỏ qua bất thường xuất hiện muộn."""
import pytest

from autopark.application.motion_bench import BenchStep, execute_step, main
from tests.test_motion_bench import IO


def run(io, duration):
    return execute_step(io, object(), BenchStep(.03), observe_after_stop_s=duration,
                        clock=io.now, sleep=io.sleep)


def test_observation_does_not_extend_or_repeat_motion_commands():
    short=IO();old=run(short,0.)
    long=IO();new=run(long,3.)
    assert old['ok'] and new['ok']
    commands=lambda io:[a for a in io.actions if isinstance(a,tuple)]
    assert commands(short)==commands(long)
    assert new['post_stop_observed_s']>=3 and new['post_stop_data_span_ms']>=3000
    assert long.arm_count==1 and long.actions.count('STOP')==long.actions.count('DISARM')==1
    assert not any(isinstance(a,tuple) for a in long.actions[long.actions.index('STOP'):])
    assert long.closed


@pytest.mark.parametrize('value',[-.052,.270,None])
def test_late_anomaly_remains_in_report_after_initial_standstill(value):
    class Late(IO):
        stopped_at=None
        injected=False

        def stop(self,**kwargs):
            super().stop(**kwargs);self.stopped_at=self.now()

        def poll(self,**kwargs):
            rows=super().poll(**kwargs)
            if rows and self.stopped_at is not None and self.now()-self.stopped_at>.5 and not self.injected:
                self.injected=True;rows[0].speed_mps=value
            return rows

    io=Late();result=run(io,3.)
    assert io.injected and not result['ok'] and result['stopped_confirmed']
    assert result['post_stop_observation']['requires_review']
    assert result['post_stop_observed_s']>=3 and io.arm_count==1 and io.closed


@pytest.mark.parametrize('value',[True,-1,5.01,float('nan'),float('inf'),'3'])
def test_invalid_observation_refuses_connect_and_arm(value):
    io=IO();result=run(io,value)
    assert not result['ok'] and not result['arm_attempted'] and io.closed
    assert 'HELLO' not in io.actions and 'ARM' not in io.actions


def test_dry_run_exposes_observation_without_opening_hardware(capsys):
    import json
    assert main(['--mode','forward','--profile','threshold','--speed-mm-s','45',
                 '--duration','0.3','--observe-after-stop-s','3'])==0
    r=json.loads(capsys.readouterr().out)
    assert r['observe_after_stop_s']==3 and r['requested_esc_us']==1455
    assert not r['opens_connection'] and r['plan']['duration_s']==.3
