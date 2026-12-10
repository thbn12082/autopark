"""FSD 3D reflow, shared controls and truthful source/range presentation."""
import math
import os
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from autopark.application.session import Session, SessionState
from autopark.application.sensor_monitor import Reading
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, ParkingGoal, ParkingMode, ParkingSlot, Pose, Scenario
from autopark.perception.tof_overlay import build_tof_overlay
from autopark.planning.slot_finder import SlotCandidate, PERPENDICULAR
from autopark.ui.fsd_beta_panel import Fsd3DPanel, FsdBetaPanel
from autopark.ui.main_window import MainWindow
from autopark.ui.slot_picker import scene_signature


@pytest.fixture
def cockpit(cfg):
    app = QApplication.instance() or QApplication([])
    sc = Scenario("FSD 3D layout", Bounds(-2, -2, 3, 3), Pose(0, 0, 0), ParkingGoal(Pose(.3, 0, 0)))
    window = MainWindow(Session(sc, cfg)); window._timer.stop()
    picker = window.slot_picker
    picker.real_map = (object(), sc)
    picker.show([SlotCandidate(PERPENDICULAR, ParkingSlot(.7, .8, math.pi/2, .5, .3),
                              (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN), .1, 0., False)],
                scene_signature(window.session))
    now = [10.]
    panel = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    panel._timer.stop(); panel.drive_bar.timer.stop()
    panel.set_parking_provider(lambda: window)
    panel.resize(1280, 820); panel.show(); app.processEvents()
    yield app, window, panel, now
    panel.shutdown(); panel.close(); window.close(); app.processEvents()


def test_reflow_preserves_selection_single_signal_and_stop_visibility(cockpit, monkeypatch):
    app, window, panel, _ = cockpit
    assert FsdBetaPanel is Fsd3DPanel
    assert panel.title.text() == "FSD 3D"
    bar = panel.drive_bar
    bar._slot_clicked(0)
    goal = window.session.scenario.goal.pose
    widgets = tuple(map(id, (bar.combo_slot, bar.combo_mode, bar.btn_run, bar.btn_stop)))
    for width in (1280, 900, 700, 500, 1280, 900):
        panel.resize(width, 820); app.processEvents()
        assert tuple(map(id, (bar.combo_slot, bar.combo_mode, bar.btn_run, bar.btn_stop))) == widgets
        assert window.slot_picker.chosen == 0 and window.session.scenario.goal.pose == goal
        stop = QRect(bar.btn_stop.mapTo(panel, QPoint()), bar.btn_stop.size())
        assert panel.rect().contains(stop) and bar.btn_stop.isVisible()
        assert bar.btn_stop.parentWidget() is panel.header
        assert panel.scene_frame.height() >= 280
        assert panel.width() == width
        assert bar.y() >= panel.scene_frame.y() + panel.scene_frame.height()
        assert bar.x() == panel.scene_frame.x() == panel.header.x()
        assert bar.width() == panel.scene_frame.width() == panel.header.width()
        assert bar.height() < 170
        assert panel.stage.getItemPosition(panel.stage.indexOf(panel.scene_frame)) == (1, 0, 1, 2)
        for widget in (bar.combo_slot, bar.combo_mode, bar.slot_label, bar.mode_label, bar.btn_goal):
            assert widget.isHidden() and not widget.isVisible()
        for button in (bar.btn_map, bar.btn_find, bar.btn_plan, bar.btn_preview, bar.btn_run):
            assert button.isVisible()
            assert button.fontMetrics().horizontalAdvance(button.text()) + 12 <= button.width()
            assert bar.rect().contains(QRect(button.mapTo(bar, QPoint()), button.size()))
        bar.scroll.verticalScrollBar().setValue(bar.scroll.verticalScrollBar().maximum())
        assert QRect(bar.btn_stop.mapTo(panel, QPoint()), bar.btn_stop.size()) == stop
    pick = Mock(wraps=window.slot_picker.pick)
    monkeypatch.setattr(window.slot_picker, "pick", pick)
    bar.combo_mode.setCurrentIndex(bar.combo_mode.findData("head_in")); app.processEvents()
    assert pick.call_count == 1 and window.slot_picker.mode_index == 1


def test_live_only_strip_hides_import_and_keeps_stop_without_provider(cockpit, monkeypatch):
    app, window, panel, _ = cockpit
    bar = panel.drive_bar
    monkeypatch.setattr(window, "live_only", True, raising=False)
    monkeypatch.setattr(window, "prepare_real_parking", Mock(), raising=False)
    for width in (1280, 500, 900):
        panel.resize(width, 820)
        for compact in (False, True):
            bar.set_compact(compact); bar.refresh(force=True); app.processEvents()
            assert bar.btn_map.isHidden()
            assert all(button.isVisible() for button in (bar.btn_find, bar.btn_plan, bar.btn_preview, bar.btn_run))
            assert bar.btn_goal.isHidden() and bar.combo_slot.isHidden() and bar.combo_mode.isHidden()
            assert bar.btn_prepare.isVisible()
            assert bar.btn_prepare.fontMetrics().horizontalAdvance(bar.btn_prepare.text()) + 12 <= bar.btn_prepare.width()
    panel.set_parking_provider(lambda: None); app.processEvents()
    assert not bar.isVisible()
    assert bar.btn_stop.isVisible() and not bar.btn_stop.isEnabled()
    assert panel.rect().contains(QRect(bar.btn_stop.mapTo(panel, QPoint()), bar.btn_stop.size()))
    assert panel.scene_frame.width() == panel.header.width()


