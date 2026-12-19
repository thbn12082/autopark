"""Shared FSD target editing, using only local Qt events and synthetic C1 input."""
import math
import os
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsItem

from autopark.application.session import SessionState
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, ParkingGoal, ParkingMode, ParkingSlot, Pose, Scenario
from autopark.planning.slot_finder import PERPENDICULAR, SlotCandidate
from autopark.planning.trajectory import build_trajectory
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.fsd_drive import to_vehicle_frame
from autopark.ui import remote_sensor_view
from autopark.ui.slot_picker import scene_signature


@pytest.fixture
def observer(monkeypatch):
    with offline_observer(monkeypatch) as pair:
        yield pair


@contextmanager
def offline_observer(monkeypatch):
    """Cho phép đóng hẳn cửa sổ rồi mở phiên khác trong cùng một phép thử."""
    app = QApplication.instance() or QApplication([])
    # No places/GL worker and no remote link may be opened by these tests.
    monkeypatch.setattr(remote_sensor_view, "Fsd3DPanel",
                        lambda **kw: Fsd3DPanel(library=([], []), use_gl=False, **kw))
    monkeypatch.setattr(remote_sensor_view.RemoteSensorLink, "start",
                        Mock(side_effect=AssertionError("Offline test must not connect")))
    window = remote_sensor_view.RemoteSensorWindow("", camera_count=4, auto_connect=False, clock=lambda: 100.)
    for timer in (window.timer, window.fsd_2d._timer, window.fsd_beta._timer,
                  window.fsd_beta.drive_bar.timer):
        timer.stop()
    try:
        yield app, window
    finally:
        window.fsd_2d.session.state = SessionState.EDITING
        window.fsd_2d.slot_picker._map_future = None
        window.close()
        # Hủy widget ngay trên luồng Qt trước khi tạo luồng dựng bản đồ khác.
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def install_map(observer):
    app, observer_window = observer
    window = observer_window.fsd_2d
    scenario = Scenario("Offline C1 fixture", Bounds(-2, -2, 2, 2), Pose(-.4, -.3, .6),
                        ParkingGoal(Pose(.5, .25, -.2)))
    real = SimpleNamespace(warnings=(), bounds=scenario.bounds, sources=("offline-fixture",))
    assert window.use_real_lidar_map(real, scenario)
    window.slot_picker.real_map = real, window.session.scenario
    window._refresh_all()
    observer_window.fsd_beta.drive_bar.refresh(force=True)
    window._refresh_status()
    return window, observer_window.fsd_beta.drive_bar, observer_window.fsd_beta.schematic


def pose_tuple(pose):
    return pose.x, pose.y, pose.yaw


def assert_shared_target(window, bar, canvas):
    goal, start = window.session.scenario.goal.pose, window.session.scenario.start
    x, y = to_vehicle_frame([(goal.x, goal.y)], pose_tuple(start))[0]
    assert canvas.plan_overlay.goal == pytest.approx((x, y, goal.yaw - start.yaw))
    assert pose_tuple(window.goal_item.pose()) == pytest.approx(pose_tuple(goal))
    assert bar.bridge.window.session is window.session
    assert bar.bridge.snapshot().goal_source == "manual"


def test_no_map_has_no_target_and_draft_is_not_permission_to_plan(observer, monkeypatch):
    _, parent = observer
    window = parent.fsd_2d
    assert not window.goal_item.isVisible()
    assert not window.goal_item._editable
    assert not window._place_goal(QPointF(.6, .3))
    window, bar, canvas = install_map(observer)
    assert window.goal_item.isVisible() and window.goal_item._editable
    assert window.goal_item._rotation_handle.isVisible()
    assert canvas.plan_overlay.draft_goal is not None
    assert canvas.plan_overlay.goal is None
    assert pose_tuple(window.goal_item.pose()) == pytest.approx(pose_tuple(window.session.scenario.goal.pose))
    assert not bar.bridge.snapshot().can_plan
    assert not bar.btn_plan.isEnabled() and not window.primary_action.isEnabled()
    planning = Mock(side_effect=AssertionError("A displayed draft must not plan"))
    monkeypatch.setattr(window.session, "plan_sync", planning)
    assert window.plan(sync=True) is None
    assert window.goal_item.begin_gesture()
    window.goal_item.finish_gesture()  # Clicking without moving does not accept the draft.
    assert not bar.bridge.snapshot().can_plan
    planning.assert_not_called()


