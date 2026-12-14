"""Kiểm giao diện FSD 2D riêng bằng dữ liệu tổng hợp, không kết nối thiết bị."""
import os
from concurrent.futures import Future
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
from PySide6.QtCore import QPoint, QRect, QTimer
from PySide6.QtWidgets import QApplication, QAbstractButton

from autopark.application.session import SessionState
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.ui.fsd_2d_panel import Fsd2DPanel
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.simulation.world import SimWorld


@pytest.fixture
def cockpit():
    app = QApplication.instance() or QApplication([])
    fsd = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: 10.)
    panel = Fsd2DPanel(fsd)
    for widget in (panel, fsd):
        for timer in widget.findChildren(QTimer):
            timer.stop()
    panel.resize(1240, 820)
    panel.show()
    app.processEvents()
    yield app, panel, fsd
    panel.session.state = SessionState.EDITING
    panel.slot_picker._map_future = None
    panel.close()
    fsd.shutdown()
    fsd.close()
    app.processEvents()


def install_map(panel, obstacles=()):
    sc = Scenario('Bản đồ tổng hợp', Bounds(-2, -2, 2, 2), Pose(0, 0, 0),
                  ParkingGoal(Pose(0, 0, 0)), obstacles=list(obstacles))
    real = SimpleNamespace(warnings=(), bounds=sc.bounds, sources=('synthetic',))
    assert panel.use_real_lidar_map(real, sc)
    panel.slot_picker.real_map = real, panel.session.scenario
    panel._refresh_all()
    panel.fsd.drive_bar.refresh(force=True)
    panel._refresh_status()


@pytest.mark.parametrize('width', [1240, 700, 500, 360])
@pytest.mark.parametrize('mapped', [False, True])
def test_only_two_idle_buttons_fit_and_extra_controls_stay_hidden(cockpit, width, mapped):
    app, panel, _ = cockpit
    if mapped:
        install_map(panel)
    panel.resize(width, 760)
    app.processEvents()
    panel._refresh_mode_widgets()
    panel._refresh_status()
    panel._arrange_cockpit(panel.stage.width(), panel.stage.height())
    app.processEvents()
    visible = [b for b in panel.findChildren(QAbstractButton) if b.isVisible()]
    assert set(visible) == {panel.plan_action, panel.follow_action}
    assert [panel.plan_action.text(), panel.follow_action.text()] == ['Lập đường', 'Đi bám đường']
    assert panel.width() == width
    for widget in (panel.header, panel.fsd_legend, panel.fsd_actions):
        assert panel.stage.rect().contains(widget.geometry())
    for button in visible:
        rect = QRect(button.mapTo(panel.fsd_actions, QPoint()), button.size())
        assert panel.fsd_actions.rect().contains(rect)
        assert button.fontMetrics().horizontalAdvance(button.text()) + 24 <= button.width()
    assert not panel.plan_action.isEnabled()  # Xe đích nháp chưa được xác nhận.
    assert not panel.follow_action.isEnabled()
    assert panel.live_scan.isVisible() != mapped
    assert panel.view.isVisible() == mapped


@pytest.mark.parametrize('state', [SessionState.PLANNING, SessionState.RUNNING, SessionState.STOPPING])
def test_stop_is_visible_and_rechecks_service_permission(cockpit, monkeypatch, state):
    app, panel, _ = cockpit
    install_map(panel)
    stop = Mock()
    monkeypatch.setattr(panel, 'stop', stop)
    panel.session.state = state
    panel._sync_fsd_controls()
    app.processEvents()
    assert panel.stop_action.isVisible() and panel.stop_action.isEnabled()
    panel.stop_action.click()
    stop.assert_called_once()
    # Quyền đổi sau lúc vẽ: nút cũ không được vượt qua dịch vụ.
    panel.session.state = SessionState.EDITING
    panel.stop_action.click()
    stop.assert_called_once()
    panel._sync_fsd_controls()
    assert panel.stop_action.isHidden()


