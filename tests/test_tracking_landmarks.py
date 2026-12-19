"""Mốc phụ không được sửa lưới an toàn, lấy phiếu lặp hay rò sang lượt sau."""
import numpy as np
import pytest

from autopark.lidar.localize import LocalizationMap
from autopark.lidar.pose_estimator import EstimatorStep, LidarPoseEstimator
from autopark.perception.costmap import GridSpec, OCCUPIED, FREE, UNKNOWN


def fixture():
    grid = GridSpec(-1., 1., -1., 1., .02)
    states = np.full(grid.shape, UNKNOWN, dtype=np.int8)
    states[:, 80] = OCCUPIED
    states[:, 10] = FREE
    return LidarPoseEstimator(LocalizationMap(states, grid), track_landmarks=True)


def update(layer, n, *, x=None, **changes):
    x = n * .01 if x is None else x
    values = dict(a_x=x, a_y=0., a_yaw=0., check_used=True, a_conflict_fraction=0.,
                  a_matched_fraction=.91, decision="OK")
    step = EstimatorStep(n, n / 10, **{**values, **changes})
    targets = np.array([[.61, y] for y in np.linspace(-.6, .6, 90)]
                       + [[-.61, .09]] * 8 + [[-.79, -.15]])
    dx, dy = targets.T
    layer.observe(step, np.arctan2(dy, dx-x), np.hypot(dx-x, dy))


def test_new_landmark_requires_distinct_views_and_is_discarded_after_run():
    estimator = fixture()
    estimator.arm()
    layer = estimator.landmarks
    base = layer.base
    for n in range(8):
        update(layer, n, x=0)
    assert layer.current is base
    for n in range(8, 12):
        update(layer, n)
    target = base.grid.index(-.61, .09)
    assert layer.current.states[target] == OCCUPIED
    assert base.states[target] == UNKNOWN
    assert (layer.current.states[:, 10] == FREE).all()
    assert not layer.current.states.flags.writeable
    estimator.disarm()
    assert layer.current is base


@pytest.mark.parametrize("bad", [
    dict(decision="BAD"), dict(check_used=False), dict(b_locked=True),
    dict(b_retried=True), dict(a_second_ratio=.95), dict(a_conflict_fraction=.3),
])
def test_no_learning_from_unreliable_poses(bad):
    layer = fixture().landmarks
    for n in range(9):
        update(layer, n, **bad)
    assert layer.current is layer.base
