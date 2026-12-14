"""Kiểm hạ ga hữu hạn bằng số liệu và I/O giả, không mở kết nối xe thật."""
from dataclasses import replace
import json
import math

import pytest

from autopark.application.motion_bench import ThresholdBenchStep, execute_step, main
from autopark.control.startup_taper import StartupTaper, StartupTaperPlan
from autopark.transport.vehicle_io import SerialVehicleIO
from tests.test_motion_bench import IO

def sample(taper, t, v, *, seq=None, dev=None, active=True):
    ms=round(t*1000) if math.isfinite(t) else 0
    return taper.update(elapsed_s=t,measured_speed_mps=v,sequence=(ms&0xffff) if seq is None else seq,
                        device_time_ms=ms if dev is None else dev,drive_active=active)


@pytest.mark.parametrize('direction', [-1, 1])
def test_start_once_drop_once_and_never_relaunch_after_stall(direction):
    taper = StartupTaper(direction*.045, .3, StartupTaperPlan(direction*.03))
    assert sample(taper,0.,0.).command_mps == direction*.045
    for t in (.10,.12,.14):
        assert sample(taper,t,direction*.006).stage=='starting'
    assert sample(taper,.16,direction*.006).command_mps == direction*.03
    for t in (.2, .24, .28):
        decision = sample(taper,t,0.)
        assert decision.stage == 'holding' and decision.command_mps == direction*.03
    assert sample(taper,.3,0.).stage == 'stopped'
    assert sample(taper,0.,direction*.02).command_mps == 0.


@pytest.mark.parametrize('speed', [0., .005, .02])
def test_first_motion_at_timeout_cannot_extend_launch(speed):
    taper = StartupTaper(.045, .3, StartupTaperPlan(.03))
    decision = sample(taper,.22,speed)
    assert decision.stage == 'stopped' and decision.reason == 'startup_timeout'
    assert sample(taper,.24,.05) == decision


@pytest.mark.parametrize('speed,elapsed,reason', [
    (math.nan, .1, 'invalid_feedback'), (math.inf, .1, 'invalid_feedback'),
    (.01, math.nan, 'invalid_feedback'), (True, .1, 'invalid_feedback'),
    (.01, -.01, 'clock_regression'), (-.006, .1, 'wrong_direction'),
])
def test_invalid_feedback_latches_stop(speed, elapsed, reason):
    taper = StartupTaper(.045, .3, StartupTaperPlan(.03))
    decision = sample(taper,elapsed,speed)
    assert decision.reason == reason and decision.command_mps == 0.
    assert sample(taper,.2,.02) == decision


@pytest.mark.parametrize('start,hold,timeout,duration', [
    (.061,.03,.22,.3), (.045,.045,.22,.3), (.045,.05,.22,.3), (.045,0.,.22,.3),
    (.045,-.03,.22,.3), (.045,.0301,.22,.3), (.0451,.03,.22,.3),
    (.045,.03,.3,.3), (.045,.03,.22,.31), (.045,.03,.019,.3),
    (.045,.03,math.nan,.3), (.045,True,.22,.3), (.045,math.inf,.22,.3),
])
def test_invalid_plan_cannot_construct_controller(start, hold, timeout, duration):
    with pytest.raises(ValueError):
        StartupTaper(start, duration, StartupTaperPlan(hold, timeout))


def run_taper(io, direction=1, record=lambda row: None):
    io.version = '1.6'
    io.period = .02
    return execute_step(io, object(), ThresholdBenchStep(direction*.045), require_threshold=True,
                        taper_plan=StartupTaperPlan(direction*.03), clock=io.now, sleep=io.sleep, record=record)


