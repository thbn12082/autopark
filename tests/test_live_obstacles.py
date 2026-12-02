"""Tấm đứng và bảng che từ LiDAR cho tab 3D bám xe (perception/live_obstacles.py, ui/chase_3d_panel.py)."""
from __future__ import annotations

import math
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from autopark.perception import live_obstacles as lo  # noqa: E402


def test_connected_points_make_one_wall_strip_and_far_points_split():
    wall = np.column_stack([np.linspace(0.6, 0.9, 7), np.full(7, 0.4)])     # 5 cm giữa hai điểm: nối
    lone = np.array([[0.6, -0.6]])                                          # điểm lẻ: tấm hẹp riêng
    walls = lo.obstacle_walls(np.vstack([wall, lone]), (0.18, 0.03), height=0.2)
    assert walls.triangles.shape == ((6 + 1) * 6, 3)                         # 6 đoạn nối + 1 tấm lẻ, mỗi tấm 2 tam giác
    assert walls.top_edges.shape == (7, 2, 3)
    assert walls.triangles[:, 2].min() == 0.0 and walls.triangles[:, 2].max() == pytest.approx(0.2)
    lone_edge = walls.top_edges[-1]
    assert np.hypot(*(lone_edge[1, :2] - lone_edge[0, :2])) == pytest.approx(2 * lo.LONE_HALF_WIDTH_M, abs=1e-6)


def test_points_on_the_car_and_beyond_the_bowl_are_ignored():
    from autopark.perception.surround_view import BODY
    on_car = np.array([[0.05, 0.0], [0.10, 0.02]])
    far = np.array([[3.0, 0.0]])
    walls = lo.obstacle_walls(np.vstack([on_car, far]), (0.18, 0.03), body=BODY)
    assert walls.empty


def test_floor_behind_an_obstacle_is_occluded_for_the_camera_that_sees_the_obstacle():
    cams = np.array([[0.25, 0.0], [-0.05, 0.0]])                            # trước, sau
    obstacle = np.column_stack([np.full(21, 0.6), np.linspace(-0.1, 0.1, 21)])
    table = lo.occlusion_ranges(cams, obstacle)
    floor = np.array([[0.5, 0.0], [0.9, 0.0], [0.9, 0.5]])                  # trước vật, sau vật, lệch hẳn sang bên
    hidden = lo.occluded(table, cams, floor)
    assert hidden[0].tolist() == [False, True, False]
    assert hidden[1].tolist() == [False, True, False]
    assert table.shape == (2, lo.OCCLUSION_BINS) and table.max() == lo.FAR_M


def test_empty_scan_gives_no_walls_and_no_occlusion():
    assert lo.obstacle_walls(np.zeros((0, 2)), (0.18, 0.03)).empty
    assert (lo.occlusion_ranges(np.zeros((4, 2)), np.zeros((0, 2))) == lo.FAR_M).all()


def test_no_return_range_and_self_mask_are_unknown_not_free():
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY

    s = LidarScan(SourceStamp("pi_lidar", 1.0, frame_id="lidar"),
                  (0., math.pi / 2, math.pi, -math.pi / 2, math.pi / 4),
                  (.7, float("nan"), .04, 3., 0.))
    e = lo.scan_evidence(s, LIDAR_MOUNT_XY, body=BODY)
    assert e.total_beams == 5 and e.usable_beams == 1
    assert e.covered[0] and e.unknown_sectors == len(e.covered) - 1
    assert np.allclose(e.points, [[.88, .03]])


def test_walls_do_not_bridge_a_large_angular_gap_at_close_range():
    a = math.radians(60)
    pts = np.array([[.06, 0.], [.06 * math.cos(a), .06 * math.sin(a)]])
    walls = lo.obstacle_walls(pts, (0., 0.), body=None)
    assert len(walls.top_edges) == 2
    assert np.allclose(np.linalg.norm(walls.top_edges[:, 0] - walls.top_edges[:, 1], axis=1),
                       2 * lo.LONE_HALF_WIDTH_M)    # hai tấm điểm lẻ, không nối qua dải chưa biết


