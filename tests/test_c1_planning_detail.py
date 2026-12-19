"""Lưới bám chi tiết và các khe chật của sa bàn gốc, chỉ dùng dữ liệu ngoại tuyến."""
import math

import numpy as np
import pytest

from autopark.application.lidar_mapping import PREVIEW_CONFIG, split_placement
from autopark.application.lidar_real_parking import RealLidarMap, build_real_map, scenario_from_map
from autopark.application.scenario_catalog import MEASURED_VEHICLE, entries
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Obstacle, Pose
from autopark.evaluation.c1_catalog_replay import evaluate
from autopark.lidar.occupancy import OccupancyCounts
from autopark.lidar.recording import ScanRecorder, default_meta
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN, GridSpec
from autopark.planning import cand_corridor
from autopark.planning.slot_finder import sim_map
from autopark.storage.scenario_store import load_vehicle_config


def test_tia_don_lap_lai_khong_bi_xoa_boi_tia_di_qua():
    # 09:03:56, bốn vòng dùng dựng bản đồ có điểm 47,6 cm giữa hai tia mất.
    grid = GridSpec(-1,1,-1,1,.02)
    counts = OccupancyCounts(grid)
    votes = np.zeros(grid.shape, np.int32)
    for n in range(4):
        scan = LidarScan(SourceStamp("pi_lidar", n), (2.84,2.86,2.87,2.88,2.89),
                         (math.nan,.476,math.nan,.476,math.nan))
        cells = counts.isolated_returns(scan, (0.,0.,0.), min_range=.05, max_range=5.)
        votes.flat[cells] += 1
    assert votes.max() == 4
    real = RealLidarMap(np.full(grid.shape, FREE, np.int8), grid, Pose(0,0,0), [],
                        narrow_returns=votes >= 3)
    assert np.all(real.states == FREE)
    assert np.all(real.obstacle_states()[votes >= 3] == OCCUPIED)


@pytest.mark.parametrize("sx,sy", [(1,1), (1,-1), (-1,1), (-1,-1)])
@pytest.mark.parametrize("swap", [False, True])
def test_short_beam_through_corner_is_counted_once(sx, sy, swap):
    grid = GridSpec(-.06, .06, -.06, .06, .01)
    coarse = OccupancyCounts(grid)
    fine = OccupancyCounts(grid, trace_crossings=True)
    px, py = (.009, .0076) if swap else (.0076, .009)
    pose = sx*px, sy*py, math.atan2(sy, sx)
    scan = LidarScan(SourceStamp("C1", 1.), (0.,), (.05,))
    # Tia đi qua ô này giữa hai mẫu đầu, không qua ô đối diện.
    hit = grid.index(sx*(.011 if swap else .009), sy*(.009 if swap else .011))
    other = grid.index(sx*(.009 if swap else .011), sy*(.011 if swap else .009))
    for i in range(3):
        fine.add_scan(scan, pose)
        coarse.add_scan(scan, pose)
        assert fine.states()[hit] == (FREE if i == 2 else UNKNOWN)
    assert fine.states()[other] == coarse.states()[hit] == UNKNOWN
    np.testing.assert_array_equal(fine.passes, coarse.passes)
    np.testing.assert_array_equal(fine.hits, coarse.hits)
    # Dù có nhiều tia cắt qua, không xóa dấu vết của điểm trúng.
    fine.hits[hit] = 1
    assert fine.states()[hit] == UNKNOWN
    fine.hits[hit] = 2
    assert fine.states()[hit] == OCCUPIED


def test_vertex_touch_and_area_behind_hit_stay_unknown():
    grid = GridSpec(0, .08, 0, .08, .01)
    fine = OccupancyCounts(grid, trace_crossings=True)
    for t in range(5):
        fine.add_scan(LidarScan(SourceStamp("C1", t), (0., .1), (.03, math.nan)),
                      (.008, .008, math.pi/4))
    states = fine.states()
    assert states[1,0] == states[0,1] == UNKNOWN
    assert states[1,1] == FREE and states[2,2] == OCCUPIED
    assert np.all(states[3:,3:] == UNKNOWN)