@pytest.mark.parametrize('direction', [-1, 1])
def test_application_sends_two_levels_once_and_confirms_stop(direction):
    io = IO()
    rows = []
    result = run_taper(io, direction, rows.append)
    assert result['ok'], result
    commands = [r for r in rows if r['kind'] == 'command']
    assert commands[0]['speed_mps'] == direction*.045
    split=next(i for i,r in enumerate(commands) if r['speed_mps']==direction*.03)
    assert split>=4
    assert {r['speed_mps'] for r in commands[:split]}=={direction*.045}
    assert {r['speed_mps'] for r in commands[split:]} == {direction*.03}
    assert result['startup_confirmation']['confirmed'] and result['startup_confirmation']['span_ms']==60
    assert result['hold_command_sent'] and result['holding_response_observed']
    assert result['holding_motion_span_ms'] >= 100
    assert result['stopped_confirmed'] and io.closed and io.arm_count == 1
    assert io.actions.count('STOP') == io.actions.count('DISARM') == 1
    assert not result['physical_calibration_verified']


def test_no_movement_times_out_without_higher_command_or_restart():
    io = IO('no_motion')
    result = run_taper(io)
    assert not result['ok'] and result['taper_stop_reason'] == 'startup_timeout'
    assert not result['hold_command_sent'] and not result['pulse_complete']
    assert result['stopped_confirmed'] and io.closed and io.arm_count == 1
    assert {a[1] for a in io.actions if isinstance(a, tuple)} == {.045}


def test_motion_in_receive_batch_followed_by_zero_requires_new_continuous_window():
    class Batched(IO):
        injected = False

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled and not self.injected:
                self.injected = True
                first = replace(frames[0], speed_mps=.006, device_time_ms=frames[0].device_time_ms-10,
                                sequence=frames[0].sequence)
                self.seq += 1
                frames[0].sequence = self.seq
                frames[0].speed_mps = 0.
                return [first, *frames]
            return frames

    io = Batched()
    result = run_taper(io)
    commands = [a for a in io.actions if isinstance(a, tuple)]
    assert result['hold_command_sent'] and commands[1][1] == .045
    split=next(i for i,a in enumerate(commands) if a[1]==.03)
    assert split>=5 and all(a[1] == .03 for a in commands[split:])


@pytest.mark.parametrize('problem', ['stale','overspeed','wrong_sign','missing_speed','fault','scheduler_gap','interrupt'])
def test_faults_still_stop_once_without_commands_after_stop(problem):
    io = IO(problem)
    result = run_taper(io)
    assert not result['ok'] and result['stopped_confirmed'] and io.closed
    assert io.arm_count == 1 and io.actions.count('STOP') == io.actions.count('DISARM') == 1
    assert not any(isinstance(a, tuple) for a in io.actions[io.actions.index('STOP'):])


def test_predictive_guard_takes_priority_over_hold_decision():
    class Accelerating(IO):
        n = 0

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.enabled:
                frames[0].speed_mps = [.013, .054, .105][min(self.n, 2)]
                self.n += 1
            return frames

    result = run_taper(Accelerating())
    assert not result['hold_command_sent'] and result['anticipatory_stop']['projected_mps'] > .15
    assert not result['ok'] and result['stopped_confirmed']
    assert result['maximum_nominal_speed_mps'] == .105


def test_start_motion_does_not_count_as_sustained_hold():
    class StallsAfterTaper(IO):
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.v == .03:
                frames[0].speed_mps = 0.
            return frames

    io = StallsAfterTaper()
    result = run_taper(io)
    assert result['hold_command_sent'] and not result['holding_response_observed'] and not result['ok']
    assert result['holding_moving_samples'] == 0
    commands = [a[1] for a in io.actions if isinstance(a, tuple)]
    split=commands.index(.03)
    assert split>=4 and set(commands[:split])=={.045} and set(commands[split:])=={.03}


def test_wrong_telemetry_rate_refuses_before_arm():
    io = IO(); io.version = '1.6'; io.period = .05
    result = execute_step(io, object(), ThresholdBenchStep(.045), require_threshold=True,
                          taper_plan=StartupTaperPlan(.03), clock=io.now, sleep=io.sleep)
    assert '20 ms' in result['error'] and io.arm_count == 0 and io.closed


