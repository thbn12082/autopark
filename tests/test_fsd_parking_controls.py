"""FSD controls share a local Session; no scans, devices, workers, or hardware START calls."""
from dataclasses import replace
from concurrent.futures import Future
import math
import os
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from autopark.application.session import Session, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.domain.types import Bounds, ParkingGoal, ParkingMode, ParkingSlot, Pose, Scenario
from autopark.planning.slot_finder import PARALLEL, PERPENDICULAR, SlotCandidate
from autopark.ui.fsd_drive import FsdDriveBar, ParkingBridge
from autopark.ui.lidar_schematic import LidarSchematicCanvas
from autopark.ui.main_window import MainWindow
from autopark.ui.slot_picker import scene_signature


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def controls(qapp, cfg):
    start = Pose(1.0, 1.0, math.pi / 2)
    scenario = Scenario("FSD controls", Bounds(-2, -2, 6, 6), start, ParkingGoal(start))
    window = MainWindow(Session(scenario, cfg))
    window._timer.stop()
    picker = window.slot_picker
    picker.real_map = (object(), scenario)  # Only the real-map identity contract is needed for controls.
    picker.show([
        SlotCandidate(PERPENDICULAR, ParkingSlot(1, 2, math.pi / 2, .7, .5),
                      (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN), .2, 0, False),
        SlotCandidate(PARALLEL, ParkingSlot(2, 2, 0, .8, .4), (ParkingMode.PARALLEL,), 0, .2, False),
    ], scene_signature(window.session))
    canvas = LidarSchematicCanvas()
    bar = FsdDriveBar(canvas, lambda: window)
    bar.timer.stop()
    bar.refresh(force=True)
    yield window, canvas, bar
    # State changes in these tests never start a run or worker.
    window.session.state = SessionState.EDITING
    bar.shutdown()
    bar.close()
    canvas.close()
    window.close()


def test_explicit_selectors_scene_and_parking_tab_share_selection(controls):
    window, canvas, bar = controls
    picker = window.slot_picker
    assert bar.combo_slot.count() == 3
    assert not bar.combo_mode.isEnabled()
    assert not bar.btn_plan.isEnabled()

    bar.combo_slot.setCurrentIndex(bar.combo_slot.findData(0))
    assert picker.chosen == 0
    assert bar.combo_mode.currentData() == "reverse_in"
    assert [bar.combo_mode.itemData(i) for i in range(bar.combo_mode.count())] == ["reverse_in", "head_in"]
    bar.combo_mode.setCurrentIndex(bar.combo_mode.findData("head_in"))
    assert picker.mode_index == 1
    assert window.session.scenario.goal.pose == picker.candidates[0].goal_pose(window.session.cfg, ParkingMode.HEAD_IN)
    canvas.on_slot_clicked(0)
    assert picker.mode_index == 1  # Re-selecting an explicit choice must not cycle it.
    assert picker.pick(0)         # Parking tab retains its legacy cycle action.
    bar.refresh()
    assert bar.combo_mode.currentData() == "reverse_in"

    canvas.on_slot_clicked(1)
    assert bar.combo_slot.currentData() == picker.chosen == 1
    assert bar.combo_mode.count() == 1
    assert bar.combo_mode.currentData() == "parallel"
    previous = window.session.scenario.goal.pose
    assert not bar.bridge.pick(1, ParkingMode.HEAD_IN)
    assert window.session.scenario.goal.pose == previous


def test_manual_goal_is_transformed_marked_and_can_plan_without_slots(controls, monkeypatch):
    window, canvas, bar = controls
    window.slot_picker.drop()
    bar.refresh()
    assert not bar.btn_plan.isEnabled()
    bar.btn_goal.click()
    assert canvas.goal_mode
    canvas.on_goal_selected(.4, -.2, -.3)
    goal = window.session.scenario.goal.pose
    assert np.allclose((goal.x, goal.y, goal.yaw), (1.2, 1.4, math.pi / 2 - .3))
    snap = bar.bridge.snapshot()
    assert snap.chosen is None and snap.goal_source == "manual" and snap.can_plan
    assert np.allclose(canvas.plan_overlay.goal, (.4, -.2, -.3))
    assert not bar.btn_goal.isChecked() and not canvas.goal_mode
    assert bar.combo_slot.currentText() == "Đích gần"
    assert ParkingBridge(window).snapshot().goal_source == "manual"
    calls = []
    monkeypatch.setattr(window, "plan", lambda: calls.append("plan"))
    bar.btn_plan.click()
    assert calls == ["plan"]