def test_novelty_requires_known_free_cells_not_unknown_or_outside():
    from autopark.lidar.localize import LocalizationMap
    from autopark.perception.costmap import GridSpec, FREE, OCCUPIED, UNKNOWN

    grid = GridSpec(0, 1.0, 0, 1.0, .1)
    state = np.full(grid.shape, FREE, np.int8)
    state[2, 2] = OCCUPIED
    state[6, 6] = UNKNOWN
    lmap = LocalizationMap(state, grid)
    points = [[.25, .25], [.55, .55], [.65, .65], [1.2, .5]]
    assert lo.classify_map_returns(lmap, points).tolist() == [
        lo.MAP_MATCHED, lo.MAP_NEW, lo.MAP_UNCERTAIN, lo.MAP_UNCERTAIN]


def test_motion_direction_flips_only_after_real_travel():
    m = lo.MotionDirection(window_s=0.6, threshold_m=0.03)
    heading = math.radians(30.0)
    assert not m.update(0.0, (0.0, 0.0, heading))
    for k in range(1, 6):                                                    # rung 5 mm: chưa đổi
        assert not m.update(0.1 * k, (0.005 * (-1) ** k, 0.0, heading))
    back = -np.array([math.cos(heading), math.sin(heading)])
    for k in range(1, 6):
        reversing = m.update(0.6 + 0.1 * k, (*(back * 0.02 * k), heading))
    assert reversing
    assert m.update(2.0, (0.0, 0.0, heading), epoch=1) is True              # hệ odometry mới: giữ chiều, xóa lịch sử
    assert len(m.history) == 1


def test_chase_panel_builds_walls_and_switches_view_when_reversing():
    pytest.importorskip("PySide6")
    pytest.importorskip("cv2")
    from PySide6.QtWidgets import QApplication
    from autopark.perception import surround_3d as s3
    from autopark.ui.chase_3d_panel import CHASE_PRESETS, ChaseLivePanel, blend_view, view_close

    QApplication.instance() or QApplication([])
    t = [0.0]
    panel = ChaseLivePanel(use_gl=False, floor_from_bev=False, clock=lambda: t[0])
    try:
        assert panel.preset_buttons["bam_sau"].isChecked()
        lidar = np.column_stack([np.linspace(0.6, 0.9, 7), np.full(7, 0.4)])
        panel.submit({}, s3.Overlays(lidar_xy=lidar))
        assert panel.walls is not None and not panel.walls.empty
        assert panel.occlusion.shape == (4, lo.OCCLUSION_BINS)
        assert panel._overlays.walls is panel.walls           # CPU vẫn vẽ khung 3D từ điểm đo
        panel.submit({}, s3.Overlays(lidar_xy=None))
        assert panel.walls is None and panel.occlusion is None
        for k in range(8):                                                   # C1 lùi dần theo trục x
            t[0] = 0.1 * k
            panel.submit({}, None, lidar_pose=(-0.02 * k, 0.0, 0.0), pose_epoch=0)
        assert panel.current_preset == "nhin_lui" and panel.preset_buttons["nhin_lui"].isChecked()
        panel._clear_preset()                                                # kéo tay: không tự đổi nữa
        for k in range(8):
            t[0] = 1.0 + 0.1 * k
            panel.submit({}, None, lidar_pose=(-0.14 + 0.03 * k, 0.0, 0.0), pose_epoch=0)
        assert panel.current_preset == "nhin_lui"
    finally:
        panel.shutdown()
        panel.close()
    a, b = CHASE_PRESETS["bam_sau"][1], CHASE_PRESETS["nhin_lui"][1]
    mid = blend_view(a, b, 0.5)
    assert mid.azimuth_deg in (90.0, 270.0) and not view_close(mid, b)
    assert view_close(blend_view(a, b, 1.0), b)
