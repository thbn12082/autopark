"""Offline target-car gestures; no planner, bridge, serial port or vehicle commands."""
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
from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from autopark.domain.types import VehicleConfig
from autopark.ui import lidar_schematic as schematic
from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay, SCHEMATIC_PRESETS


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas(qapp):
    cfg = VehicleConfig.from_dict(json.loads(
        (Path(__file__).resolve().parents[1] / "configs" / "vehicle_measured.json")
        .read_text(encoding="utf-8")))
    widget = LidarSchematicCanvas()
    widget.resize(1000, 700)
    widget.set_vehicle_config(cfg)
    widget.set_goal_editable(True)
    yield widget
    widget.close()


def screen(canvas, xy, z=0.):
    uv, valid = canvas._project(canvas._current_view(), np.array([[*xy, z]]))
    assert valid[0] and 0 <= uv[0, 0] < canvas.width() and 0 <= uv[0, 1] < canvas.height()
    return QPointF(*uv[0])


def mouse(canvas, kind, position, button=Qt.MouseButton.LeftButton):
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
    QApplication.sendEvent(canvas, QMouseEvent(
        kind, position, position, button, buttons, Qt.KeyboardModifier.NoModifier))


def press(canvas, point):
    mouse(canvas, QEvent.Type.MouseButtonPress, point)


def move(canvas, point):
    mouse(canvas, QEvent.Type.MouseMove, point)


def release(canvas, point):
    mouse(canvas, QEvent.Type.MouseButtonRelease, point)


def begin_drag(canvas, *, draft=False):
    canvas.use_preset("tren")
    field = "draft_goal" if draft else "goal"
    canvas.set_plan_overlay(PlanOverlay(**{field: (.45, .3, .6)}, goal_context=("map-a", 1)))
    start = screen(canvas, (.45, .3))
    end = screen(canvas, (.65, .2))
    press(canvas, start)
    move(canvas, end)
    assert canvas._target_drag is not None and canvas._goal_preview is not None
    return end


@pytest.mark.parametrize("preset", tuple(SCHEMATIC_PRESETS))
@pytest.mark.parametrize("draft", (False, True))
def test_body_drag_preserves_grab_offset_yaw_and_camera_and_commits_once(canvas, preset, draft):
    canvas.use_preset(preset)
    goal = (.45, .3, .7)
    overlay = PlanOverlay(**{"draft_goal" if draft else "goal": goal}, goal_context=("map", 2))
    canvas.set_plan_overlay(overlay)
    selected, orbit, slots = Mock(), Mock(), Mock()
    canvas.on_goal_selected, canvas.on_manual_view, canvas.on_slot_clicked = selected, orbit, slots
    base_view = canvas.view
    # Grab the roof off-centre, not the rear axle. Use z=0 inverse even in 3D:
    # keeping its initial ground offset makes the body remain under the cursor.
    start = screen(canvas, (goal[0] + .05, goal[1] + .02), .065)
    assert canvas._goal_hit_at(start) == "translate"
    ground = canvas.ground_point_at(start.x(), start.y())
    end = screen(canvas, (ground[0] + .18, ground[1] - .13))
    press(canvas, start)
    move(canvas, end)
    expected = (.63, .17, .7)
    assert canvas._goal_preview == pytest.approx(expected, abs=1e-11)
    selected.assert_not_called()
    assert canvas.plan_overlay is overlay
    assert overlay.goal == (None if draft else goal)
    release(canvas, end)
    release(canvas, end)
    assert selected.call_count == 1
    assert selected.call_args.args == pytest.approx(expected, abs=1e-11)
    assert canvas.view == base_view
    orbit.assert_not_called()
    slots.assert_not_called()
    assert canvas._goal_preview is None and canvas._target_drag is None
    assert canvas._display_goal() == goal  # Only the caller can accept a new pose.