def test_2d_commit_clears_slot_and_trajectory_and_refreshes_3d(observer):
    window, bar, canvas = install_map(observer)
    candidate = SlotCandidate(PERPENDICULAR, ParkingSlot(.6, .4, 0, .7, .5),
                              (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN), .2, 0, False)
    window.slot_picker.show([candidate], scene_signature(window.session))
    assert window.slot_picker.pick(0)
    sc, cfg = window.session.scenario, window.session.cfg
    window.session.trajectory = build_trajectory([(sc.start, 1, 0), (sc.goal.pose, 1, 0)],
                                                sc.goal.pose, cfg, .1, .05)
    window.session.state = SessionState.READY
    window._refresh_all()
    window.goal_item.setPos(.8, .5)
    assert window.session.state == SessionState.EDITING
    assert window.session.trajectory is None
    assert window.slot_picker.chosen is None and window.slot_picker.mode_index == 0
    assert all(not item.chosen for item in window.slot_picker.items)
    assert not canvas.plan_overlay.path
    assert_shared_target(window, bar, canvas)


def test_3d_commit_updates_2d_and_reference_car_cannot_move(observer):
    window, bar, canvas = install_map(observer)
    original_start = window.session.scenario.start
    canvas.on_goal_selected(.7, -.15, .3)
    assert_shared_target(window, bar, canvas)
    assert not window.start_item._editable
    assert not window.start_item.flags() & QGraphicsItem.GraphicsItemFlag.ItemIsMovable
    assert not window.start_item._rotation_handle.isVisible()
    window.start_item.setPos(.9, .8)
    window.start_item.setRotation(60)
    window._on_start_editor_changed(Pose(.9, .8, 1.))
    assert window.session.scenario.start == original_start
    assert pose_tuple(window.start_item.pose()) == pytest.approx(pose_tuple(original_start))


def test_mouse_drag_and_rotation_commit_only_on_release(observer):
    app, parent = observer
    window, bar, canvas = install_map(observer)
    parent.tabs.setCurrentWidget(window)
    parent.resize(1400, 900)
    parent.show()
    app.processEvents()
    target, viewport = window.goal_item, window.view.viewport()
    original = window.session.scenario.goal.pose
    begin = window.view.mapFromScene(target.scenePos())
    end = begin + QPoint(36, -24)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=begin)
    QTest.mouseMove(viewport, end)
    assert target.gesture is not None
    assert target.pose() != original
    assert window.session.scenario.goal.pose == original
    assert not bar.bridge.snapshot().can_plan
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    assert_shared_target(window, bar, canvas)
    original = window.session.scenario.goal.pose
    handle_pos = target._rotation_handle.scenePos()
    delta = handle_pos - target.scenePos()
    angle = .7
    rotated = QPointF(math.cos(angle)*delta.x() - math.sin(angle)*delta.y(),
                      math.sin(angle)*delta.x() + math.cos(angle)*delta.y())
    begin = window.view.mapFromScene(handle_pos)
    end = window.view.mapFromScene(target.scenePos() + rotated)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=begin)
    QTest.mouseMove(viewport, end)
    assert window.session.scenario.goal.pose == original
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    assert abs(window.session.scenario.goal.pose.yaw - original.yaw) > .4
    assert_shared_target(window, bar, canvas)


@pytest.mark.parametrize("state", [SessionState.PLANNING, SessionState.PREPARING_PREVIEW,
                                  SessionState.PREVIEW, SessionState.RUNNING, SessionState.STOPPING,
                                  SessionState.MANUAL, SessionState.COMPLETED])
def test_fresh_session_gate_rejects_stale_2d_gesture(observer, state):
    window, bar, _ = install_map(observer)
    target = window.goal_item
    original = window.session.scenario.goal.pose
    assert target.begin_gesture()
    target.setPos(.9, .6)
    window.session.state = state  # Change state before widgets have refreshed.
    target.finish_gesture()
    assert window.session.scenario.goal.pose == original
    assert not window._place_goal(QPointF(.8, .5))
    window._refresh_goal_target()
    assert not target._editable and not target._rotation_handle.isVisible()
    assert pose_tuple(target.pose()) == pytest.approx(pose_tuple(original))
    assert not bar.bridge.snapshot().can_edit


