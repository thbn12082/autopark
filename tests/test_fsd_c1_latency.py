"""Kiểm các tối ưu định vị bằng gói C1 trong bộ nhớ, không mở thiết bị."""
from types import SimpleNamespace

import numpy as np
import pytest

from autopark.lidar.localize import LocalizationMap
from autopark.lidar.scan_odometry import refine_with_prior
from autopark.perception.costmap import GridSpec, OCCUPIED
from autopark.rig import remote_view_link
from tests.test_remote_lidar_recording import lidar_stream


@pytest.fixture
def grid_map():
    grid = GridSpec(-1., 1., -.8, .8, .02)
    cells = np.zeros(grid.shape, np.int8)
    cells[10:65, 80] = OCCUPIED
    cells[55, 30:80] = OCCUPIED
    return LocalizationMap(cells, grid)


@pytest.mark.parametrize("center", [(0., 0., 0.), (.93, .5, 0.), (-.91, -.70, .1)])
def test_score_matches_independent_row_and_column_clipping(grid_map, center):
    # Kiểm cả trường hợp điểm dịch qua cạnh trái/phải và dễ tràn sang hàng khác.
    points = np.random.default_rng(73).uniform(-.51, .51, (109, 2))
    m = grid_map
    found = m.search(points, center, (.12, .10, 0.))
    c, s = np.cos(center[2]), np.sin(center[2])
    px, py = points.T
    col = np.floor((c*px - s*py + center[0] - m.grid.x_min) / m.res).astype(int)
    row = np.floor((s*px + c*py + center[1] - m.grid.y_min) / m.res).astype(int)
    expected = max(m._lookup(0, row + j, col + i).sum()
                   for i in range(-6, 7) for j in range(-5, 6))
    assert found["score"] == expected


def test_odometry_reuses_only_accepted_distances(grid_map, monkeypatch):
    points = np.random.default_rng(44).uniform(-.6, .6, (84, 2))
    origin = np.zeros(3)
    calls = []
    lookup = grid_map.distance_at

    def count(x, y):
        calls.append((x.copy(), y.copy()))
        return lookup(x, y)

    monkeypatch.setattr(grid_map, "distance_at", count)
    # Không lặp tối ưu, hàm chi phí và ma trận cuối phải dùng cùng một lần tra.
    pose, _, h = refine_with_prior(grid_map, points, origin, origin, (.05, .05, .04), iterations=0)
    assert len(calls) == 1
    np.testing.assert_array_equal(pose, origin)
    assert np.isfinite(h).all()


def test_live_fsd_receives_scan_before_display_and_recording(monkeypatch):
    events = []
    link = remote_view_link.RemoteSensorLink("demo", camera_count=0)
    link._odometry_epoch = 4
    link._odometry = SimpleNamespace()
    link.subscribe_fsd(0, 4, lambda scan, stamp, tx: events.append(("fsd", scan.stamp.t, stamp, tx)))

    def visual(scan, stamp):
        events.append(("visual", stamp))
        return (0., 0., 0.), 4

    monkeypatch.setattr(link, "_odometry_step", visual)
    monkeypatch.setattr(link, "_record_scan", lambda *args: events.append(("record",)))
    monkeypatch.setattr(remote_view_link, "_publish_scan",
                        lambda scan, stamp, received: events.append(("reader", received)))
    with pytest.raises(ValueError, match="đóng trước"):
        link._read(lidar_stream(1))
    assert [e[0] for e in events] == ["fsd", "visual", "reader", "record"]
    assert events[0][1] == events[2][1]
    assert events[0][2:] == (5_100_000_000, 5_100_001_000)
    assert link.snapshot().lidar_pose_epoch == 4


@pytest.mark.parametrize("init_ok", [True, False])
def test_fsd_rejects_old_epoch_or_failed_restart(monkeypatch, init_ok):
    link = remote_view_link.RemoteSensorLink("demo", camera_count=0)
    received = []
    link.subscribe_fsd(0, 0, lambda scan, *_: received.append(scan))

    def restart(scan, stamp):
        if init_ok:
            link._odometry = SimpleNamespace()
            link._odometry_epoch += 1
        return None, link._odometry_epoch

    monkeypatch.setattr(link, "_odometry_step", restart)
    with pytest.raises(ValueError, match="đóng trước"):
        link._read(lidar_stream(1))
    assert received == [None]
