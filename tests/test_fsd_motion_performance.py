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
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, wall)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(223, 139, 74, 40) if wall else colors[index])
        self._poly(painter, uv)
        if wall:
            painter.setPen(QPen(QColor(242, 170, 102, 190), 1.15))
            painter.drawLine(QLineF(*uv[2], *uv[3]))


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
