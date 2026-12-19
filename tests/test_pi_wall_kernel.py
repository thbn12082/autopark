"""Đối chiếu NumPy và bản dựng AUTOPARK_NATIVE=1, không mở thiết bị."""
from unittest.mock import patch

import numpy as np
import pytest

from autopark.lidar import localize
from autopark.perception.costmap import FREE, OCCUPIED, GridSpec


def _map(cells):
    grid = GridSpec(0., 1., 0., 1., .125)
    states = np.full(grid.shape, FREE, np.int8)
    for r, c in cells:
        states[r, c] = OCCUPIED
    cfg = localize.LocalizeConfig(min_range_m=.25, through_margin_m=.125)
    return localize.LocalizationMap(states, grid, cfg)


def _compare(name, method, *args):
    lib = localize._kernels
    if lib is None:
        pytest.skip("Cần bản dựng AUTOPARK_NATIVE=1 để đối chiếu native")
    with patch.object(localize, "_kernels", None):
        expected = method(*args)
    with patch.object(lib, name, wraps=getattr(lib, name)) as call:
        actual = method(*args)
    call.assert_called_once()
    assert actual.dtype == expected.dtype
    np.testing.assert_array_equal(actual, expected)
    return actual


def test_core_diagonals_and_grid_edges():
    m = _map([(2, 2), (3, 3), (2, 6), (3, 5)])
    lo, hi = m.res / 2, 1. - m.res / 2
    x = np.array([.375, .75, np.nextafter(lo, 0.), lo, np.nextafter(hi, 0.), hi, -1., 2.])
    y = np.full_like(x, .375)
    d = _compare("core_distance", m._core_distance, x, y)
    np.testing.assert_array_equal(d[:2], [0., 0.])
    assert np.all(d[[2, 5, 6, 7]] == localize._OUTSIDE_M)
    assert np.all(d[[3, 4]] < localize._OUTSIDE_M)
    _compare("core_distance", m._core_distance, y, x)
    for px in (0., .375):
        hit = _compare("through_walls", m.through_walls, np.array([[.5, 0.]]), (px, .375, 0.))
        assert hit[0]


def test_strict_threshold_and_last_sample():
    m = _map([(3, 4)])
    # Tâm ở x=.5625. Mẫu x=.53125 cách đúng ¼ ô nên chưa xuyên.
    r = np.array([0., .375, .65625, np.nextafter(.6875, 0.), .6875, 1.5, -1.5])
    points = np.column_stack((r, np.zeros_like(r)))
    hit = _compare("through_walls", m.through_walls, points, (0., .4375, 0.))
    np.testing.assert_array_equal(hit, [False, False, False, False, True, True, False])
    # Đúng min_range + margin vẫn có một mẫu tại min_range.
    hit = _compare("through_walls", m.through_walls, points[1:2], (.3125, .4375, 0.))
    assert hit[0]


def test_random_readonly_strided_and_outside():
    rng = np.random.default_rng(20261218)
    grid = GridSpec(-1., 1., -1., 1., .04)
    states = np.where(rng.random(grid.shape) < .08, OCCUPIED, FREE)
    m = localize.LocalizationMap(states, grid)
    points = rng.uniform(-2., 2., (513, 2))[::-1]
    for a in (points, m.distance, m.occupied):
        a.setflags(write=False)
    _compare("core_distance", m._core_distance, points[:, 0], points[:, 1])
    for pose in ((.01, -.02, .73), (-1.2, .8, -2.1), (1.1, -1.3, np.pi)):
        _compare("through_walls", m.through_walls, points, pose)


def test_empty_and_fallback():
    m = _map([(3, 4)])
    pose = (0., .4375, 0.)
    for points in (np.empty((0, 2)), np.zeros((3, 2))):
        hit = m.through_walls(points, pose)
        assert hit.dtype == np.bool_ and hit.shape == (len(points),) and not hit.any()
    points = np.array([[.75, 0.], [.2, 0.]], np.float32)
    x, y = points[:, :1], points[:, 1]
    with patch.object(localize, "_kernels", None):
        expected = m.through_walls(points, pose)
        distance = m._core_distance(x, y)
    # Bản native cũ thiếu hai hàm vẫn phải dùng được đường NumPy.
    for lib in (object(), localize._kernels):
        with patch.object(localize, "_kernels", lib):
            np.testing.assert_array_equal(m.through_walls(points, pose), expected)
            actual = m._core_distance(x, y)
            assert actual.dtype == distance.dtype
            np.testing.assert_array_equal(actual, distance)


def test_native_rejects_mismatched_buffers():
    lib = localize._kernels
    if lib is None:
        pytest.skip("Cần bản dựng AUTOPARK_NATIVE=1")
    m = _map([(3, 4)])
    grid = m._wall_grid()
    v = np.ones(2, np.float64)
    with pytest.raises(ValueError):
        lib.core_distance(*grid, v, v[:1])
    with pytest.raises(ValueError):
        lib.core_distance(grid[0], grid[1][:-1], *grid[2:], v, v)
    with pytest.raises(ValueError):
        lib.through_walls(*grid, np.ones(2, np.int64), v, v[:1], 0., 0., .25)
    with pytest.raises(ValueError):
        lib.through_walls(*grid, np.array([1, -1], np.int64), v, v, 0., 0., .25)
    # Một lô lỗi không làm hỏng lần đọc tiếp theo.
    assert lib.core_distance(*grid, v, v).shape == (2,)


@pytest.mark.parametrize("levels", [1, 2, 4, 8])
def test_native_descent_keeps_exact_candidates(levels):
    # Giữ cùng đỉnh phụ, số ứng viên và cả giá trị cận khi đồng điểm.
    if not hasattr(localize._c1_native, "descend"):
        pytest.skip("Cần bản dựng có tìm kiếm C1")
    grid = GridSpec(-1., 1., -1., 1., .05)
    rng = np.random.default_rng(78)
    m = localize.LocalizationMap(np.where(rng.random(grid.shape)<.1, OCCUPIED, FREE),
                                 grid, localize.LocalizeConfig(levels=levels))
    for n in (7, 127, 132, 399):
        points = rng.uniform(-1.4, 1.4, size=(n, 2))
        args = points, (.01, .03, -.1), (.15, .22, .08)
        actual = m.search(*args)
        with patch.object(localize, "_c1_native", None):
            reference = m.search(*args)
        assert actual == reference


def test_bad_descent_index():
    if not hasattr(localize._c1_native, "descend"):
        pytest.skip("Cần bản dựng có tìm kiếm C1")
    grid = [np.ones((5,5), np.float32)]
    ids = np.zeros(1, dtype=np.intp)
    for value in (-1, 25):
        with pytest.raises(ValueError):
            localize._c1_native.descend(grid, np.array([[value]], np.intp), ids, ids, ids, 0, 0)
