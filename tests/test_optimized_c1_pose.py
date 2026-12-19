"""Đối chiếu phép nội suy gốc, lọc ô, và đường khớp điểm."""
import numpy as np

from autopark.lidar.localize import LocalizationMap, decimate
from autopark.lidar import scan_odometry as od
from autopark.perception.costmap import GridSpec, OCCUPIED


def test_preserve_first_and_input_order():
    rng = np.random.default_rng(8)
    p = rng.normal(size=(4000, 2))
    for x in (p, p[::-1], p * 1e10, p[:0]):
        _, ids = np.unique(np.floor(x/.06).astype(np.int64), axis=0, return_index=True)
        np.testing.assert_array_equal(decimate(x, .06), x[np.sort(ids)])


def test_wall_distance_preserves_diagonals_and_outside():
    rng = np.random.default_rng(7)
    grid = GridSpec(-2., 2., -1., 1., .02)
    cells = np.zeros(grid.shape, np.int8)
    cells[rng.uniform(size=cells.shape) < .33] = OCCUPIED
    m = LocalizationMap(cells, grid)
    x, y = rng.normal(size=(2, 1000))
    raw, _, _, inside = m.distance_at(x, y)
    u = (x-grid.x_min)/m.res - .5
    v = (y-grid.y_min)/m.res - .5
    c, r = np.floor(u).astype(int), np.floor(v).astype(int)
    for i in np.where(inside)[0]:
        du, dv = u[i]-c[i], v[i]-r[i]
        box = m.occupied[r[i]:r[i]+2, c[i]:c[i]+2]
        if box[0,0] and box[1,1]:
            raw[i] = min(raw[i], abs(du-dv)*m.res/np.sqrt(2))
        if box[0,1] and box[1,0]:
            raw[i] = min(raw[i], abs(du+dv-1)*m.res/np.sqrt(2))
    np.testing.assert_allclose(m._core_distance(x, y), raw, atol=1e-12)


def test_odometry_prepares_endpoints_once(monkeypatch):
    a = np.linspace(-np.pi, np.pi, 512, endpoint=False)
    r = 1.4 + .2*np.cos(3*a)
    cfg = od.OdometryConfig()
    normals = od.surface_normals(a, r, cfg)
    points = od.dense_points(a, r, cfg)
    ep = od._ordered_endpoints(a, r, cfg)
    calls = []
    original = od._ordered_endpoints
    def observe(*args):
        calls.append(1)
        return original(*args)
    monkeypatch.setattr(od, "_ordered_endpoints", observe)
    od.ScanOdometry(cfg).update(a, r, .1)
    assert len(calls) == 1
    np.testing.assert_array_equal(normals, od._normals_from_endpoints(ep, cfg))
    np.testing.assert_array_equal(points, od._dense_from_endpoints(ep, cfg))