def test_pass_count_agrees_with_direct_sampling():
    # So sánh với phép đếm tập hợp độc lập cho các tia xuyên mép lưới.
    grid = GridSpec(-.28, .34, -.18, .36, .01)
    rng = np.random.default_rng(51)
    counts = OccupancyCounts(grid)
    expected = np.zeros(grid.shape, np.int32)
    for n in range(3):
        angles = rng.uniform(-math.pi, math.pi, 180)
        ranges = rng.uniform(.001, .9, len(angles))
        px, py, yaw = rng.uniform(-.4,.4,3)
        counts.add_scan(LidarScan(SourceStamp("C1", n), tuple(angles), tuple(ranges)),
                        (px,py,yaw), max_range=.55)
        for a, reach in zip(angles+yaw, np.minimum(ranges, .55)):
            cells = set()
            for k in range(max(0, 1+math.floor((reach-.005)/.005))):
                x, y = px + .005*k*math.cos(a), py + .005*k*math.sin(a)
                if grid.x_min <= x < grid.x_max and grid.y_min <= y < grid.y_max:
                    cells.add(grid.index(x,y))
            for cell in cells:
                expected[cell] += 1
    np.testing.assert_array_equal(counts.passes, expected)


def test_detail_conserves_hits_and_unknown_and_has_a_size_budget():
    grid = GridSpec(-.08, 0, 0, .04, .02)
    coarse = np.array([[OCCUPIED, OCCUPIED, UNKNOWN, FREE], [FREE] * 4], dtype=np.int8)
    real = RealLidarMap(coarse, grid, Pose(0, 0, 0), [])
    fine = real.detail_grid()
    detail = np.full(fine.shape, FREE, np.int8)
    detail[0, 2:5] = [OCCUPIED, UNKNOWN, OCCUPIED]
    detail[2, 0] = UNKNOWN
    real.set_planning_detail(detail)
    np.testing.assert_array_equal(real.planning_states[:2, :2], OCCUPIED)
    np.testing.assert_array_equal(real.planning_states[:2, 2:4], detail[:2, 2:4])
    np.testing.assert_array_equal(real.planning_states[:2, 4:6],
                                  [[OCCUPIED, UNKNOWN], [UNKNOWN, UNKNOWN]])
    assert real.planning_states[2, 0] == UNKNOWN
    assert real.planning_states[0, 6] == FREE
    with pytest.raises(ValueError):
        real.set_planning_detail(detail[:-1])
    big = GridSpec(0, 5, 0, 5, .02)
    assert RealLidarMap(np.zeros(big.shape, np.int8), big, real.start, []).detail_grid() is None


