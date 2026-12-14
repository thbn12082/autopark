"""Dự báo phải có tính nhân quả, không đếm lại mẫu và không che dữ liệu lỗi."""
import math
import pytest

from autopark.safety.speed_guard import SpeedGuard


def guard():
    return SpeedGuard(.15, horizon_s=.05, max_gap_s=.25)


@pytest.mark.parametrize('direction', [-1, 1])
def test_rising_speed_can_stop_before_measured_limit(direction):
    g = guard()
    a = g.observe(speed_mps=direction*.007, device_time_ms=1000, received_at_s=1., now_s=1.01, sequence=1)
    b = g.observe(speed_mps=direction*.113, device_time_ms=1050, received_at_s=1.05, now_s=1.06, sequence=2)
    assert not a.should_stop and b.should_stop
    assert b.measured_mps < b.limit_mps
    assert b.acceleration_mps2 == pytest.approx(2.12)


def test_repeated_sample_preserves_slope_and_accounts_for_age_only():
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)
    a = g.observe(speed_mps=.04, device_time_ms=1050, received_at_s=1.05, now_s=1.05, sequence=2)
    b = g.observe(speed_mps=.04, device_time_ms=1050, received_at_s=1.05, now_s=1.07, sequence=2)
    assert a.acceleration_mps2 == b.acceleration_mps2 == pytest.approx(.4)
    assert b.projected_mps-a.projected_mps == pytest.approx(.008)


def test_falling_speed_and_gap_do_not_reuse_old_acceleration():
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)
    g.observe(speed_mps=.05, device_time_ms=1050, received_at_s=1.05, now_s=1.05, sequence=2)
    down = g.observe(speed_mps=.03, device_time_ms=1100, received_at_s=1.1, now_s=1.1, sequence=3)
    assert down.acceleration_mps2 == 0
    with pytest.raises(ValueError, match='Khoảng lấy mẫu'):
        g.observe(speed_mps=.08, device_time_ms=1500, received_at_s=1.5, now_s=1.5, sequence=4)


def test_sequence_wrap_is_not_a_reset_of_valid_sample_time():
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=65535)
    result = g.observe(speed_mps=.03, device_time_ms=1050, received_at_s=1.05, now_s=1.05, sequence=0)
    assert result.acceleration_mps2 == pytest.approx(.2)


def test_board_clock_wrap_and_batched_receive_use_board_sampling_interval():
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=0xfffffff0, received_at_s=1., now_s=1., sequence=1)
    result = g.observe(speed_mps=.03, device_time_ms=34, received_at_s=1., now_s=1., sequence=2)
    assert result.acceleration_mps2 == pytest.approx(.2)
    assert result.projected_mps == pytest.approx(.04)


def test_duplicate_with_changed_sign_is_not_identical():
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)
    with pytest.raises(ValueError, match='trùng số'):
        g.observe(speed_mps=-.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)


@pytest.mark.parametrize('value', [math.nan, math.inf, -math.inf, True])
@pytest.mark.parametrize('key', ['speed_mps','received_at_s','now_s'])
def test_invalid_values_cannot_produce_a_prediction(key, value):
    kwargs = dict(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)
    kwargs[key] = value
    with pytest.raises(ValueError):
        guard().observe(**kwargs)


@pytest.mark.parametrize('time', [.9, 1.3])
def test_future_and_expired_samples_are_refused(time):
    with pytest.raises(ValueError):
        guard().observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=time, sequence=1)


@pytest.mark.parametrize('changes', [dict(sequence=1, speed_mps=.03), dict(sequence=2, device_time_ms=990)])
def test_conflicting_duplicate_or_regressing_clock_is_refused(changes):
    g = guard()
    g.observe(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1., sequence=1)
    kwargs = dict(speed_mps=.02, device_time_ms=1000, received_at_s=1., now_s=1.01, sequence=2)
    kwargs.update(changes)
    with pytest.raises(ValueError):
        g.observe(**kwargs)