def test_goal_edits_in_parking_tab_replace_slot_and_refresh_fsd(controls):
    window, canvas, bar = controls
    canvas.on_slot_clicked(0)
    new_goal = Pose(1.3, 1.5, .25)
    window._edit(lambda: window.session.set_goal_pose(new_goal))
    bar.refresh()
    snap = bar.bridge.snapshot()
    assert snap.goal_source == "manual" and snap.chosen is None and snap.can_plan
    assert bar.combo_slot.currentData() is None
    assert bar.combo_mode.count() == 0
    assert np.allclose(canvas.plan_overlay.goal, (.5, -.3, .25 - math.pi / 2))
    canvas.on_slot_clicked(0)
    assert bar.bridge.snapshot().goal_source == "slot"


def test_new_map_does_not_inherit_manual_goal_permission(controls):
    window, _, bar = controls
    assert bar.bridge.set_goal(.3, 0, 0)
    old = window.session.scenario
    new = replace(old, goal=ParkingGoal(old.start))
    window.session.replace_scenario(new, window.session.cfg)
    window.slot_picker.drop()
    window.slot_picker.real_map = (object(), new)
    snap = bar.bridge.snapshot()
    assert snap.goal_source is None and snap.goal is None and not snap.can_plan


def test_rejected_mode_and_placeholder_restore_shared_choice(controls, monkeypatch):
    window, _, bar = controls
    assert window.slot_picker.pick(0)
    bar.refresh()
    previous = window.session.scenario.goal.pose
    monkeypatch.setattr(window.slot_picker, "pick", lambda *args: False)
    bar.combo_mode.setCurrentIndex(bar.combo_mode.findData("head_in"))
    assert bar.combo_mode.currentData() == "reverse_in"
    assert window.session.scenario.goal.pose == previous
    bar.combo_slot.setCurrentIndex(0)
    assert bar.combo_slot.currentData() == 0


@pytest.mark.parametrize("state", [SessionState.PLANNING, SessionState.PREPARING_PREVIEW,
                                  SessionState.PREVIEW, SessionState.RUNNING, SessionState.STOPPING,
                                  SessionState.MANUAL])
def test_active_states_gate_commands_even_if_widgets_are_stale(controls, monkeypatch, state):
    window, canvas, bar = controls
    bridge = bar.bridge
    assert window.slot_picker.pick(0)
    bar.refresh()
    bar.btn_goal.click()
    window.session.state = state
    calls = []
    for name in ("plan", "preview", "run", "load_lidar_recordings", "_return_to_editing"):
        monkeypatch.setattr(window, name, lambda *args, name=name: calls.append(name))
    monkeypatch.setattr(window, "prepare_real_parking", lambda: calls.append("prepare"), raising=False)
    assert not bridge.pick(1, "parallel")
    assert not bridge.set_goal(.3, 0, 0)
    assert not bridge.load_recordings(["never-open.npz"])
    bridge.plan()
    bridge.preview()
    bridge.run()
    bridge.prepare_real_parking()
    assert not calls
    bar.refresh()
    assert not canvas.goal_mode
    assert not any(button.isEnabled() for button in (
        bar.btn_find, bar.btn_map, bar.btn_plan, bar.btn_preview, bar.btn_run, bar.btn_goal,
        bar.btn_prepare, bar.combo_slot, bar.combo_mode))
    assert bar.btn_stop.isEnabled()
    monkeypatch.setattr(window, "stop", lambda: calls.append("stop"))
    bridge.stop()
    assert calls == ["stop"]


