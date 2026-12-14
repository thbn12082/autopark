import math

import pytest

from autopark.control.lidar_motion import LidarMotion
from autopark.domain.types import Pose


@pytest.mark.parametrize(("speed", "yaw"), [(0.12, 0), (-0.12, math.pi / 2), (-0.12, 2.4)])
def test_signed_speed(speed, yaw):
    motion = LidarMotion()
    for i in range(7):
        t = i / 10
        result = motion.update(Pose(speed * t * math.cos(yaw),
                                    speed * t * math.sin(yaw), yaw), t)
        assert not motion.stationary
        if i >= 2:
            assert result == pytest.approx(speed)
        else:
            assert result is None


def test_idle_duplicates_and_restart():
    motion = LidarMotion()
    for i in range(5):
        pose = Pose((-1) ** i * 0.002, 0, 0)
        t = i / 10
        result = motion.update(pose, t)
        assert motion.update(pose, t) == result
        assert motion.update(pose, t - 0.000001) == result
        assert motion.stationary == (i == 4)
    assert result == 0.0
    for i in range(1, 5):
        result = motion.update(Pose(i * -0.012, 0, 0), (4 + i) / 10)
        assert result != 0.0
        assert not motion.stationary
    assert result == pytest.approx(-0.12)


def test_gap_and_invalid_samples():
    motion = LidarMotion()
    origin = Pose(0, 0, 0)
    for i in range(5):
        motion.update(origin, i / 10)
    assert motion.stationary
    assert motion.update(origin, 0.7) is None
    assert not motion.stationary
    for pose, t in [(origin, 0.6), (origin, math.nan), (Pose(1, 0, 0), 0.8),
                    (Pose(0, math.inf, 0), 0.8), (Pose(0.001, 0, 0), 0.7)]:
        with pytest.raises(ValueError):
            motion.update(pose, t)


def test_reversal_does_not_confirm_idle():
    motion = LidarMotion()
    for i in range(9):
        result = motion.update(Pose(0.012 * min(i, 8 - i), 0, 0), i / 10)
        assert result != 0.0
        assert not motion.stationary
    assert result == pytest.approx(-0.12)
