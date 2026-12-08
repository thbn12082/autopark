"""Tab FSD beta: đọc cảnh 3DGS (perception/gaussian_splat.py), thư viện và nhận địa điểm (perception/places.py),
trình vẽ (ui/splat_gl.py, phần không cần GPU) và panel (ui/fsd_beta_panel.py)."""
from __future__ import annotations

import json
import math
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("cv2")

from autopark.perception import gaussian_splat as gs  # noqa: E402
from autopark.perception import places as pl  # noqa: E402


def write_scene(path, n=50, seed=0):
    rng = np.random.default_rng(seed)
    pos = rng.uniform(-1, 1, (n, 3))
    col = rng.uniform(0.1, 0.9, (n, 3))
    op = rng.uniform(0.2, 0.95, n)
    scales = rng.uniform(0.01, 0.05, (n, 3))
    q = rng.normal(size=(n, 4))
    gs.write_ply(path, pos, col, op, scales, q)
    return pos, col, op, scales, q / np.linalg.norm(q, axis=1, keepdims=True)


def test_ply_roundtrip_gives_colors_opacity_and_covariance(tmp_path):
    pos, col, op, scales, q = write_scene(tmp_path / "s.ply")
    cloud = gs.load_ply(tmp_path / "s.ply")
    assert len(cloud) == len(pos)
    assert np.allclose(cloud.positions, pos, atol=1e-6)
    assert np.allclose(cloud.colors, col, atol=1e-5)
    assert np.allclose(cloud.opacities, op, atol=1e-5)
    rot = gs.quaternion_matrices(q)
    expected = np.einsum("nij,nj,nkj->nik", rot, scales ** 2, rot)
    assert np.allclose(gs.full_covariances(cloud.covariances), expected, atol=1e-8)


def test_ply_rejects_ascii_and_missing_fields(tmp_path):
    (tmp_path / "a.ply").write_bytes(b"ply\nformat ascii 1.0\nelement vertex 0\nproperty float x\nend_header\n")
    with pytest.raises(ValueError, match="little-endian"):
        gs.load_ply(tmp_path / "a.ply")
    (tmp_path / "b.ply").write_bytes(b"ply\nformat binary_little_endian 1.0\nelement vertex 0\nproperty float x\nend_header\n")
    with pytest.raises(ValueError, match="thiếu"):
        gs.load_ply(tmp_path / "b.ply")


def test_similarity_transform_moves_positions_and_covariances(tmp_path):
    write_scene(tmp_path / "s.ply")
    cloud = gs.load_ply(tmp_path / "s.ply")
    a = math.radians(30)
    r = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    moved = cloud.transformed(2.0, r, (1.0, -2.0, 0.5))
    assert np.allclose(moved.positions, 2.0 * cloud.positions @ r.T + [1.0, -2.0, 0.5], atol=1e-5)
    full = gs.full_covariances(cloud.covariances).astype(np.float64)
    assert np.allclose(gs.full_covariances(moved.covariances), 4.0 * r @ full @ r.T, atol=1e-6)


def test_limit_keeps_the_most_significant_splats_and_texels_pack_four_per_splat(tmp_path):
    write_scene(tmp_path / "s.ply", n=40)
    cloud = gs.load_ply(tmp_path / "s.ply")
    small = cloud.limited(10)
    assert len(small) == 10 and len(cloud.limited(1000)) == 40
    tex = small.texels(width=16)
    assert tex.shape == (3, 16, 4)                                          # 4 Gaussian mỗi hàng
    flat = tex.reshape(-1, 4, 4)
    assert np.allclose(flat[:10, 0, :3], small.positions) and np.allclose(flat[:10, 0, 3], small.opacities)
    assert np.allclose(flat[:10, 2, 2:], small.colors[:, :2]) and np.allclose(flat[:10, 3, 0], small.colors[:, 2])


def test_umeyama_recovers_scale_rotation_translation():
    rng = np.random.default_rng(3)
    src = rng.uniform(-1, 1, (6, 3))
    a = math.radians(-50)
    r = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    dst = 0.37 * src @ r.T + [0.2, 1.1, -0.4]
    s, rot, t, rms = pl.similarity_from_pairs(src, dst)
    assert s == pytest.approx(0.37) and np.allclose(rot, r) and np.allclose(t, [0.2, 1.1, -0.4]) and rms < 1e-9
    with pytest.raises(ValueError, match="thẳng hàng"):
        pl.similarity_from_pairs([[0, 0, 0], [1, 1, 1], [2, 2, 2]], [[0, 0, 0], [1, 1, 1], [2, 2, 2]])