@pytest.mark.parametrize("preset", tuple(SCHEMATIC_PRESETS))
@pytest.mark.parametrize("yaw", (.25, 2.95, -2.95))
def test_rotation_is_ground_angle_around_rear_axle_with_handle_grab_offset(canvas, preset, yaw):
    canvas.use_preset(preset)
    goal = (.45, .25, yaw)
    canvas.set_plan_overlay(PlanOverlay(goal=goal))
    selected, orbit = Mock(), Mock()
    canvas.on_goal_selected, canvas.on_manual_view = selected, orbit
    base_view = canvas.view
    handle = canvas.goal_handle_at()
    assert handle is not None
    start = handle + QPointF(3., -2.)
    assert canvas._goal_hit_at(start) == "rotate"
    ground = np.array(canvas.ground_point_at(start.x(), start.y()))
    relative = ground - goal[:2]
    delta = .75
    c, s = math.cos(delta), math.sin(delta)
    end = screen(canvas, np.array(goal[:2]) + np.array([[c, -s], [s, c]]) @ relative)
    press(canvas, start)
    move(canvas, start)
    assert canvas._goal_preview == pytest.approx(goal, abs=1e-11)  # no initial yaw jump
    move(canvas, end)
    expected = (*goal[:2], math.atan2(math.sin(yaw + delta), math.cos(yaw + delta)))
    assert canvas._goal_preview == pytest.approx(expected, abs=1e-11)
    selected.assert_not_called()
    release(canvas, end)
    assert selected.call_count == 1 and selected.call_args.args == pytest.approx(expected, abs=1e-11)
    assert canvas.view == base_view
    orbit.assert_not_called()


def test_identical_periodic_refresh_and_playback_do_not_cancel_drag_or_repaint(canvas, monkeypatch):
    end = begin_drag(canvas, draft=True)
    drag, preview, overlay = canvas._target_drag, canvas._goal_preview, canvas.plan_overlay
    selected, repaint = Mock(), Mock()
    canvas.on_goal_selected = selected
    monkeypatch.setattr(canvas, "update", repaint)
    for _ in range(4):
        canvas.set_goal_editable(True)
        canvas.set_goal_mode(False)
        canvas.set_vehicle_config(replace(canvas._vehicle_config))
        canvas.set_plan_overlay(replace(overlay))
    repaint.assert_not_called()
    canvas.set_plan_overlay(replace(overlay, path=((((0., 0.), (.2, .3)), 1),),
                                    simulated_vehicle=(.1, .1, .2)))
    assert canvas._target_drag is drag and canvas._goal_preview == preview
    release(canvas, end)
    assert selected.call_count == 1 and selected.call_args.args == pytest.approx(preview)