def test_draft_goal_is_display_only_and_commits_once(cockpit, monkeypatch):
    _, window, panel, _ = cockpit
    bar, canvas = panel.drive_bar, panel.schematic
    snap = bar.bridge.snapshot()
    assert snap.goal is None and snap.goal_source is None and not snap.can_plan
    assert canvas.plan_overlay.goal is None
    assert np.allclose(canvas.plan_overlay.draft_goal, (.3, 0., 0.))
    assert canvas.plan_overlay.goal_context is not None
    assert not canvas.goal_mode and not bar.btn_plan.isEnabled()
    enabled = Mock(wraps=canvas.set_goal_editable)
    monkeypatch.setattr(canvas, "set_goal_editable", enabled)
    bar.refresh(force=True)
    enabled.assert_called_once_with(True)
    commit = Mock(wraps=bar.bridge.set_goal)
    monkeypatch.setattr(bar.bridge, "set_goal", commit)
    # Giao dịch mới mang đúng token của cảnh đang hiển thị; vẫn chỉ ghi đích một lần.
    expected = bar.bridge.service.edit_token()
    canvas.on_goal_selected(.6, .2, .4)
    commit.assert_called_once_with(.6, .2, .4, expected=expected)
    assert window.session.scenario.goal.pose == Pose(.6, .2, .4)
    assert bar.bridge.snapshot().can_plan and bar.btn_plan.isEnabled()
    assert canvas.plan_overlay.draft_goal is None
    assert np.allclose(canvas.plan_overlay.goal, (.6, .2, .4))
    assert not canvas.goal_mode


def test_overlay_frame_and_context_changes_do_not_select_new_map(cockpit):
    _, window, panel, _ = cockpit
    bar, canvas = panel.drive_bar, panel.schematic
    previous_context = canvas.plan_overlay.goal_context
    scenario = replace(window.session.scenario, start=Pose(1, 1, math.pi / 2),
                       goal=ParkingGoal(Pose(1.2, 1.4, math.pi / 2 - .3)))
    window.session.replace_scenario(scenario, window.session.cfg)
    window.slot_picker.drop()
    window.slot_picker.real_map = (object(), scenario)
    bar.refresh()
    assert canvas.plan_overlay.goal_context != previous_context
    assert np.allclose(canvas.plan_overlay.draft_goal, (.4, -.2, -.3))
    assert canvas.plan_overlay.goal is None and not bar.bridge.snapshot().can_plan
    assert bar.bridge.overlay() is canvas.plan_overlay
    previous_context = canvas.plan_overlay.goal_context
    window.session.cfg = replace(window.session.cfg, width=.18)
    bar.refresh()
    assert canvas.plan_overlay.goal_context != previous_context
    window.slot_picker.real_map = None
    bar.refresh()
    assert canvas.plan_overlay is None
    assert not bar.bridge.snapshot().can_edit and not bar.btn_plan.isEnabled()


@pytest.mark.parametrize("change", ["map", "config", "target", "busy", "running"])
def test_release_uses_fresh_context_and_edit_gates(cockpit, change):
    _, window, panel, _ = cockpit
    bar, canvas = panel.drive_bar, panel.schematic
    if change == "map":
        window.slot_picker.real_map = (object(), window.session.scenario)
    elif change == "config":
        window.session.cfg = replace(window.session.cfg, width=.18)
    elif change == "target":
        window._edit(lambda: window.session.set_goal_pose(Pose(.8, .1, .2)))
    elif change == "busy":
        from concurrent.futures import Future
        window.slot_picker._map_future = Future()
    else:
        window.session.state = SessionState.RUNNING
    expected = window.session.scenario.goal.pose
    canvas.on_goal_selected(.6, .2, .4)
    assert window.session.scenario.goal.pose == expected
    window.session.state = SessionState.EDITING
    window.slot_picker._map_future = None


def test_tiles_preserve_invalid_raw_unknown_health_and_expire(cockpit):
    _, _, panel, now = cockpit
    frame = build_tof_overlay((Reading(200, "mm", True, health=True),
                               Reading(240, "mm", True, health=None),
                               Reading(110, "mm", False, health=False),
                               Reading(1500, "mm", True, health=True)),
                              source="Kiểm thử UI", firmware="1.4", age_s=0.)
    panel.set_tof_overlay(frame)
    assert [tile.value.text() for tile in panel.tof_tiles] == ["200 mm", "240 mm", "Thô 110 mm", "Thô 1500 mm"]
    assert [tile.property("tone") for tile in panel.tof_tiles] == ["ok", "warn", "error", "warn"]
    assert "health" in panel.tof_tiles[1].state.text()
    assert "Kiểm thử UI" in panel.tof_caption.text()
    now[0] += .6; panel._tick()
    assert all(tile.value.text() == "—" for tile in panel.tof_tiles)
    assert all(tile.state.text() == "Hết hạn" for tile in panel.tof_tiles)
    assert not panel.schematic.tof_overlay.fresh

    invalid = build_tof_overlay((Reading(300, "mm", False, "Chưa ổn định"),), source="Kiểm thử UI")
    panel.set_tof_overlay(invalid)
    assert panel.tof_tiles[0].value.text() == "Thô 300 mm"
    assert "Ngoài vùng" not in panel.tof_tiles[0].state.text()


def test_header_distinguishes_live_replay_unknown_and_expired(cockpit):
    _, _, panel, now = cockpit
    for source, text in (("pi_lidar", "trực tiếp"), ("C1 phát lại", "phát lại"), ("unverified", "chưa xác minh")):
        scan = LidarScan(SourceStamp(source, now[0], frame_id="lidar"), (0.,), (.8,))
        panel.submit(scan, received_at=now[0])
        assert text in panel.source_badge.text()
    now[0] += 1.; panel._tick()
    assert "quá hạn" in panel.source_badge.text()
    assert panel.schematic.evidence is None
    panel.details_button.click()
    assert panel.details.isVisible() and "quá hạn" in panel.notice.text()