def test_motion_between_arm_and_first_command_is_not_treated_as_successful_start():
    class MovingAtArm(IO):
        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.arm_count and not self.enabled and 'DISARM' not in self.actions:
                frames[0].speed_mps = .01
            return frames

    result = run_taper(MovingAtArm())
    assert result['arm_attempted'] and result['commands_sent'] == 0
    assert not result['ok'] and result['stopped_confirmed']
    assert 'trước lệnh thử' in result['error']


@pytest.mark.parametrize('taper', [None, StartupTaperPlan(.03)])
def test_poll_delay_never_renews_command_after_validity(taper):
    class SlowPoll(IO):
        def poll(self, **kwargs):
            if self.enabled:
                self.t += .16
            return super().poll(**kwargs)

    io = SlowPoll(); io.version = '1.6'; io.period = .02
    result = execute_step(io, object(), ThresholdBenchStep(.045), require_threshold=True,
                          taper_plan=taper, clock=io.now, sleep=io.sleep)
    assert not result['ok'] and result['stopped_confirmed']
    assert len([a for a in io.actions if isinstance(a, tuple)]) == 1


def test_scheduler_and_poll_delays_cannot_each_consume_full_validity():
    class Delays(IO):
        def sleep(self, dt):
            super().sleep(dt + (.1 if self.enabled else 0.))

        def poll(self, **kwargs):
            if self.enabled:
                self.t += .04
            return super().poll(**kwargs)

    io = Delays()
    result = run_taper(io)
    assert not result['ok'] and result['stopped_confirmed']
    assert len([a for a in io.actions if isinstance(a, tuple)]) == 1


def test_last_command_validity_fits_remaining_pulse_time():
    io = IO()
    rows = []
    result = run_taper(io, record=lambda row: rows.append(dict(t=io.now(), **row)))
    assert result['ok']
    commands = [r for r in rows if r['kind'] == 'command']
    first = commands[0]['t']
    assert all(r['t']-first+r['validity_s'] <= .3+1e-9 for r in commands)
    assert commands[-1]['validity_s'] < .03


def test_intermittent_hold_movement_cannot_pass_as_continuous_response():
    class Intermittent(IO):
        active = 0

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and self.v == .03:
                self.active += 1
                frames[0].speed_mps = .02 if self.active % 2 else 0.
            return frames

    result = run_taper(Intermittent())
    assert result['pulse_complete'] and result['motion_observed']
    assert not result['ok'] and not result['holding_response_observed']
    assert 'ga duy trì' in result['error']


@pytest.mark.parametrize('mode,start,hold', [('forward',1455,1470), ('reverse',1545,1530)])
def test_cli_plan_does_not_open_hardware(mode, start, hold, monkeypatch, capsys):
    monkeypatch.setattr(SerialVehicleIO, 'open', lambda *a, **k: pytest.fail('Không mở xe thật'))
    assert main(['--profile','threshold','--mode',mode,'--speed-mm-s','45','--hold-speed-mm-s','30']) == 0
    result = json.loads(capsys.readouterr().out)
    assert not result['opens_connection'] and result['requested_esc_us'] == start
    assert result['hold_requested_esc_us'] == hold and not result['automatic_restart']


@pytest.mark.parametrize('args', [
    ['--hold-speed-mm-s','45'], ['--hold-speed-mm-s','0'], ['--hold-speed-mm-s','-30'],
    ['--hold-speed-mm-s','30','--startup-timeout-ms','300'],
    ['--hold-speed-mm-s','30','--telemetry-period-ms','50'],
    ['--hold-speed-mm-s','30','--profile','low-drive'],
    ['--hold-speed-mm-s','30','--mode','neutral'], ['--startup-timeout-ms','100'],
])
def test_invalid_cli_never_opens_hardware(args, monkeypatch):
    monkeypatch.setattr(SerialVehicleIO, 'open', lambda *a, **k: pytest.fail('Không mở xe thật'))
    try:
        result = main(['--profile','threshold','--mode','forward','--speed-mm-s','45', *args,
                       '--execute','--wheels-raised','--pi','unused','--out','unused'])
    except SystemExit as exc:
        result = exc.code
    assert result != 0