def test_plan_and_follow_dispatch_once_and_do_not_bypass_changed_state(cockpit, monkeypatch):
    _, panel, fsd = cockpit
    install_map(panel)
    assert panel._commit_goal_pose(Pose(.5, .1, 0))
    plan, run = Mock(), Mock()
    monkeypatch.setattr(panel, 'plan', plan)
    monkeypatch.setattr(panel, 'run', run)
    panel._sync_fsd_controls()
    assert panel.plan_action.isEnabled()
    panel.plan_action.click()
    plan.assert_called_once()
    panel.session.state = SessionState.READY
    panel._sync_fsd_controls()
    assert panel.follow_action.isEnabled()
    panel.follow_action.click()
    run.assert_called_once()
    panel.session.state = SessionState.PLANNING
    panel.follow_action.click()
    run.assert_called_once()
    assert fsd.drive_bar.bridge.window.session is panel.session


@pytest.mark.parametrize('state', [SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT])
def test_finished_session_can_choose_next_goal_without_extra_reset_button(cockpit, state):
    _, panel, _ = cockpit
    install_map(panel)
    panel.session.world = SimWorld(panel.session.scenario, panel.session.cfg)
    panel.session.state = state
    panel._sync_fsd_controls()
    assert panel.plan_action.isEnabled()
    panel.plan_action.click()
    assert panel.session.state == SessionState.EDITING
    if panel.slot_picker.active_real_map() is not None:
        assert panel._commit_goal_pose(Pose(.45, 0, 0))
    else:
        assert not panel._auto_map_attempted


def test_missing_stationary_state_shows_session_rejection_instead_of_resetting(cockpit):
    _, panel, _ = cockpit
    install_map(panel)
    panel.session.state = SessionState.STOPPED
    panel._sync_fsd_controls()
    panel.plan_action.click()
    assert panel.session.state == SessionState.STOPPED
    assert 'đứng yên hợp lệ' in panel.fsd_status.text()


def test_finished_session_cannot_reset_during_mapping(cockpit):
    _, panel, _ = cockpit
    install_map(panel)
    panel.session.state = SessionState.COMPLETED
    panel._sync_fsd_controls()
    panel.slot_picker._map_future = Future()
    panel.plan_action.click()
    assert panel.session.state == SessionState.COMPLETED


def test_overlapping_draft_labels_are_separated_and_config_reaches_live_view(cockpit):
    _, panel, _ = cockpit
    install_map(panel)
    start, target = panel.start_item, panel.goal_item
    assert start.pose() == target.pose()
    assert start._label.pos().y() > start.half
    assert target._label.pos().y() < -target.half
    assert not panel.fsd.drive_bar.bridge.snapshot().can_plan
    cfg = replace(panel.session.cfg, width=.22, wheelbase=.24)
    panel.session.cfg = cfg
    panel.receive_scan(None, fresh=False)
    assert panel.live_scan.wheelbase == .24
    assert panel.live_scan.body.y_max - panel.live_scan.body.y_min == pytest.approx(.22)


def test_framing_keeps_metric_geometry_and_all_measured_obstacles(cockpit):
    _, panel, _ = cockpit
    obstacles = [Obstacle('ban_do_wall', 1., .5, .2, .7, 0, kind='box'),
                 Obstacle('ban_do_unknown', 1.5, .5, .8, 1., 0, kind='unknown')]
    install_map(panel, obstacles)
    assert panel.session.scenario.bounds == Bounds(-2, -2, 2, 2)
    assert panel.session.scenario.obstacles == obstacles
    assert panel.view.map_rect.contains(panel._map_layer.paths['box'].boundingRect())
    for car in (panel.start_item, panel.goal_item):
        assert panel.view.map_rect.contains(car.sceneBoundingRect())
    transform = panel.view.transform()
    assert abs(transform.m11()) == pytest.approx(abs(transform.m22()))
