"""Kiểm cửa sổ duy trì, không ghép mẫu sau STOP hoặc hạ tiêu chí theo dữ liệu xe."""
from dataclasses import replace
import math

import pytest

from autopark.evaluation.hold_stability import HoldSample, evaluate_hold


def samples(n=16, value=.03, direction=1):
    return [HoldSample(i*20, i, 3, direction*value, direction*.03, direction*.06) for i in range(n)]


@pytest.mark.parametrize('direction', [-1, 1])
def test_continuous_short_window_passes_without_claiming_calibration(direction):
    result = evaluate_hold(samples(direction=direction), direction*.03)
    assert result['steady_window_pass'] and result['evaluated_samples'] == 11
    assert result['evaluated_span_ms'] == 200 and result['spread_mps'] == 0
    assert not result['physical_acceptance']


def test_constant_measured_speed_is_not_compared_to_open_loop_command():
    result = evaluate_hold(samples(value=.05), .03)
    assert result['steady_window_pass'] and result['mean_speed_mps'] == .05
    assert not result['physical_acceptance']


@pytest.mark.parametrize('n', [0,4,6,10,15])
def test_short_recording_cannot_pass_even_with_many_duplicate_samples(n):
    rows = samples(n)
    repeated = [s for row in rows for s in [row]*10]
    assert not evaluate_hold(repeated, .03)['steady_window_pass']


def test_initial_transient_is_excluded_but_not_any_later_bad_sample():
    rows = samples()
    rows[:5] = [replace(s, speed_mps=.12) for s in rows[:5]]
    assert evaluate_hold(rows, .03)['steady_window_pass']
    rows.append(replace(rows[-1], sequence=16, device_time_ms=320, speed_mps=.08))
    result = evaluate_hold(rows, .03)
    assert not result['steady_window_pass'] and result['reason'] == 'speed_spread'


def test_slow_drift_fails_even_when_total_spread_is_ten_mm_s():
    rows = samples()
    rows = [replace(s, speed_mps=.025 if i<10 else .035) for i,s in enumerate(rows)]
    result = evaluate_hold(rows, .03)
    assert result['reason'] == 'speed_drift' and not result['steady_window_pass']


@pytest.mark.parametrize('bad', [0.,-.001,-.03])
def test_stall_or_reversal_is_not_hidden_by_average(bad):
    rows = samples()
    rows[10] = replace(rows[10], speed_mps=bad)
    assert evaluate_hold(rows,.03)['reason'] == 'stalled_or_wrong_direction'


@pytest.mark.parametrize('change', [dict(speed_mps=None),dict(speed_mps=math.nan),dict(speed_mps=math.inf),
    dict(effort=math.nan),dict(device_time_ms=-1),dict(sequence=True)])
def test_invalid_sample_is_not_skipped(change):
    rows = samples()
    rows[8] = replace(rows[8], **change)
    assert not evaluate_hold(rows, .03)['steady_window_pass']


@pytest.mark.parametrize('change', [dict(speed_ref_mps=.045),dict(effort=.09),dict(state=1)])
def test_hold_reference_or_state_change_cannot_start_a_new_good_window(change):
    rows = samples(30)
    rows[7] = replace(rows[7], **change)
    result = evaluate_hold(rows, .03)
    assert result['reason'] == 'hold_reference_changed' and not result['steady_window_pass']


def test_missing_frame_or_changed_duplicate_fails():
    rows = samples()
    assert evaluate_hold(rows[:7]+rows[8:],.03)['reason'] == 'sample_gap_or_clock_error'
    assert evaluate_hold(rows[:7]+[replace(rows[6],speed_mps=.04)]+rows[7:],.03)['reason'] == 'conflicting_duplicate'


def test_device_clock_wrap_is_supported():
    rows = [replace(s,device_time_ms=(0xfffffff0+s.device_time_ms)&0xffffffff) for s in samples()]
    assert evaluate_hold(rows,.03)['steady_window_pass']


@pytest.mark.parametrize('command', [0.,.036,.04,math.nan,math.inf,True])
def test_invalid_hold_command_is_refused(command):
    with pytest.raises(ValueError): evaluate_hold(samples(), command)


def test_new_hold_level_requires_matching_reference_and_effort():
    rows=[replace(s,speed_ref_mps=.035,effort=.07,speed_mps=.042) for s in samples()]
    result=evaluate_hold(rows,.035)
    assert result['steady_window_pass'] and not result['physical_acceptance']
    assert evaluate_hold(samples(),.035)['reason']=='hold_not_observed'