def test_registered_placements_recast_only_training_scans(tmp_path):
    angles = np.arange(360) * math.pi / 180
    ranges = .64 + .14 * np.sin(3 * angles + .3) + .10 * np.cos(angles) + .06 * np.sin(5 * angles)
    paths = [tmp_path / f"cho_dat_{i}.npz" for i in range(2)]
    for path in paths:
        rec = ScanRecorder(path, default_meta("pi_lidar", device="test"))
        for i in range(45):
            # Vòng giữ lại thấy tường khác. Nếu bị đưa vào bản đồ, số ô trúng sẽ khác.
            distances = ranges if i < 34 else ranges * .65
            rec.add(LidarScan(SourceStamp("pi_lidar", i / 10, frame_id="lidar"),
                              tuple(angles), tuple(distances)))
        rec.close()
    real = build_real_map(paths)
    assert real.planning_states is not None
    train = split_placement(paths[0], PREVIEW_CONFIG)
    assert max(train.train) < 34 <= min(train.holdout)
    # Hai lượt ở cùng chỗ; ghép thật có thể lệch dưới một ô. Đối chứng từng vị trí bằng
    # một lượt dựng riêng với chính phép đăng ký mà bản đồ dùng.
    from dataclasses import replace
    from autopark.lidar.map_builder import build_static_map
    from autopark.lidar.localize import LocalizeConfig
    cfg = replace(PREVIEW_CONFIG, resolution=real.grid.resolution)
    inputs = [split_placement(path, cfg) for path in paths]
    registration = build_static_map([data.spec for data in inputs], config=cfg,
                                    localize_config=LocalizeConfig(min_range_m=cfg.min_range,
                                                                  max_range_m=cfg.max_range))
    counts = OccupancyCounts(real.detail_grid())
    for data, placement in zip(inputs, registration.placements, strict=True):
        assert placement.scans == len(data.train)
        for i in data.train:
            counts.add_scan(data.recording.scan(i), placement.pose,
                            min_range=cfg.min_range, max_range=cfg.max_range)
    expected = RealLidarMap(real.states, real.grid, real.start, [])
    expected.set_planning_detail(counts.states(min_hits=cfg.min_hits, min_passes=cfg.min_passes,
                                              occupied_ratio=cfg.occupied_ratio))
    np.testing.assert_array_equal(real.planning_states, expected.planning_states)


@pytest.mark.parametrize("key", ["maneuver_turn_right_forward", "maneuver_slot_reverse_yaw",
                                 "maneuver_door_forward_offset_right"])
def test_original_geometry_with_synthetic_c1(key):
    cfg = load_vehicle_config(MEASURED_VEHICLE)
    entry = next(e for e in entries() if e.key == key)
    fixture = entry.build().scenario
    states, grid = sim_map(fixture)
    real = RealLidarMap(states, grid, fixture.start, [])
    real.set_planning_detail(sim_map(fixture, grid=real.detail_grid())[0])
    base = scenario_from_map(real, cfg)
    row = evaluate(entry, real, base, cfg, [], 8, truth=fixture)
    assert row["status"] == "COMPLETED", row
    assert row["fixture_clear"] and row["driven_legs"] == ([-1] if "reverse" in key else [1])


def test_corridor_refuses_narrow_door_with_clear_start_and_goal():
    cfg = load_vehicle_config(MEASURED_VEHICLE)
    scene = next(e for e in entries() if e.key == "maneuver_door_forward_center").build().scenario
    # Đích và xuất phát vẫn trống. Hai trụ chỉ để lại khe nhỏ hơn bề ngang xe.
    height = (scene.bounds.height - cfg.width + .01) / 2
    walls = [Obstacle("duoi", .76, height/2, .04, height),
             Obstacle("tren", .76, scene.bounds.ymax-height/2, .04, height)]
    for shift in (0., .01, -.01):
        result = cand_corridor.plan(scene.start, scene.goal.pose, cfg, walls, scene.bounds,
                                    cand_corridor.CorridorParams(shift))
        assert result.status == "NO_PATH" and result.trajectory is None


