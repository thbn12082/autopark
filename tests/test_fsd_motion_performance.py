"""Moving FSD views: shared clock, stable layers, occlusion and lifecycle. No IO."""
import os
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QLineF, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication
from autopark.application.session import SessionState
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, VehicleState
from autopark.perception.live_obstacles import ScanEvidence
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult
from autopark.simulation.rollout import RolloutResult
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.fsd_2d_panel import Fsd2DPanel
from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay


@pytest.fixture
def moving():
    app = QApplication.instance() or QApplication([])
    panel = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: 10.)
    window = Fsd2DPanel(panel)
    for widget in (panel, window):
        for timer in widget.findChildren(QTimer): timer.stop()
    sc = Scenario('offline render test', Bounds(-2, -2, 2, 2), Pose(0, 0, 0), ParkingGoal(Pose(.4, 0, 0)))
    real = SimpleNamespace(warnings=(), bounds=sc.bounds, sources=('test',))
    assert window.use_real_lidar_map(real, sc)
    window.slot_picker.real_map = real, window.session.scenario
    states = [VehicleState(Pose(i*.001, 0, 0), .05, 0, i*.02) for i in range(100)]
    traj = build_trajectory([(s.pose, 1, 0) for s in states], states[-1].pose, window.session.cfg, .05, .04)
    session = window.session
    session._apply_plan(PlanResult('OK', 'fixture', traj), session.plan_version)
    session.preview = RolloutResult(states=states)
    session.state = SessionState.PREVIEW
    window._refresh_all()
    panel.resize(900, 600); panel.show(); app.processEvents()
    panel.drive_bar.refresh(force=True)
    yield app, window, panel
    session.state = SessionState.EDITING
    window.close(); panel.shutdown(); panel.close(); app.processEvents()


def test_first_forward_and_reverse_frames_only_use_prepared_car_art(moving):
    """Bật đèn theo vận tốc khi đang chạy không được dựng lại ảnh xe."""
    from autopark.ui.car_2d_art import _top_view
    from autopark.ui.vehicle_surface import shaded_vehicle
    _, window, panel = moving
    _top_view.cache_clear()
    shaded_vehicle.cache_clear()
    window._rebuild_scene()
    original = _top_view.cache_info()
    before = shaded_vehicle.cache_info()
    image = QImage(256, 160, QImage.Format.Format_ARGB32_Premultiplied)
    frames = []
    for light in (0, -1, 1, 0):
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            painter.translate(57, 80)
            painter.scale(720, -720)
            window.sim_item.set_pose(Pose(0, 0, 0), 0., light)
            window.sim_item.paint(painter, None)
        finally:
            painter.end()
        frames.append(image.copy())
        for compact in (True, False):
            shaded_vehicle(panel.schematic.body, window.session.cfg.wheelbase,
                           window.sim_item.colors[0].name(), compact, light)
    assert frames[0] == frames[3] and frames[0] != frames[1] != frames[2]
    assert _top_view.cache_info().misses == original.misses
    assert _top_view.cache_info().hits == original.hits + 4
    assert shaded_vehicle.cache_info().misses == before.misses


def test_hidden_3d_skips_wall_builds_but_retains_last_c1_points(moving, monkeypatch):
    from autopark.perception import live_obstacles as lo
    _, _, panel = moving
    panel.hide()
    canvas = panel.schematic
    build = Mock(wraps=lo.obstacle_walls)
    monkeypatch.setattr(lo, "obstacle_walls", build)
    for x in (.5, .7, .9):
        sample = ScanEvidence(np.array([[x, .1]]), np.ones(72, bool), "pi_lidar", 1, 1)
        canvas.set_evidence(sample)
        assert canvas.evidence is sample
    build.assert_not_called()
    last = canvas.walls
    assert last is not None and last is canvas.walls
    assert build.call_count == 1 and build.call_args.args[0] is sample.points
    canvas.set_evidence(None)
    assert canvas.walls is None and build.call_count == 1


def test_motion_updates_3d_on_each_2d_tick_without_waiting_for_control_timer(moving, monkeypatch):
    _, window, panel = moving
    bar = panel.drive_bar
    assert not bar.timer.isActive()
    controls = Mock(wraps=bar._sync_selectors)
    monkeypatch.setattr(bar, '_sync_selectors', controls)
    first = panel.schematic.plan_overlay
    for i in range(1, 12):
        window._advance_preview(.02)
        overlay = panel.schematic.plan_overlay
        assert overlay.simulated_vehicle == pytest.approx((i*.001, 0, 0))
        assert overlay.path is first.path  # No re-transforming the route as the ghost moves.
    assert controls.call_count == 0  # Motion did not rebuild selectors/styles.
    assert window.session.vehicle_link is None


