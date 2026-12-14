"""Bất thường sau STOP không bị mẫu cuối bằng 0 hoặc lỗi trước đó che mất."""
from dataclasses import replace

import pytest

from autopark.evaluation.hold_stability import HoldSample
from autopark.evaluation.stop_observation import summarize_stop
from tests.test_throttle_sweep import SweepIO, run


def samples(values):
    return [HoldSample(i*20, i, 1, v, 0., 0.) for i,v in enumerate(values)]


def test_recorded_post_stop_signs_and_peak_remain_signed():
    result = summarize_stop(samples([-.015, -.063, .018, -.103, -.036, .270, -.098, 0., 0.]), .045, .15)
    assert result['min_speed_mps'] == -.103 and result['max_speed_mps'] == .270
    assert result['overspeed_samples'] == 1 and result['opposite_samples'] == 5
    assert result['sign_changes'] == 4 and result['requires_review']
    assert result['first_overspeed']['sequence'] == 5
    assert result['cause'] == 'undetermined' and not result['physical_reversal_confirmed']


@pytest.mark.parametrize('direction', [-1, 1])
def test_coasting_in_commanded_direction_is_not_called_wrong(direction):
    result = summarize_stop(samples([direction*.04, direction*.01, 0.]), direction*.05, .15)
    assert not result['requires_review'] and not result['opposite_samples']


def test_invalid_values_and_duplicates_keep_honest_counts():
    rows = samples([None, float('nan'), float('inf'), -.02, 0.])
    result = summarize_stop(rows+rows, .04, .15)
    assert result['samples'] == 5 and result['valid_samples'] == 2
    assert result['flags'] == ['invalid_speed', 'opposite_to_command']


def test_missing_stop_data_does_not_invent_zero_measurements():
    result = summarize_stop([], .05, .15)
    assert result['samples'] == 0 and result['min_speed_mps'] is None
    assert result['max_speed_mps'] is None


@pytest.mark.parametrize('first_problem', [None, 'wrong_sign'])
def test_post_stop_anomalies_survive_prior_failure_and_later_standstill(first_problem):
    class BadStop(SweepIO):
        injected = False

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and 'STOP' in self.actions and not self.injected:
                self.injected = True
                frame = frames[0]
                return [replace(frame, sequence=60000, speed_mps=-.103),
                        replace(frame, sequence=60001, speed_mps=.270), *frames]
            return frames

    io = BadStop(first_problem)
    result = run(io)
    assert not result['ok'] and result['stopped_confirmed'] and io.closed
    observed = result['post_stop_observation']
    assert observed['overspeed_samples'] == observed['opposite_samples'] == 1
    assert observed['min_speed_mps'] == -.103 and observed['max_speed_mps'] == .270
    if first_problem:
        assert 'Dấu tốc độ ngược' in result['error']
    assert io.arm_count == 1 and io.actions.count('STOP') == 1
    assert not any(isinstance(a, tuple) for a in io.actions[io.actions.index('STOP'):])


def test_small_reverse_after_stop_cannot_pass_as_a_completed_sweep():
    class ReverseStop(SweepIO):
        injected = False

        def poll(self, **kwargs):
            frames = super().poll(**kwargs)
            if frames and 'STOP' in self.actions and not self.injected:
                self.injected = True
                frames[0].speed_mps = -.012
            return frames

    result = run(ReverseStop())
    assert result['pulse_complete'] and result['stopped_confirmed']
    assert not result['ok'] and not result['sweep_completed']
    assert result['post_stop_observation']['flags'] == ['opposite_to_command']
