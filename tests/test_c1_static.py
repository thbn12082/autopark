"""Đối chứng hình học C1 không cần xe."""
import math

import numpy as np
import pytest

from autopark.domain.types import Pose
from autopark.evaluation.c1_static import StaticMark, static_errors, wall_yaw


def plane(yaw, side, width=1., gap=False):
    t = np.deg2rad(np.arange(-67, 67, .7))
    a = t + math.radians(side - yaw)
    r = .30 / np.cos(t)
    r[np.abs(.30 * np.tan(t)) > width / 2] = np.nan
    if gap:
        r[np.abs(t) < .06] = np.nan
    return (a + math.pi) % (2 * math.pi) - math.pi, r


@pytest.mark.parametrize("side,angle", [("left", 90), ("right", -90), ("front", 0), ("rear", 180)])
@pytest.mark.parametrize("yaw", [-4, 2])
def test_wall_sign(side, angle, yaw):
    fit = wall_yaw([plane(yaw, angle)] * 30, side=side, distance_m=.30)
    assert fit.yaw_deg == pytest.approx(yaw)
    assert fit.distance_m == pytest.approx(.30)


@pytest.mark.parametrize("scans", [[plane(1, 90, width=.38)] * 30, [plane(2, 90, gap=True)] * 30,
                                   [plane(0, 90), plane(3, 90)] * 15, [plane(0, -90)] * 30])
def test_no_yaw_from_small_or_moving_object(scans):
    with pytest.raises(ValueError):
        wall_yaw(scans, side="left", distance_m=.30)


def test_dv1_wrap_and_outlier():
    marks = [StaticMark(Pose(x / 10, 0, math.radians(179.7)),
                        (Pose(x / 10, 0, math.radians(-179.7)),) * 25) for x in range(6)]
    assert static_errors(marks)["within_limits"]
    marks[0] = StaticMark(marks[0].reference, marks[0].accepted + (Pose(.07, 0, math.pi),))
    report = static_errors(marks)
    assert report["outliers"] == 1 and not report["within_limits"]
    assert report["median_m"] == 0 and report["max_m"] == .07
    with pytest.raises(ValueError):
        static_errors([marks[0]] * 6)
    with pytest.raises(ValueError):
        static_errors(marks + [StaticMark(Pose(.6, 0, 0), ())])