@pytest.mark.parametrize("change", ["map", "scenario", "config", "busy", "goal", "frame", "zoom", "pan"])
def test_context_changes_cancel_unfinished_target_edits(observer, change):
    window, bar, canvas = install_map(observer)
    target = window.goal_item
    assert target.begin_gesture()
    target.setPos(.9, .6)
    if change == "map":
        window.slot_picker.real_map = object(), window.session.scenario
    elif change == "scenario":
        old = window.session.scenario
        window.session.replace_scenario(replace(old, goal=ParkingGoal(old.start)), window.session.cfg)
        window.slot_picker.real_map = object(), window.session.scenario
    elif change == "config":
        window.session.cfg = replace(window.session.cfg, width=.2)
    elif change == "busy":
        window.slot_picker._map_future = Future()
    elif change == "goal":
        canvas.on_goal_selected(.4, .2, .1)
    elif change == "zoom":
        window.view.scale(1.2, 1.2)
    elif change == "pan":
        window.view.translate(.1, -.1)
    else:
        window.session.scenario.start = Pose(-.5, -.4, .8)
    expected = window.session.scenario.goal.pose
    window._refresh_goal_target()
    target.finish_gesture()
    assert target.gesture is None
    assert window.session.scenario.goal.pose == expected
    assert pose_tuple(target.pose()) == pytest.approx(pose_tuple(expected))
    if change in ("map", "scenario"):
        assert not bar.bridge.snapshot().can_plan


def test_live_draft_is_separate_and_never_commits_without_input(observer):
    from tests.test_c1_case_catalog import install_scene
    panel, real, scene = install_scene(observer)
    assert panel.goal_item.pose().distance_to(scene.start) > .30
    assert scene.goal.pose == scene.start
    assert not panel.plan_action.isEnabled()
    canvas = panel.fsd.schematic
    assert canvas.plan_overlay.draft_goal == pytest.approx((.50, 0., 0.))
    assert canvas.plan_overlay.goal is None


def test_switching_tabs_cancels_unfinished_2d_target_gesture(observer):
    app, parent = observer
    window, bar, _ = install_map(observer)
    parent.tabs.setCurrentWidget(window)
    parent.show()
    app.processEvents()
    target = window.goal_item
    original = window.session.scenario.goal.pose
    assert target.begin_gesture()
    target.setPos(.9, .6)
    parent.tabs.setCurrentWidget(parent.fsd_beta)
    app.processEvents()
    assert target.gesture is None
    target.finish_gesture()
    assert window.session.scenario.goal.pose == original
    assert not bar.bridge.snapshot().can_plan


@pytest.mark.parametrize("change", ["steady", "source", "epoch", "disconnect", "expired", "frame"])
@pytest.mark.parametrize("dimension", ["2d", "3d"])
def test_source_discontinuity_cancels_gesture_but_same_source_ticks_do_not(observer, change, dimension):
    from tests.test_fsd_goal_drag import screen, press, move, release
    app, parent = observer
    window, bar, canvas = install_map(observer)
    fsd = parent.fsd_beta
    live = LidarScan(SourceStamp("pi_lidar", 100., frame_id="lidar"), (0.,), (.8,))
    fsd.submit(live, (0., 0., 0.), 1, received_at=100.)
    window.receive_scan(live, fresh=True)
    assert bar.bridge.set_goal(.3, .15, 0.)
    parent.tabs.setCurrentWidget(fsd if dimension == "3d" else window)
    parent.resize(1400, 900); parent.show(); app.processEvents()
    bar.refresh(force=True); canvas.use_preset("tren")
    original = window.session.scenario.goal.pose
    if dimension == "3d":
        begin, end = screen(canvas, (.3, .15)), screen(canvas, (.34, .11))
        press(canvas, begin); move(canvas, end)
        assert canvas._target_drag is not None
    else:
        assert window.goal_item.begin_gesture()
        window.goal_item.setPos(original.x+.04, original.y-.04)
    if change == "disconnect":
        fsd.clear_scan("Offline test disconnect")
        window.receive_scan(None, fresh=False)
    elif change == "expired":
        fsd._scan_at = 98.  # Beyond the freshness limit; do not wait for a UI tick.
    else:
        changed = LidarScan(SourceStamp("replay" if change == "source" else "pi_lidar", 100.,
                                        frame_id="other" if change == "frame" else "lidar"), (0.,), (.9,))
        fsd.submit(changed, (0., 0., 0.), 2 if change == "epoch" else 1, received_at=100.)
        window.receive_scan(changed, fresh=True)
    # No bar refresh: the release callback must check current source context itself.
    if dimension == "3d":
        release(canvas, end)
    else:
        window.goal_item.finish_gesture()
    assert (window.session.scenario.goal.pose != original) == (change == "steady")


def test_picker_busy_blocks_direct_2d_edits_even_before_refresh(observer):
    window, _, _ = install_map(observer)
    original = window.session.scenario.goal.pose
    window.slot_picker._map_future = Future()
    window.goal_item.setPos(.9, .7)
    assert not window._place_goal(QPointF(.6, .4))
    assert window.session.scenario.goal.pose == original
    assert pose_tuple(window.goal_item.pose()) == pytest.approx(pose_tuple(original))