def test_depth_order_sorts_far_to_near():
    from autopark.ui.splat_gl import ChaseCamera, depth_order
    positions = np.array([[1.0, 0, 0], [3.0, 0, 0], [2.0, 0, 0]], np.float32)
    order = depth_order(positions, np.zeros(3), np.array([1.0, 0, 0]))
    assert order.tolist() == [1.0, 2.0, 0.0]
    cam = ChaseCamera()
    cam.follow((1.0, 2.0, math.pi / 2))
    eye, target = cam.eye_target()
    assert target[1] > 2.0 and eye[1] < 2.0 and eye[2] > target[2]          # sau xe, cao hơn, nhìn về trước
    cam.preset("nhin_lui")
    eye, target = cam.eye_target()
    assert eye[1] > 2.0 and target[1] < 2.0


# ------------------------------------------------------------------------------------------------ nhận địa điểm
@pytest.fixture(scope="module")
def room():
    from tests.test_lidar_localize import GRID, build_map
    _, states = build_map()
    return states, GRID


def make_tracker(room, names=("phong",)):
    from autopark.lidar.localize import LocalizationMap, LocalizeConfig
    states, grid = room
    cfg = LocalizeConfig(levels=5)
    lmap = LocalizationMap(states, grid, cfg)
    places = [pl.Place(name, root=None, map_path=None, splat_path=None) for name in names]
    return pl.PlaceTracker(places, config=cfg, map_loader=lambda place: lmap)


def test_tracker_recognizes_place_then_tracks_with_odometry(room):
    from tests.test_lidar_localize import live_scan
    rng = np.random.default_rng(5)
    tracker = make_tracker(room)
    truth = np.array([-1.62, -1.21, math.radians(-140.0)])
    state = tracker.step(*live_scan(tuple(truth), rng, n_movers=1), odom_pose=(0.0, 0.0, 0.0), epoch=0)
    assert state.status == pl.TRACKING and state.place.name == "phong"
    assert np.hypot(*(state.sensor_pose[:2] - truth[:2])) < 0.03
    step = np.array([0.15, 0.0, math.radians(5.0)])                         # đi tới 15 cm trong hệ C1
    moved = pl.compose(truth, step)
    predicted = tracker.predicted_pose(step, 0)
    assert np.hypot(*(predicted[:2] - moved[:2])) < 0.03
    state = tracker.step(*live_scan(tuple(moved), rng, n_movers=1), odom_pose=step, epoch=0)
    assert state.status == pl.TRACKING and state.misses == 0
    assert np.hypot(*(state.sensor_pose[:2] - moved[:2])) < 0.03
    tracker.reset()
    assert tracker.state.status == pl.SEARCHING and tracker.predicted_pose(step, 0) is None


def test_tracker_does_not_lock_on_a_different_room_and_loses_lock(room):
    from tests.test_lidar_localize import disc, box, live_scan, raycast
    rng = np.random.default_rng(13)
    tracker = make_tracker(room, names=("a", "b"))
    hall = np.array(disc(0.0, 0.0, 2.3, sides=40) + box(0.9, 0.2, 0.2, 1.2), np.float64)
    angles, ranges = raycast((0.0, 0.0, 0.0), hall, noise=0.01, dropout=0.1, rng=rng)
    first = tracker.step(angles, ranges)
    second = tracker.step(angles, ranges)
    assert first.status == second.status == pl.SEARCHING
    assert first.tried == ["a"] and second.tried == ["a", "b"]
    state = tracker.step(*live_scan((0.2, -0.1, 0.1), rng, n_movers=1))
    assert state.status == pl.TRACKING
    for k in range(tracker.lose_after):
        state = tracker.step(angles, ranges)
    assert state.status == pl.SEARCHING


def test_add_place_writes_folder_and_library_reads_it(tmp_path, room, monkeypatch):
    from tests.test_lidar_localize import build_map
    from autopark.lidar.occupancy import write_outputs
    counts, states = build_map()
    map_dir = tmp_path / "map"
    write_outputs(counts, states, map_dir, source="sim", source_id="sim", t=0.0)
    write_scene(tmp_path / "scene.ply")
    pairs = tmp_path / "pairs.csv"
    pairs.write_text("x3d,y3d,z3d,x,y,z\n0,0,0,1,1,0\n1,0,0,1,3,0\n0,1,0,-1,1,0\n0,0,1,1,1,2\n", encoding="utf-8")
    root = tmp_path / "dia_diem"
    folder = pl.add_place("sa_ban", map_dir, tmp_path / "scene.ply", pairs=pairs, root=root, max_splats=20)
    data = json.loads((folder / "place.json").read_text(encoding="utf-8"))
    assert data["khop"]["ti_le"] == pytest.approx(2.0) and data["khop"]["rms_m"] < 1e-9
    with pytest.raises(FileExistsError):
        pl.add_place("sa_ban", map_dir, tmp_path / "scene.ply", identity=True, root=root)
    (root / "hong").mkdir()
    (root / "hong" / "place.json").write_text("{}", encoding="utf-8")
    places, problems = pl.load_library(root)
    assert [p.name for p in places] == ["sa_ban"] and len(problems) == 1
    cloud = places[0].load_cloud()
    assert len(cloud) == 20
    source = gs.load_ply(tmp_path / "scene.ply").limited(20)
    expected = 2.0 * source.positions @ np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]]).T + [1, 1, 0]
    assert np.allclose(cloud.positions, expected, atol=1e-5)


