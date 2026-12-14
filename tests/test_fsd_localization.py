"""Kiểm tra nguồn định vị FSD với bản đồ tổng hợp trong bộ nhớ."""

from dataclasses import replace

import numpy as np
import pytest

from autopark.application.fsd_localization import build_fsd_source
from autopark.application.lidar_real_parking import RealLidarMap
from autopark.domain.types import Pose
from autopark.storage.scenario_store import load_vehicle_config
from pathlib import Path
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.perception.costmap import OCCUPIED, GridSpec


CFG = load_vehicle_config(Path(__file__).resolve().parents[1] / 'configs/vehicle_measured.json')


@pytest.fixture
def setup_map():
    # FsdLive nạp gá đang dùng, nên bản đồ giả phải cùng gốc và góc với cấu hình đó.
    config = load_lidar_pose_config()
    grid = GridSpec(-1, 1, -1, 1, 0.02)
    states = np.zeros(grid.shape, dtype=np.int8)
    states[10:40, 20] = OCCUPIED
    states[40, 20:50] = OCCUPIED
    start = config.mount.vehicle_pose(Pose(0, 0, 0))
    return RealLidarMap(states, grid, start, ["tổng hợp"]), config


def test_factory_freezes_map_and_starts_without_feed(setup_map):
    real, config = setup_map
    source = build_fsd_source(real, CFG, config, mirror=True, threaded=False)
    estimator = source.estimator
    real.states.fill(0)
    assert estimator.lmap.states[10, 20] == OCCUPIED
    assert not estimator.lmap.states.flags.writeable
    assert estimator.hint == real.start
    assert not estimator.params.allow_global_init
    assert not estimator.armed
    assert not source.simulated
    assert source.feed_kind is None
    assert source.evidence == "no_feed"
    assert "no_feed" in source.start_gate("observe", hardware=True)[0][0]
    source.set_lidar_mirror(False)
    assert source._mirror_problem()


def test_factory_rejects_mismatched_mount(setup_map):
    real, config = setup_map
    config = replace(config, mount=replace(config.mount, yaw_deg=10))
    with pytest.raises(ValueError, match="gốc bản đồ"):
        build_fsd_source(real, CFG, config, mirror=False)


@pytest.mark.parametrize("invalid_shape", [False, True])
def test_factory_rejects_invalid_grid_data(setup_map, invalid_shape):
    real, config = setup_map
    real.states = real.states[:-1] if invalid_shape else np.full(real.grid.shape, 0.5)
    with pytest.raises(ValueError, match="trạng thái"):
        build_fsd_source(real, CFG, config, mirror=False)