def test_disabling_edit_cancels_the_drag_without_accepting_draft(observer):
    window, bar, _ = install_map(observer)
    target = window.goal_item
    original = window.session.scenario.goal.pose
    assert target.begin_gesture()
    target.setPos(.9, .6)
    target.set_editable(False)
    target.finish_gesture()
    assert target.gesture is None
    assert window.session.scenario.goal.pose == original
    assert pose_tuple(target.pose()) == pytest.approx(pose_tuple(original))
    assert not bar.bridge.snapshot().can_plan


@pytest.mark.parametrize("selected", ["fsd_2d", "fsd_beta"])
def test_auto_map_in_either_fsd_tab_obeys_min_scans_and_stillness(observer, monkeypatch, selected):
    _, parent = observer
    parent.tabs.setCurrentWidget(getattr(parent, selected))
    find = Mock(return_value=True)
    monkeypatch.setattr(parent.fsd_beta.drive_bar, "find_live", find)

    def feed(sequence, source="pi_lidar", pose=(0, 0, 0)):
        scan = LidarScan(SourceStamp(source, sequence*.1, frame_id="lidar"), (0.,), (.8,))
        view = SimpleNamespace(scan=scan, scan_seq=sequence, scan_at=100., lidar_pose=pose, lidar_pose_epoch=1)
        parent._refresh_fsd(view, [False]*4, True)

    feed(0, source="replay")
    assert parent.fsd_2d.live_scan.scan is None
    find.assert_not_called()
    for index in range(1, 30):
        feed(index)
    find.assert_not_called()
    feed(30, pose=(.1, 0, 0))
    find.assert_not_called()
    # Clearing the old capture discards moving history; fresh still scans can qualify.
    parent.fsd_beta.clear_scan("New offline stationary capture")
    for index in range(31, 61):
        feed(index)
    assert find.call_count == 1
    feed(61)
    assert find.call_count == 1
    assert parent.fsd_2d.session.state == SessionState.EDITING
    assert parent.fsd_2d.session.trajectory is None


def test_3d_auto_builds_first_real_map_without_selecting_goal_or_starting(observer, tmp_path):
    from tests.test_fsd_drive import live_scans
    _, parent = observer
    window, bar = parent.fsd_2d, parent.fsd_beta.drive_bar
    parent.tabs.setCurrentWidget(parent.fsd_beta)
    bar.record_root = tmp_path
    for index, scan in enumerate(live_scans()):
        view = SimpleNamespace(scan=scan, scan_seq=index, scan_at=100., lidar_pose=None, lidar_pose_epoch=None)
        parent._refresh_fsd(view, [False]*4, True)
    assert window.slot_picker.wait(30)
    window._refresh_status()
    bar.refresh(force=True)
    assert window.slot_picker.active_real_map() is not None
    assert window.goal_item.isVisible() and window.goal_item._editable
    assert window.session.state == SessionState.EDITING and window.session.trajectory is None
    assert bar.bridge.snapshot().goal is None and not bar.bridge.snapshot().can_plan
    assert not window.primary_action.isEnabled()


@pytest.mark.parametrize("dimension", ["2d","3d"])
@pytest.mark.parametrize("change", ["goal","same_goal_new_path","map"])
def test_click_cannot_start_route_replaced_since_display(observer, monkeypatch, dimension, change):
    window, bar, canvas = install_map(observer)
    session=window.session
    assert bar.bridge.set_goal(.45,0.,0.)
    assert session.plan_sync().ok
    window._sync_fsd_controls()
    bar.refresh(force=True)
    assert window.follow_action.isEnabled() and bar.btn_run.isEnabled()
    ran=[]
    monkeypatch.setattr(bar.bridge,"run",lambda:ran.append(True))
    if change=="map":
        real,scene=window.slot_picker.real_map
        window.slot_picker.real_map=SimpleNamespace(warnings=(),bounds=real.bounds,sources=("new",)),scene
    else:
        if change=="goal":
            step=Pose(*session.scenario.start.to_world(-.47,0.),session.scenario.start.yaw)
            session.set_goal_pose(step)
        assert session.plan_sync().ok
    # Cố ý không làm tươi hình trước khi bấm. Không được chạy đường
    # đang chờ vẽ, kể cả khi hai lần lập đường dùng cùng tọa độ.
    (window.follow_action if dimension=="2d" else bar.btn_run).click()
    assert not ran