def test_panel_without_places_explains_how_to_add_one():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QLabel
    from autopark.ui.fsd_beta_panel import FsdBetaPanel
    QApplication.instance() or QApplication([])
    panel = FsdBetaPanel(library=([], ["hong: thiếu scene.ply"]))
    try:
        text = panel.notice.toolTip()
        assert "places them" in text and "hong: thiếu scene.ply" in text and panel.canvas is None
        assert panel.stack.currentWidget() is panel.schematic
        panel.submit(object())                                              # không có cảnh: bỏ qua, không lỗi
    finally:
        panel.shutdown()
        panel.close()


def test_fsd_without_3dgs_is_a_real_scan_view_and_expires():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.ui.fsd_beta_panel import FsdBetaPanel

    app = QApplication.instance() or QApplication([])
    t = [4.0]
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: t[0])
    panel.resize(900, 640)
    panel.show()
    try:
        assert panel.schematic.evidence is None
        scan = LidarScan(SourceStamp("pi_lidar", t[0], frame_id="lidar"),
                         (0.0, .05, math.pi / 2, -math.pi / 2), (.5, .52, float("nan"), 3.0))
        panel.set_camera_count(2)
        panel.submit(scan, received_at=t[0])
        assert panel.schematic.evidence.usable_beams == 2
        assert panel.schematic.evidence.unknown_sectors > 0
        assert panel.schematic.walls is not None and not panel.schematic.walls.empty
        assert "pi_lidar" in panel.notice.text() and "2/4" in panel.hint.text()
        app.processEvents()
        assert not panel.schematic.grab().isNull()           # vẽ CPU thật, không chỉ cấu trúc data
        t[0] += 1.0
        panel._tick()
        assert panel.schematic.evidence is None and panel.schematic.walls is None
        assert "quá hạn" in panel.notice.text()
        assert panel.sensor_pose_now() is None
    finally:
        panel.shutdown()
        panel.close()


def test_fsd_pose_requires_fresh_fix_and_same_odometry_epoch():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.ui.fsd_beta_panel import FsdBetaPanel

    QApplication.instance() or QApplication([])
    t = [5.0]
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: t[0])
    try:
        def scan():
            return LidarScan(SourceStamp("pi_lidar", t[0], frame_id="lidar"), (0.0,), (.8,))

        panel.submit(scan(), (0, 0, 0), 1, received_at=t[0])
        panel.state = pl.TrackState(pl.TRACKING, pl.Place("test", None, None, None), np.array([1., 2., 0.]))
        panel._fix_at, panel._fix_odom = t[0], (np.array([0., 0., 0.]), 1)
        t[0] += .1
        panel.submit(scan(), (.1, 0, 0), 1, received_at=t[0])
        assert np.allclose(panel.sensor_pose_now(), [1.1, 2, 0])
        t[0] += .1
        panel.submit(scan(), None, 1, received_at=t[0])
        assert panel.sensor_pose_now() is None               # không vẽ vòng mới bằng pose cũ
        t[0] += .1
        panel.submit(scan(), (0, 0, 0), 2, received_at=t[0])
        assert panel.sensor_pose_now() is None               # phiên mới, bỏ khóa trước
    finally:
        panel.shutdown()
        panel.close()


def test_late_background_fix_after_scan_disconnect_cannot_restore_old_pose():
    pytest.importorskip("PySide6")
    from concurrent.futures import Future
    from PySide6.QtWidgets import QApplication
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.ui.fsd_beta_panel import FsdBetaPanel

    QApplication.instance() or QApplication([])
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: 10.)
    try:
        scan = LidarScan(SourceStamp("pi_lidar", 10., frame_id="lidar"), (0.,), (.6,))
        panel.submit(scan, (0, 0, 0), 1, received_at=10.)
        old = Future()
        panel._track_job, panel._track_input = old, (panel._generation, 10., None, 1)
        panel.clear_scan()
        old.set_result(pl.TrackState(pl.TRACKING, pl.Place("test", None, None, None), np.array([.4, .5, 0.])))
        panel._apply_track(old)
        assert panel.state.status == pl.SEARCHING and panel.sensor_pose_now() is None
        assert panel.schematic.evidence is None
    finally:
        panel.shutdown()
        panel.close()


def test_pi_viewer_keeps_fsd_without_removed_3d_tabs():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.ui.remote_sensor_view import RemoteSensorWindow
    QApplication.instance() or QApplication([])
    window = RemoteSensorWindow("", camera_count=4)
    try:
        titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
        assert titles == ["Camera và C1", "Nhìn từ trên (BEV)", "FSD 2D", "FSD 3D"]
        assert window.fsd_beta is not None and window.tabs.indexOf(window.fsd_beta) == 3
        assert getattr(window, "chase_3d", None) is None
    finally:
        window.close()
