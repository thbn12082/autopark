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
    assert estimator.landmarks is None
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


@pytest.mark.parametrize("dx,dy", [(0., 0.), (.01, 0.), (0., .01), (.01, .01)])
def test_walls_on_grid_edges_do_not_reverse_slow_motion(tmp_path, dx, dy):
    """Lùi 2 mm mỗi vòng trong phòng trống. Tường có thể trùng biên theo một hoặc hai trục."""
    from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.lidar.localize import localize
    from autopark.lidar.recording import ScanRecorder, default_meta
    from autopark.lidar.synthetic import raycast, room_outline

    walls = room_outline(-1.8+dx, -1.5+dy, 2.2+dx, 1.5+dy, .32)
    path = tmp_path / "phong.npz"
    rec = ScanRecorder(path, default_meta("pi_lidar", device="test"))
    rng = np.random.default_rng(6)
    for i in range(38):
        a, r = raycast((0., 0., 0.), walls, beams=720, min_range_m=.02,
                       noise_m=.003, dropout=.03, rng=rng)
        rec.add(LidarScan(SourceStamp("pi_lidar", i/10, frame_id="lidar"), tuple(a), tuple(r)))
    rec.close()
    real = build_real_map([path], vehicle=CFG)
    base = replace(real, matching_layer=None)
    assert scenario_from_map(real, CFG).obstacles == scenario_from_map(base, CFG).obstacles
    assert (real.matching_layer is None) == (dx == dy == .01)
    source = build_fsd_source(real, CFG, load_lidar_pose_config(), mirror=False, threaded=False)
    try:
        lm = source.estimator.lmap
        assert real.grid.x_min - lm.grid.x_min == pytest.approx(.01-dx)
        assert real.grid.y_min - lm.grid.y_min == pytest.approx(.01-dy)
        assert not lm.states.flags.writeable
        rng = np.random.default_rng(971)
        measured = []
        for i in range(12):
            pose = (1.-.002*i, .15, .08)
            a, r = raycast(pose, walls, beams=720, min_range_m=.02,
                           noise_m=.003, dropout=.03, rng=rng)
            # Tâm cửa sổ lấy từ vòng trước, chỉ dùng tọa độ thật để chấm.
            hit = localize(lm, a, r, measured[-1] if measured else (1., .15, .08),
                           window=(.04, .04, .03))
            assert hit.ok and abs(hit.x - pose[0]) < .0015
            measured.append((hit.x, hit.y, hit.theta))
        assert all(b[0] < a[0] for a, b in zip(measured, measured[1:]))
    finally:
        source.close()


@pytest.mark.parametrize("bad", ["origin", "resolution", "empty", "state"])
def test_invalid_matching_layer_cannot_replace_localization(setup_map, bad):
    real, config = setup_map
    grid, layer = real.grid, real.states.copy()
    if bad == "origin":
        grid = replace(grid, x_min=-.98, x_max=1.02)
    elif bad == "resolution":
        grid = replace(grid, resolution=.01)
    elif bad == "empty":
        layer.fill(0)
    else:
        layer[0, 0] = 7
    real.matching_layer = layer, grid
    with pytest.raises(ValueError, match="Lưới khớp vị trí"):
        build_fsd_source(real, CFG, config, mirror=False)


def test_few_changed_cells_do_not_justify_shifting_the_grid(setup_map, monkeypatch):
    from autopark.application.lidar_real_parking import _matching_layer
    from autopark.lidar import map_builder
    real, _ = setup_map
    layer = real.states.copy()
    layer[10, 20] = 0
    angles = np.zeros(60)
    ranges = np.full(60, .60)
    scans = [((angles, ranges), (0., 0., 0.))] * 4
    monkeypatch.setattr(map_builder, "build_map_from_poses", lambda s, g, c: (None, layer, g))
    cfg = map_builder.MapBuildConfig(resolution=.02)
    assert _matching_layer(scans, real.grid, cfg, real.states, 50) is None


def test_reverse_standstill_in_room_with_axis_imbalance(tmp_path):
    """Tia tường ngang chiếm đa số, xe lùi 6 cm rồi đứng yên trước hai hộp."""
    from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.lidar.localize import localize
    from autopark.storage.live_capture import save_live_recording
    from tests.pi_runtime_bench import Plant
    rig = Plant("reverse")
    try:
        scans = []
        for i in range(56):
            a, r = rig.scanner.scan(rig.start)
            scans.append(LidarScan(SourceStamp("pi_lidar",i/10.,True,"lidar"),tuple(a),tuple(r)))
        path = save_live_recording(scans,tmp_path)
        real = build_real_map([path],vehicle=CFG)
        base = replace(real,matching_layer=None)
        assert scenario_from_map(real,CFG).obstacles == scenario_from_map(base,CFG).obstacles
        config = load_lidar_pose_config()
        source = build_fsd_source(real,CFG,config,mirror=False,threaded=False)
        try:
            lm = source.estimator.lmap
            assert real.grid.x_min - lm.grid.x_min == pytest.approx(.01)
            assert real.grid.y_min - lm.grid.y_min == pytest.approx(.01)
            for d in (-.06,-.062,-.064,-.066):
                car = Pose(*rig.start.to_world(d,0.),rig.start.yaw)
                true = config.mount.sensor_pose(car)
                hint = (true.x,true.y,true.yaw)
                positions = []
                for _ in range(16):
                    a, r = rig.scanner.scan(car)
                    result = localize(lm,a,r,hint,window=(.04,.04,.03))
                    assert result.ok
                    hint = result.x,result.y,result.theta
                    positions.append(result.x)
                assert np.ptp(positions)<.003
                assert max(abs(x-true.x) for x in positions)<.002
        finally:
            source.close()
    finally:
        rig.close()