def test_2d_and_3d_lights_follow_preview_without_moving_the_reference_car(moving):
    _, window, panel = moving
    start = window.session.scenario.start
    for index, (speed, direction) in enumerate(((.1, 1), (0., 0), (-.1, -1), (0., 0)), 1):
        window.session.preview.states[index] = VehicleState(start, speed, 0., index*.02)
        window._advance_preview(.02)
        assert window.ghost_item.lights == panel.schematic.plan_overlay.lights == direction
        assert window.start_item.lights == 0
    assert window.session.vehicle_link is None


def test_hidden_3d_skips_animation_and_catches_up_without_advancing_session(moving, monkeypatch):
    app, window, panel = moving
    panel.hide(); app.processEvents()
    update = Mock(wraps=panel.schematic.set_plan_overlay)
    monkeypatch.setattr(panel.schematic, 'set_plan_overlay', update)
    window._advance_preview(.1)
    update.assert_not_called()
    index = window._preview_index
    panel.show(); panel.drive_bar.refresh()
    assert window._preview_index == index
    assert panel.schematic.plan_overlay.simulated_vehicle[0] == pytest.approx(index*.001)


def test_provider_rebind_and_shutdown_do_not_leave_duplicate_animation_callbacks(moving, monkeypatch):
    _, window, panel = moving
    for _ in range(4): panel.set_parking_provider(lambda: window)
    refresh = Mock(wraps=panel.drive_bar.refresh)
    monkeypatch.setattr(panel.drive_bar, 'refresh', refresh)
    window._advance_preview(.02)
    assert refresh.call_count == 1
    panel.shutdown(); refresh.reset_mock()
    window._advance_preview(.02)
    refresh.assert_not_called()


def test_2d_motion_keeps_static_diagnostics_cached_and_progress_current(moving, monkeypatch):
    _, window, panel = moving
    check = Mock(wraps=window.session.cusp_check)
    monkeypatch.setattr(window.session, 'cusp_check', check)
    before = window.bar.value()
    for _ in range(6): window._advance_preview(.02)
    check.assert_not_called()
    assert window.bar.value() > before
    assert window.ghost_item.pose().x == pytest.approx(.006)
    window.session.state = SessionState.STOPPED
    window._refresh_status()
    assert 'dừng' in window.phase_tag.text().casefold()


def pixels(pixmap):
    im = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(im.constBits(), np.uint8).reshape(im.height(), im.bytesPerLine()).copy()


def reference_faces(self, painter, view, order, polygons, colors, body_count, moving, goal):
    # Original painter order, without the new display-list cache.
    for index, uv in zip(order, polygons):
        wall = bool(index >= body_count)
        from PySide6.QtGui import QPolygonF
        from PySide6.QtCore import QPointF
        fill=self._wall_color(index-body_count) if wall else colors[index]
        self._paint_face(painter,(QPolygonF([QPointF(*p) for p in uv]),fill,wall))


@pytest.mark.parametrize('preset', ['bam_sau', 'nhin_lui', 'tren'])
def test_cached_faces_preserve_wall_car_occlusion_while_moving(preset, monkeypatch):
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas(); canvas.resize(900, 600); canvas.use_preset(preset)
    # Walls intersect projected car bounds; screen-space layering must remain depth-correct.
    points = np.column_stack((np.linspace(-.4, .65, 70), np.full(70, .11)))
    canvas.set_evidence(ScanEvidence(points, np.ones(72, bool), 'test', 70, 70))
    actual = canvas._paint_sorted_faces
    try:
        previous_commands = None
        for pose in ((-.2, -.1, -.4), (.05, .06, .6), (.4, .2, -.8)):
            canvas.set_plan_overlay(PlanOverlay(goal=(.35, .15, .4), simulated_vehicle=pose))
            canvas._frame_key = None
            monkeypatch.setattr(canvas, '_paint_sorted_faces', actual)
            fast = pixels(canvas.grab())
            commands = canvas._static_face_commands
            if previous_commands is not None: assert commands is previous_commands
            previous_commands = commands
            canvas._frame_key = None
            monkeypatch.setattr(canvas, '_paint_sorted_faces', reference_faces.__get__(canvas))
            reference = pixels(canvas.grab())
            delta = np.abs(fast.astype(int) - reference.astype(int))
            # QPicture serializes coordinates, so edge antialiasing may round slightly.
            assert delta.max() <= 8
            assert delta.mean() < .03
        monkeypatch.setattr(canvas, '_paint_sorted_faces', actual)
        canvas.set_evidence(None)
        cleared = pixels(canvas.grab())
        # Xem trước có xe ảo dùng nhóm tường tĩnh; bỏ tường phải làm mới nhóm đó.
        assert canvas._static_face_commands is not previous_commands
        assert all(not item[2] for item in canvas._static_face_commands)
        canvas._frame_key = None
        monkeypatch.setattr(canvas, '_paint_sorted_faces', reference_faces.__get__(canvas))
        expected = pixels(canvas.grab())
        delta = np.abs(cleared.astype(int) - expected.astype(int))
        assert delta.max() <= 8 and delta.mean() < .03
    finally:
        canvas.close(); app.processEvents()
