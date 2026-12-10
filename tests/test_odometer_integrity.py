"""Independent distance examples; synthetic telemetry only."""
import math
from types import SimpleNamespace

import pytest

from autopark.transport.odometer import MeasuredOdometer


def sample(seq, ms, speed):
    return SimpleNamespace(sequence=seq, device_time_ms=ms, speed_mps=speed)


def test_reversal_keeps_both_halves_of_distance():
    odo = MeasuredOdometer()
    odo.update(sample(1, 0, .1))
    odo.update(sample(2, 100, -.1))
    assert odo.distance_m == pytest.approx(0)
    # Two triangles: 0.5 * 0.05 s * 0.1 m/s each.
    assert odo.travelled_m == pytest.approx(.005)


@pytest.mark.parametrize('bad', [math.nan, math.inf, -math.inf, None])
def test_invalid_speed_cannot_poison_or_bridge_distance(bad):
    odo = MeasuredOdometer()
    for args in [(1, 0, .1), (2, 100, .1), (3, 200, bad), (4, 250, .1), (5, 300, .1)]:
        odo.update(sample(*args))
    assert odo.distance_m == pytest.approx(.015)
    assert odo.travelled_m == pytest.approx(.015)


def test_delayed_older_frame_cannot_be_counted_twice():
    odo = MeasuredOdometer()
    for args in [(10, 100, .1), (12, 200, .1), (11, 150, .1), (13, 250, .1)]:
        odo.update(sample(*args))
    assert odo.distance_m == pytest.approx(.015)
    assert odo.gaps == 1


def test_sequence_and_board_clock_wrap_preserve_real_interval():
    odo = MeasuredOdometer()
    odo.update(sample(65534, 0xffffffff - 49, .1))
    odo.update(sample(1, 50, .1))  # Nontelemetry messages may consume sequence IDs.
    assert odo.distance_m == pytest.approx(.01)
    assert odo.gaps == 0
