import pytest

from firmware.wheel_speed_bench.mt_speed import summarize


def samples(step=164, start=15000):
    return [dict(index=i, t_us=i * 10000, duration_us=550,
                 raw=(start + step * i) % 16384, error=0) for i in range(61)]


@pytest.mark.parametrize("step", [164, -164])
def test_mt_speed_tracks_wrap_and_signed_rotation(step):
    result = summarize(samples(step), 0, 0)
    assert result["status"] == "measured"
    assert result["average_rpm"] == pytest.approx(step * 6000 / 16384)
    assert result["equivalent_speed_m_s"] == pytest.approx(abs(step) * 100 / 16384 * .232478)
    assert not result["accuracy_calibrated"]


def test_mt_capture_rejects_sensor_errors_overflow_and_jumps():
    assert summarize(samples(), 1, 0)["status"] == "invalid_sensor_capture"
    assert summarize(samples(), 0, 1)["status"] == "invalid_sensor_capture"
    jumped = samples()
    jumped[20]["raw"] = (jumped[19]["raw"] + 8190) % 16384
    assert summarize(jumped, 0, 0)["status"] == "ambiguous_angle_jump"


def test_mt_static_capture_does_not_claim_a_measured_speed():
    result = summarize(samples(0), 0, 0)
    assert result["status"] == "insufficient_angle_change"
    assert result["average_rpm"] is None