@pytest.mark.parametrize("change", (
    "lock", "disable_widget", "context", "clear", "goal", "draft", "slot", "obstacle",
    "chosen", "wheel", "preset", "config_body", "config_limits", "view", "resize", "hide",
))
def test_context_config_camera_and_locks_cancel_without_callback(canvas, qapp, change):
    canvas.show()
    qapp.processEvents()
    end = begin_drag(canvas)
    selected = Mock()
    canvas.on_goal_selected = selected
    overlay = canvas.plan_overlay
    if change == "lock":
        canvas.set_goal_editable(False)
        canvas.set_goal_editable(True)  # re-enabling does not revive the released gesture
    elif change == "disable_widget":
        canvas.setEnabled(False)
        canvas.setEnabled(True)
    elif change == "context":
        canvas.set_plan_overlay(replace(overlay, goal_context=("map-b", 1)))
    elif change == "clear":
        canvas.set_plan_overlay(None)
    elif change == "goal":
        canvas.set_plan_overlay(replace(overlay, goal=(.46, .3, .6)))
    elif change == "draft":
        canvas.set_plan_overlay(replace(overlay, goal=None, draft_goal=overlay.goal))
    elif change == "slot":
        canvas.set_plan_overlay(replace(overlay, slots=((3, ((0., 0.), (1., 0.), (1., 1.), (0., 1.))),)))
    elif change == "obstacle":
        canvas.set_plan_overlay(replace(overlay, obstacles=(((0., 0.), (1., 0.), (1., 1.), (0., 1.)),)))
    elif change == "chosen":
        canvas.set_plan_overlay(replace(overlay, chosen=2))
    elif change == "wheel":
        QApplication.sendEvent(canvas, QWheelEvent(
            end, end, QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    elif change == "preset":
        canvas.use_preset("bam_sau")
    elif change == "config_body":
        canvas.set_vehicle_config(replace(canvas._vehicle_config, width=.18))
    elif change == "config_limits":
        canvas.set_vehicle_config(replace(canvas._vehicle_config, max_speed=.1))
    elif change == "view":
        canvas.view = replace(canvas.view, azimuth_deg=75.)
        move(canvas, end)
    elif change == "resize":
        canvas.resize(1050, 750)
    elif change == "hide":
        canvas.hide()
    assert canvas._target_drag is None and canvas._goal_preview is None
    release(canvas, end)
    selected.assert_not_called()


def test_in_place_submillimetre_map_edit_cancels_gesture(canvas):
    canvas.use_preset("tren")
    corners = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]])
    overlay = PlanOverlay(goal=(.45, .3, .6), obstacles=(corners,))
    canvas.set_plan_overlay(overlay)
    p = screen(canvas, (.45, .3))
    press(canvas, p)
    assert canvas._target_drag is not None
    selected = Mock()
    canvas.on_goal_selected = selected
    corners[0, 0] = .000001  # smaller than the existing visual overlay rounding
    canvas.set_plan_overlay(overlay)
    assert canvas._target_drag is None
    release(canvas, p)
    selected.assert_not_called()


def test_target_hit_margin_is_pixels_only_and_draft_is_not_selection(canvas):
    canvas.use_preset("tren")
    goal = (.45, .3, 0.)
    canvas.set_plan_overlay(PlanOverlay(draft_goal=goal, goal_context=("map",)))
    selected = Mock()
    canvas.on_goal_selected = selected
    assert not canvas.plan_overlay.empty and canvas.plan_overlay.goal is None
    assert canvas._display_goal() == goal
    corners, _ = canvas._goal_geometry(goal)
    assert np.ptp(corners[:, 0]) == pytest.approx(.294)
    assert np.ptp(corners[:, 1]) == pytest.approx(.160)
    rear = screen(canvas, (goal[0] + canvas.body.x_min, goal[1]))
    centre = screen(canvas, (goal[0] + .1, goal[1]))
    direction = rear - centre
    direction /= math.hypot(direction.x(), direction.y())
    outside = rear + direction * 8.
    assert canvas._goal_hit_at(outside) == "translate"
    ground = canvas.ground_point_at(outside.x(), outside.y())
    assert ground[0] < goal[0] + canvas.body.x_min
    selected.assert_not_called()
    # An explicit click accepts the existing draft pose, once, via the callback.
    press(canvas, outside)
    release(canvas, outside)
    assert selected.call_count == 1 and selected.call_args.args == pytest.approx(goal)
    assert canvas.plan_overlay.goal is None


def test_empty_ground_orbits_and_slot_click_survives_outside_target(canvas):
    canvas.use_preset("tren")
    corners = ((-.7, -.5), (-.3, -.5), (-.3, -.2), (-.7, -.2))
    canvas.set_plan_overlay(PlanOverlay(goal=(.45, .3, .4), slots=((4, corners),)))
    selected, slot, orbit = Mock(), Mock(), Mock()
    canvas.on_goal_selected, canvas.on_slot_clicked, canvas.on_manual_view = selected, slot, orbit
    p = screen(canvas, (-.5, -.35))
    assert canvas._goal_hit_at(p) is None
    press(canvas, p)
    release(canvas, p)
    slot.assert_called_once_with(4)
    base = canvas.view
    press(canvas, p)
    move(canvas, p + QPointF(45., -25.))
    release(canvas, p + QPointF(45., -25.))
    assert canvas.view != base and orbit.call_count == 1
    assert slot.call_count == 1
    selected.assert_not_called()


