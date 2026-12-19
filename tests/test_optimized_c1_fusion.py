import math

import pytest

from autopark.control.imu_motion import GyroMotion
from autopark.control.lidar_motion import LidarMotion
from autopark.domain.types import Pose


def test_step_and_jitter():
    motion = LidarMotion()
    for i in range(6):
        x = .008 * min(i, 3) + .022 * max(i - 3, 0)
        speed = motion.update(Pose(x, 0, 0), i / 10)
    assert speed == pytest.approx(.22)
    motion.reset()
    errors = []
    for i in range(30):
        x = .012 * i + (-1) ** i * .002
        speed = motion.update(Pose(x, 0, 0), i / 10)
        if i >= 8:
            errors.append(abs(speed - .12))
    assert max(errors) < .004


@pytest.mark.parametrize('v', [.12, -.12])
def test_gyro_arc_and_dropout(v):
    gyro = GyroMotion()
    for i in range(11):
        gyro.add(i * .02, i * 20, 1.5)
    motion = LidarMotion(gyro_delta=gyro.angle)
    for i in range(3):
        t = i / 10
        a = 1.5 * t
        pose = Pose(v * math.sin(a) / 1.5, v * (1 - math.cos(a)) / 1.5, a)
        speed = motion.update(pose, t)
    assert speed == pytest.approx(v)
    assert motion.update(pose, .5) is None
    assert not motion.stationary
    for i in range(1, 5):
        speed = motion.update(pose, .5 + i / 10)
    assert speed == 0.0
    assert motion.stationary


def test_ekf_reduces_heading_jitter_and_resets():
    from autopark.control.lidar_fusion import C1GyroEkf
    ekf = C1GyroEkf()
    for k in range(15):
        t = k*.1
        p = Pose(.08*t, 0., (-1)**k * .005)
        ekf.update(p, t, .08, lambda *_: 0.)
        if k >= 2:
            stamp, raw, filtered = ekf.origin
            assert raw == p and stamp == t
            assert abs(filtered.yaw) < abs(raw.yaw)
            assert raw.distance_to(filtered) < .002
    ekf.update(p, 1.5, .08, lambda *_: None)
    assert ekf.origin is None
    ekf.update(p, 1.6, 0., lambda *_: 0.)
    assert ekf.origin is None


def test_shift_at_measured_c1_period():
    motion = LidarMotion()
    for k in range(6):
        t = k*.10035
        x = .10035*(.08*min(k,3) + .2*max(0,k-3))
        v = motion.update(Pose(x,0.,0.),t)
    assert v == pytest.approx(.20)