def test_map_worker_gates_edits_preview_start_and_recording(controls, monkeypatch):
    window, _, bar = controls
    window.session.state = SessionState.READY
    window.slot_picker._map_future = Future()
    calls = []
    for name in ("plan", "preview", "run", "load_lidar_recordings"):
        monkeypatch.setattr(window, name, lambda *args, name=name: calls.append(name))
    monkeypatch.setattr("autopark.ui.fsd_drive.save_live_recording", lambda *args: calls.append("save"))
    assert not bar.bridge.find_slots([object()])
    assert not bar.bridge.load_recordings(["never-open.npz"])
    assert not bar.bridge.pick(0, "reverse_in")
    assert not bar.bridge.set_goal(.3, 0, 0)
    bar.bridge.plan()
    bar.bridge.preview()
    bar.bridge.run()
    assert not calls
    bar.refresh()
    assert not bar.btn_run.isEnabled() and not bar.btn_preview.isEnabled()


def test_preview_and_start_delegate_without_claiming_hardware_readiness(controls, monkeypatch):
    window, _, bar = controls
    # READY giả không có hình đường phải khóa START. Chỉ kiểm chuyển
    # lệnh sau khi đã hiển thị quỹ đạo của đúng phiên.
    window.session.state = SessionState.READY
    bar.refresh(force=True)
    assert not bar.btn_run.isEnabled()
    window.session.state = SessionState.EDITING
    assert bar.bridge.set_goal(.45,0.,0.)
    assert window.session.plan_sync().ok
    calls = []
    monkeypatch.setattr(window, "preview", lambda: calls.append("preview"))
    monkeypatch.setattr(window, "run", lambda: calls.append("run"))
    monkeypatch.setattr(window, "prepare_real_parking", lambda: calls.append("prepare"), raising=False)
    bar.refresh()
    bar.btn_preview.click()
    bar.btn_run.click()
    bar.btn_prepare.click()
    assert calls == ["preview", "run", "prepare"]
    assert bar.btn_run.text() == "Chạy xe ảo"
    assert "START" in bar.drive_note.text()
    # A fake drive-mode label is sufficient: no VehicleIO or readiness probe may be created here.
    monkeypatch.setattr(Session, "drive_mode", property(lambda self: DriveMode.VEHICLE_IO))
    bar.refresh()
    assert bar.btn_run.text() == "Yêu cầu START"
    window.slot_picker.real_map = None
    bar.refresh()
    assert not bar.bridge.set_goal(.3, 0, 0)
    bar.bridge.preview()
    bar.bridge.run()
    bar.bridge.prepare_real_parking()
    assert calls == ["preview", "run", "prepare"]
    assert not bar.btn_preview.isEnabled() and not bar.btn_goal.isEnabled()


@pytest.mark.parametrize("goal", [(math.nan, 0, 0), (0, math.inf, 0), (0, 0, math.nan), (100, 100, 0)])
def test_invalid_goal_coordinates_do_not_change_session(controls, goal):
    window, _, bar = controls
    previous = window.session.scenario.goal.pose
    assert not bar.bridge.set_goal(*goal)
    assert window.session.scenario.goal.pose == previous
    assert not bar.bridge.snapshot().can_plan


def test_refresh_reuses_geometry_and_propagates_vehicle_config(controls, monkeypatch):
    window, canvas, bar = controls
    points = [SimpleNamespace(pose=Pose(1, 1 + i * .01, 0), direction=1) for i in range(20)]
    window.session.trajectory = SimpleNamespace(points=points, segments=[(0, 19)], length=.19, n_cusps=0, valid=True)
    window.session.state = SessionState.READY
    before = bar.bridge.snapshot()
    overlay = bar.bridge.overlay(before)

    def unexpected(*args, **kwargs):
        raise AssertionError("Repeated GUI ticks must reuse geometry; no validity scans")

    monkeypatch.setattr(ParkingSlot, "corners", unexpected)
    monkeypatch.setattr(window.session, "goal_check", unexpected)
    for _ in range(3):
        snap = bar.bridge.snapshot()
        assert snap.slots is before.slots and snap.path is before.path
        assert snap.key() == before.key()
        assert bar.bridge.overlay(snap) is overlay
    cfg = replace(window.session.cfg, width=.2)
    window.session.cfg = cfg
    bar.refresh()
    assert canvas.body.y_max - canvas.body.y_min == pytest.approx(cfg.width)