def test_mounted_map_uses_near_returns_outside_the_body(tmp_path):
    from autopark.application.fsd_localization import build_fsd_source
    from autopark.lidar.pose_config import load_lidar_pose_config

    profile = load_lidar_pose_config()
    cfg = load_vehicle_config(MEASURED_VEHICLE)
    angles = np.deg2rad(np.arange(360))
    path = tmp_path / "sat_tru_cua.npz"
    rec = ScanRecorder(path, default_meta("pi_lidar", device="test"))
    for i in range(42):
        ranges = np.full(360, .8)
        ranges[79:102] = .14         # Trụ ngay bên trái gá C1.
        ranges[245:296] = .06        # Phản hồi nằm trong thân.
        rec.add(LidarScan(SourceStamp("pi_lidar", i/10, frame_id="lidar"), tuple(angles), tuple(ranges)))
    rec.close()
    real = build_real_map([path], mount=((.18,.03), 0), vehicle=cfg)
    plain = build_real_map([path], mount=((.18,.03), 0))
    def nearby(states, grid, x, y):
        gx, gy = grid.centers()
        return states[(np.abs(gx-x)<.028) & (np.abs(gy-y)<.018)]
    for states, grid in ((real.states,real.grid), (real.planning_states,real.detail_grid())):
        assert OCCUPIED in nearby(states, grid, 0, .14)
        assert OCCUPIED not in nearby(states, grid, 0, -.06)
        assert np.all(nearby(states, grid, 0, .25) == UNKNOWN)
        assert np.all(nearby(states, grid, 0, -.15) == UNKNOWN)
    assert OCCUPIED not in nearby(plain.states, plain.grid, 0, .14)
    assert real.matching_sigma_m == pytest.approx(.03) and plain.matching_sigma_m is None
    from dataclasses import replace
    source = build_fsd_source(real, cfg, replace(profile, mount=replace(profile.mount, yaw_deg=0.)),
                              mirror=False, threaded=False)
    try:
        assert source.estimator.lmap.config.sigma_m == pytest.approx(.03)
    finally:
        source.close()


def test_survey_hint_uses_relative_sensor_pose_only_in_same_frame():
    from types import SimpleNamespace
    from autopark.application.lidar_real_parking import _survey_specs
    from autopark.lidar.map_builder import PlacementSpec
    from pathlib import Path

    def source(group, pose):
        meta = {"fsd_survey": {"frame": group, "sensor_pose": pose}}
        return SimpleNamespace(spec=PlacementSpec(Path("c1.npz")), recording=SimpleNamespace(meta=meta))

    current = source("phien_a", (1, 2, math.pi/2))
    previous = source("phien_a", (1, 2.30, math.pi/2-.1))
    other_pi = source("phien_b", (3, 0, 0))
    broken = source("phien_a", (math.nan, 0, 0))
    result = _survey_specs([current, previous, other_pi, broken])
    assert result[0].hint_pose is None and all(p.tape_pose is None for p in result)
    assert result[1].hint_pose == pytest.approx((.30, 0., -.1))
    assert result[2].hint_pose is result[3].hint_pose is None


@pytest.mark.parametrize("side", ["left", "right"])
def test_balanced_correction_fits_original_layout_with_stop_reserve(side):
    from autopark.control.lidar_throttle import LidarThrottle
    from autopark.evaluation.collision_oracle import pose_ok
    from autopark.planning import cand_maneuver_arcs as arcs
    from autopark.simulation.rollout import rollout

    key = f"maneuver_correction_{side}_two_cusps"
    scene = next(entry for entry in entries() if entry.key == key).build().scenario
    cfg = load_vehicle_config(MEASURED_VEHICLE)
    reserve = LidarThrottle().launch_stop_reserve_m
    symmetric = arcs.plan(scene.start, scene.goal.pose, cfg, scene.obstacles, scene.bounds,
                          arcs.ArcParams("two_changes", approach_m=cfg.wheelbase / 2))
    assert not symmetric.ok
    result = arcs.plan_balanced(scene.start, scene.goal.pose, cfg, scene.obstacles, scene.bounds,
                                arcs.ArcParams("two_changes", min_leg_m=reserve))
    assert result.ok, result.message
    path = result.trajectory
    assert path.goal == scene.goal.pose
    assert [path.points[a].direction for a, _ in path.segments] == [1, -1, 1]
    assert min(path.points[b].s - path.points[a].s for a, b in path.segments) > reserve
    assert all(abs(p.steer) <= cfg.max_steer for p in path.points)
    assert all(pose_ok(cfg, p.pose, scene.obstacles, scene.bounds) for p in path.points)
    run = rollout(scene, cfg, path)
    assert run.report.completed and not run.report.collided
