"""Kiểm bộ nối C++ bên trong ứng dụng, không kết nối thiết bị."""
from math import pi

import pytest

from autopark.domain.computation import ComputationCancelled
from autopark.domain.types import Bounds, Obstacle, Pose
from autopark.geometry import fast_collision
from autopark.geometry.footprint import path_clear
from autopark.planning import cand_direct
from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config


pytestmark = pytest.mark.skipif(
    not hasattr(fast_collision._kernels, "parking_path"), reason="Chưa dựng mô-đun C++"
)
START = Pose(0., 0., 0.)
BOUNDS = Bounds(-2., -2., 2., 2.)


@pytest.mark.parametrize("goal", [Pose(.50,0.,0.), Pose(-.50,0.,0.), Pose(.5,.5,pi/2)])
def test_native_route(goal):
    cfg = load_vehicle_config(CONFIGS_DIR / "vehicle_measured.json")
    result = cand_direct.native_parking(START, goal, cfg, [], BOUNDS)
    assert result.ok, result.message
    path = result.trajectory.points
    assert path[0].pose == START
    assert path[-1].pose == goal
    assert path_clear(cfg, [p.pose for p in path], [], BOUNDS, .03)
    if goal.yaw == 0:
        assert all(p.direction * goal.x > 0 for p in path)


def test_native_unknown_barrier_and_cancellation():
    cfg = load_vehicle_config(CONFIGS_DIR / "vehicle_measured.json")
    unknown = Obstacle("hidden", .50, 0., .01, 5., 0., "unknown")
    result = cand_direct.native_parking(START, Pose(1.,0.,0.), cfg, [unknown], BOUNDS)
    assert result.status == "NO_PATH"
    calls = 0

    def cancel():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise ComputationCancelled("cancel")

    checker = fast_collision.FastCollisionChecker(cfg, [unknown], BOUNDS)
    with pytest.raises(ComputationCancelled):
        fast_collision._kernels.parking_path(
            (0.,0.,0.), (1.,0.,0.), (.21,.16,.037,.047,.45), checker.obs, BOUNDS, cancel)
    assert calls == 3


def test_native_partial_packets_and_time_boundaries(monkeypatch):
    from autopark.lidar import rplidar_protocol as proto
    from autopark.domain.sensors import SourceStamp
    import numpy as np

    assert proto.ScanStream
    compiled = proto.ScanQueue()
    monkeypatch.setattr(proto, "ScanStream", None)
    reference = proto.ScanQueue()
    # Missing start flag, corrupt bytes, lost revolution, and one valid return
    # after overflow. Every call gets a different arrival timestamp.
    def node(first, angle, quality=15):
        return proto.encode_node(proto.Node(first, quality, angle, 1020.25))
    data = (b"\0\0" + node(False, 20) + node(True, 0) +
            b"".join(node(False, i, i%32) for i in range(1,360)) +
            node(False, 0) + node(True, 0) + node(False, 1)*4096 +
            node(True, 1) + node(True, 2))
    for i in range(0,len(data),13):
        part = data[i:i+13]
        assert compiled.feed(part, i/1000) == reference.feed(part, i/1000)
    assert compiled.stats() == reference.stats()
    assert compiled.stats()["wrap_splits"] == compiled.stats()["dropped_revolutions"] == 1
    while (ref := reference.pop()) is not None:
        rev = compiled.pop()
        assert rev.t_first == ref.t_first and rev.t_last == ref.t_last
        assert rev.nodes[:] == ref.nodes
        for mirror in (False,True):
            stamp = SourceStamp("lidar", rev.t_last)
            actual, quality = proto.revolution_to_scan(rev, stamp, mirror=mirror)
            expect, expected_q = proto.revolution_to_scan(ref, stamp, mirror=mirror)
            np.testing.assert_array_equal(actual.angles_rad, expect.angles_rad)
            np.testing.assert_array_equal(actual.ranges_m, expect.ranges_m)
            np.testing.assert_array_equal(quality, expected_q)
    assert compiled.pop() is None