def test_clicking_accepted_target_or_handle_does_not_invalidate_a_plan(canvas):
    canvas.use_preset("tren")
    canvas.set_plan_overlay(PlanOverlay(goal=(.45, .3, .6)))
    selected = Mock()
    canvas.on_goal_selected = selected
    for point in (screen(canvas, (.45, .3)), canvas.goal_handle_at()):
        press(canvas, point)
        release(canvas, point)
    selected.assert_not_called()


def test_legacy_click_place_and_direct_edit_are_independent(canvas):
    canvas.use_preset("tren")
    canvas.set_goal_mode(True)
    canvas.set_goal_editable(False)
    selected = Mock()
    canvas.on_goal_selected = selected
    p = screen(canvas, (.4, .2))
    press(canvas, p)
    release(canvas, p)
    assert selected.call_args.args == pytest.approx((.4, .2, 0.))
    canvas.set_plan_overlay(PlanOverlay(goal=(.4, .2, .5)))
    canvas.set_goal_editable(True)
    press(canvas, p)
    assert canvas._target_drag is not None and canvas._goal_drag is None
    canvas.set_goal_editable(False)
    release(canvas, p)
    assert selected.call_count == 1


def test_invalid_release_and_non_left_buttons_never_commit(canvas):
    end = begin_drag(canvas)
    selected = Mock()
    canvas.on_goal_selected = selected
    release(canvas, QPointF(-1., -1.))
    assert canvas._goal_preview is None and canvas._target_drag is None
    for button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
        p = screen(canvas, (.45, .3))
        mouse(canvas, QEvent.Type.MouseButtonPress, p, button)
        mouse(canvas, QEvent.Type.MouseMove, end, button)
        mouse(canvas, QEvent.Type.MouseButtonRelease, end, button)
    selected.assert_not_called()


def test_green_target_mesh_shares_scale_depth_pipeline_and_idle_cache(canvas, monkeypatch):
    canvas.use_preset("tren")
    goal, simulated = (.6, .35, .4), (-.6, .35, -.4)
    canvas.set_plan_overlay(PlanOverlay(draft_goal=goal, simulated_vehicle=simulated))
    mesh = Mock(wraps=schematic._vehicle_faces)
    monkeypatch.setattr(schematic, "_vehicle_faces", mesh)
    frame = canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    assert not frame.isNull()
    paints = {call.args[2] for call in mesh.call_args_list if len(call.args) == 3}
    assert {"#35d595", "#b6a0ef"} <= paints
    pixels = np.frombuffer(frame.constBits(), np.uint8).reshape(frame.height(), frame.bytesPerLine())
    rgb = pixels[:, :frame.width() * 4].reshape(frame.height(), frame.width(), 4)[:, :, :3].astype(int)
    green = (rgb[:, :, 1] > rgb[:, :, 0] + 50) & (rgb[:, :, 1] > rgb[:, :, 2] + 25)
    purple = (rgb[:, :, 0] > 110) & (rgb[:, :, 2] > rgb[:, :, 1] + 25)
    assert np.count_nonzero(green) > 100 and np.count_nonzero(purple) > 50
    model, _, _, _ = schematic._vehicle_faces(canvas.body, canvas.wheelbase, "#35d595")
    white, _, _, _ = schematic._vehicle_faces(canvas.body, canvas.wheelbase)
    np.testing.assert_array_equal(model, white)
    draw = Mock(wraps=canvas._project_quads)
    monkeypatch.setattr(canvas, "_project_quads", draw)
    canvas.set_plan_overlay(replace(canvas.plan_overlay))
    canvas.grab()
    draw.assert_not_called()
    canvas.set_goal_editable(False)
    canvas.grab()
    assert draw.call_count == 1 and canvas.goal_handle_at() is None
