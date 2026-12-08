"""Offline metric geometry and interaction checks; no device or planner is started."""
from __future__ import annotations

from dataclasses import replace
import json
import math
import os
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("cv2")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Pose, VehicleConfig
from autopark.geometry.footprint import body_corners
from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.perception.surround_view import LIDAR_MOUNT_XY
from autopark.ui.lidar_schematic import (
    GRID_SPACING_M, LidarSchematicCanvas, OVERLAY_Z_M, PlanOverlay, SCHEMATIC_PRESETS,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def measured():
    path = Path(__file__).resolve().parents[1] / "configs" / "vehicle_measured.json"
    return VehicleConfig.from_dict(json.loads(path.read_text(encoding="utf-8")))


@pytest.fixture
def canvas(qapp, measured):
    widget = LidarSchematicCanvas()
    widget.resize(1000, 700)
    widget.set_vehicle_config(measured)
    yield widget
    widget.close()


def screen(canvas, xy, z=0.0):
    view = replace(canvas.view, width=canvas.width(), height=canvas.height())
    u, v, ok = view.project(np.array([[*xy, z]]))
    assert ok[0] and 0 <= u[0] < canvas.width() and 0 <= v[0] < canvas.height()
    return QPointF(float(u[0]), float(v[0]))


def mouse(canvas, kind, position, button=Qt.MouseButton.LeftButton):
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    event = QMouseEvent(kind, position, position, button, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(canvas, event)


def test_measured_body_and_goal_use_session_footprint_without_inflation(canvas, measured):
    b = canvas.body
    assert (b.x_min, b.x_max, b.y_min, b.y_max) == pytest.approx((-.047, .247, -.080, .080))
    quads, _, _ = canvas._quad_geometry(b, None)
    assert np.ptp(quads[:, :, 0]) == pytest.approx(.294)
    assert np.ptp(quads[:, :, 1]) == pytest.approx(.160)
    pose = Pose(.63, -.42, 1.17)
    goal, heading = canvas._goal_geometry((pose.x, pose.y, pose.yaw))
    expected = body_corners(measured, pose)
    # Compare corner sets independently of each renderer's winding order.
    assert min(np.max(np.abs(goal[:, :2] - np.roll(expected, n, axis=0)))
               for n in range(4)) < 1e-12
    assert np.linalg.norm(goal[1] - goal[0]) == pytest.approx(.294)
    assert np.linalg.norm(goal[2] - goal[1]) == pytest.approx(.160)
    np.testing.assert_allclose(goal[:, 2], 0)
    arrow = heading[0, 1] - heading[0, 0]
    assert math.atan2(arrow[1], arrow[0]) == pytest.approx(pose.yaw)
    local_arrow = canvas._heading_geometry(b, s3.BODY_HEIGHT_M)
    assert np.all(b.contains(local_arrow[:, :, 0], local_arrow[:, :, 1]))


def test_changing_vehicle_updates_body_and_walls_but_preserves_evidence(canvas, measured, monkeypatch):
    evidence = lo.ScanEvidence(np.array([[.40, .01], [.41, .01], [1., .5]]),
                               np.zeros(lo.SCAN_SECTORS, bool), "offline", 3, 12)
    canvas.set_evidence(evidence)
    original_points, original_covered = evidence.points.copy(), evidence.covered.copy()
    old_walls = canvas.walls
    larger = replace(measured, wheelbase=.40, width=.30, front_overhang=.08, rear_overhang=.10)
    canvas.set_vehicle_config(larger)
    assert canvas.body.x_max - canvas.body.x_min == pytest.approx(.58)
    assert canvas.body.y_max - canvas.body.y_min == pytest.approx(.30)
    assert len(canvas.walls.top_edges) < len(old_walls.top_edges)
    assert canvas.evidence is evidence and evidence.unknown_sectors == lo.SCAN_SECTORS
    np.testing.assert_array_equal(evidence.points, original_points)
    np.testing.assert_array_equal(evidence.covered, original_covered)
    update = Mock()
    monkeypatch.setattr(canvas, "update", update)
    canvas.set_vehicle_config(larger)
    update.assert_not_called()


def test_lidar_ranges_and_mount_share_vehicle_meter_units(canvas):
    scan = LidarScan(SourceStamp("offline", 0., frame_id="lidar"),
                     (0., math.pi / 2, math.pi), (.5, .5, .5))
    evidence = lo.scan_evidence(scan, LIDAR_MOUNT_XY, body=canvas.body)
    np.testing.assert_allclose(evidence.points,
                               [[.68, .03], [.18, .53], [-.32, .03]], atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(evidence.points - LIDAR_MOUNT_XY, axis=1), .5)
    canvas.set_evidence(evidence)
    assert np.max(canvas.walls.top_edges[:, :, 2]) == pytest.approx(lo.WALL_HEIGHT_M)


def test_overhead_same_plane_body_goal_grid_and_objects_have_equal_metric_scale(canvas):
    canvas.use_preset("tren")
    assert canvas.view.elevation_deg == 90.0
    ground_body, _ = canvas._goal_geometry((0, 0, 0))
    far_body, _ = canvas._goal_geometry((1.1, -.7, .8))
    view = replace(canvas.view, width=canvas.width(), height=canvas.height())
    near_uv, _ = canvas._project(view, ground_body)
    far_uv, _ = canvas._project(view, far_body)
    grid_edge = np.array([[0, 0, 0], [GRID_SPACING_M, 0, 0]])
    grid_uv, _ = canvas._project(view, grid_edge)
    pixels_per_meter = np.linalg.norm(grid_uv[1] - grid_uv[0]) / GRID_SPACING_M
    for uv in (near_uv, far_uv):
        assert np.linalg.norm(uv[1] - uv[0]) == pytest.approx(.294 * pixels_per_meter)
        assert np.linalg.norm(uv[2] - uv[1]) == pytest.approx(.160 * pixels_per_meter)
    # Existing slot/obstacle paint offset is 4 mm; scale comparison must use the same plane.
    corners = np.array([[.6, .2], [.894, .2], [.894, .36], [.6, .36]])
    canvas.set_plan_overlay(PlanOverlay(slots=((8, corners),), obstacles=(corners,)))
    _, slot_uv, _ = canvas._slot_screen(view)[0]
    offset_goal = ground_body + [.647, .28, OVERLAY_Z_M]
    offset_uv, _ = canvas._project(view, offset_goal)
    np.testing.assert_allclose(slot_uv, offset_uv, atol=1e-10)


@pytest.mark.parametrize("preset", tuple(SCHEMATIC_PRESETS))
def test_ground_inverse_roundtrip_for_presets_and_zoom(canvas, preset):
    canvas.use_preset(preset)
    for distance in (.6, 1.3, 3.4, 8.):
        canvas.view = replace(canvas.view, distance_m=distance)
        for point in ((0., 0.), (.11, -.12), (.25, .10)):
            p = screen(canvas, point)
            assert canvas.ground_point_at(p.x(), p.y()) == pytest.approx(point, abs=1e-11)


def test_ground_inverse_roundtrip_for_arbitrary_orbit_fov_target_and_widget_size(canvas):
    rng = np.random.default_rng(8012)
    for _ in range(60):
        canvas.resize(int(rng.integers(500, 1400)), int(rng.integers(500, 900)))
        target = (*rng.uniform(-.3, .3, 2), float(rng.uniform(0., .1)))
        canvas.view = s3.View(azimuth_deg=float(rng.uniform(-720, 720)),
                              elevation_deg=float(rng.uniform(15, 90)),
                              distance_m=float(rng.uniform(.6, 8)),
                              fov_deg=float(rng.uniform(40, 100)), target=target)
        point = np.asarray(target[:2]) + rng.uniform(-.08, .08, 2)
        p = screen(canvas, point)
        assert canvas.ground_point_at(p.x(), p.y()) == pytest.approx(point, abs=1e-10)


def test_ground_inverse_rejects_sky_horizon_nonfinite_and_outside_canvas(canvas):
    canvas.view = replace(canvas.view, elevation_deg=0., target=(0, 0, .2))
    assert canvas.ground_point_at(canvas.width() / 2 - .5, canvas.height() / 2 - .5) is None
    assert canvas.ground_point_at(canvas.width() / 2, 0) is None
    for x, y in ((math.nan, 10), (10, math.inf), (-1, 20), (20, -1),
                 (canvas.width(), 20), (20, canvas.height())):
        assert canvas.ground_point_at(x, y) is None


@pytest.mark.parametrize("preset", ("tren", "bam_sau", "nhin_lui"))
def test_goal_click_preserves_heading_and_drag_uses_ground_not_screen_angle(canvas, preset):
    canvas.use_preset(preset)
    initial = PlanOverlay(goal=(.1, .2, .72))
    canvas.set_plan_overlay(initial)
    callbacks, slots, orbit = [], [], []
    canvas.on_goal_selected = lambda *goal: callbacks.append(goal)
    canvas.on_slot_clicked = slots.append
    canvas.on_manual_view = lambda: orbit.append(True)
    canvas.set_goal_mode(True)
    start = (.55, -.30)
    point = screen(canvas, start)
    original_view = canvas.view
    mouse(canvas, QEvent.Type.MouseButtonPress, point)
    canvas.set_goal_mode(True)  # A control refresh must not cancel an ongoing gesture.
    assert callbacks == []
    mouse(canvas, QEvent.Type.MouseButtonRelease, point)
    assert callbacks[-1] == pytest.approx((*start, .72))
    end = screen(canvas, (.76, -.05))
    mouse(canvas, QEvent.Type.MouseButtonPress, point)
    mouse(canvas, QEvent.Type.MouseMove, end)
    assert canvas._goal_preview == pytest.approx((*start, math.atan2(.25, .21)))
    assert len(callbacks) == 1
    mouse(canvas, QEvent.Type.MouseButtonRelease, end)
    assert callbacks[-1] == pytest.approx((*start, math.atan2(.25, .21)))
    assert canvas.view == original_view and not slots and not orbit
    assert canvas.plan_overlay is initial  # caller owns goal validation/session mutation


def test_explicit_click_without_existing_goal_and_invalid_gesture_do_not_actuate(canvas):
    canvas.use_preset("tren")
    canvas.set_goal_mode(True)
    chosen = []
    canvas.on_goal_selected = lambda *goal: chosen.append(goal)
    p = screen(canvas, (.4, .3))
    mouse(canvas, QEvent.Type.MouseButtonPress, p)
    mouse(canvas, QEvent.Type.MouseButtonRelease, p)
    assert chosen == [pytest.approx((.4, .3, 0.))]
    mouse(canvas, QEvent.Type.MouseButtonPress, p)
    mouse(canvas, QEvent.Type.MouseButtonRelease, QPointF(-1, -1))
    assert len(chosen) == 1
    mouse(canvas, QEvent.Type.MouseButtonPress, p, Qt.MouseButton.RightButton)
    mouse(canvas, QEvent.Type.MouseButtonRelease, p, Qt.MouseButton.RightButton)
    assert len(chosen) == 1
    mouse(canvas, QEvent.Type.MouseButtonPress, p)
    canvas.set_goal_mode(False)
    mouse(canvas, QEvent.Type.MouseButtonRelease, p)
    assert len(chosen) == 1


def test_goal_only_overlay_repaints_on_position_heading_and_clear(canvas, monkeypatch):
    update = Mock()
    monkeypatch.setattr(canvas, "update", update)
    for goal in ((.5, .1, 0.), (.5, .1, .3), (.6, .1, .3)):
        overlay = PlanOverlay(goal=goal)
        assert not overlay.empty
        canvas.set_plan_overlay(overlay)
        assert canvas.plan_overlay.goal == goal
    assert update.call_count == 3
    canvas.set_plan_overlay(PlanOverlay(goal=(.6, .1, .3)))
    assert update.call_count == 3
    canvas.set_plan_overlay(PlanOverlay())
    assert update.call_count == 4 and canvas.plan_overlay is None


def test_goal_only_overlay_draws_metric_footprint_heading_and_unknown_legend(canvas, monkeypatch):
    canvas.use_preset("tren")
    goal = (.7, .3, -.5)
    canvas.set_plan_overlay(PlanOverlay(goal=goal))
    polygons, lines = Mock(), Mock()
    monkeypatch.setattr(canvas, "_poly", polygons)
    monkeypatch.setattr(canvas, "_lines", lines)
    view = replace(canvas.view, width=canvas.width(), height=canvas.height())
    image = QImage(canvas.size(), QImage.Format.Format_RGB32)
    painter = QPainter(image)
    try:
        canvas._draw_plan_overlay(painter, view)
        canvas._draw_metric_reference(painter)
    finally:
        painter.end()
    corners, heading = canvas._goal_geometry(goal)
    projected, _ = canvas._project(view, corners)
    np.testing.assert_allclose(polygons.call_args.args[1], projected)
    np.testing.assert_allclose(lines.call_args.args[2], heading)
    legend = " ".join(canvas.metric_reference())
    for text in ("0.40 m", "0.294 × 0.160 m", "mặt đất", "minh họa", "chưa biết"):
        assert text in legend
    canvas.use_preset("bam_sau")
    assert "Phối cảnh" in " ".join(canvas.metric_reference())
    assert "chưa đo" in canvas.toolTip()
    assert canvas.evidence is None and canvas.walls is None


def test_old_slot_click_and_orbit_work_outside_goal_mode(canvas, qapp):
    canvas.use_preset("tren")
    canvas.set_plan_overlay(PlanOverlay(slots=((4, ((.5, .1), (.9, .1), (.9, .4), (.5, .4))),)))
    picked, manual, goals = [], [], []
    canvas.on_slot_clicked = picked.append
    canvas.on_manual_view = lambda: manual.append(True)
    canvas.on_goal_selected = lambda *goal: goals.append(goal)
    canvas.show()
    qapp.processEvents()
    point = screen(canvas, (.7, .25), OVERLAY_Z_M).toPoint()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    assert picked == [4] and not manual and not goals
    original = canvas.view
    mouse(canvas, QEvent.Type.MouseButtonPress, QPointF(point))
    mouse(canvas, QEvent.Type.MouseMove, QPointF(point + QPoint(50, -30)))
    mouse(canvas, QEvent.Type.MouseButtonRelease, QPointF(point + QPoint(50, -30)))
    assert canvas.view != original and manual == [True] and picked == [4] and not goals
    assert not canvas.grab().isNull()


def test_wheel_zoom_retains_inverse_and_cancels_in_progress_goal(canvas):
    canvas.use_preset("tren")
    canvas.set_goal_mode(True)
    selected = Mock()
    canvas.on_goal_selected = selected
    p = screen(canvas, (.4, .2))
    mouse(canvas, QEvent.Type.MouseButtonPress, p)
    event = QWheelEvent(p, p, QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(canvas, event)
    assert canvas.view.distance_m == pytest.approx(SCHEMATIC_PRESETS["tren"].distance_m / 1.1)
    mouse(canvas, QEvent.Type.MouseButtonRelease, p)
    selected.assert_not_called()
    after = screen(canvas, (.4, .2))
    assert canvas.ground_point_at(after.x(), after.y()) == pytest.approx((.4, .2))
