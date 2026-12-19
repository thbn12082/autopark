"""Vòng đời C1 và phím đặt đích 50 cm, không mở USB/Wi-Fi."""

from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from autopark.application.fsd_live import FsdLive, ScanInbox
from autopark.application.session import SessionState
from autopark.application.vehicle_link import VehicleLinkError
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.rig.remote_view_link import RemoteSensorLink
from tests.test_fsd_goal_sync import observer, install_map
from tests.test_fsd_localization import setup_map, CFG
from tests.test_fsd_drive import wait_plan


def scan(t):
    return LidarScan(SourceStamp("pi_lidar", t, frame_id="lidar"), (0.0,), (1.0,))


def test_shortcut_only_plans_forward_along_vehicle_axis(observer):
    window, bar, _ = install_map(observer)
    assert not bar.bridge.snapshot().can_plan
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    app, parent = observer
    parent.tabs.setCurrentWidget(window)
    parent.show()
    parent.activateWindow()
    window.setFocus()
    app.processEvents()
    QTest.keyClick(window, Qt.Key.Key_F5, Qt.KeyboardModifier.ControlModifier)
    wait_plan(window, observer[0])
    session = window.session
    assert session.state == SessionState.READY and session.run_link is None
    assert session.trajectory.length == pytest.approx(0.50, abs=0.002)
    assert all(p.direction == 1 and abs(p.steer) < 1e-6 for p in session.trajectory.points)
    goal = session.scenario.goal.pose
    assert session.scenario.start.to_body(goal.x, goal.y) == pytest.approx((0.5, 0))
    assert bar.bridge.snapshot().goal == (goal.x, goal.y, goal.yaw)


def test_early_50cm_waits_for_same_stream_without_arming(observer):
    from concurrent.futures import Future
    window, bar, _ = install_map(observer)
    window.accept_pi_stream("test", (1, 0))
    window._c1_fresh = True
    window.slot_picker._map_future = Future()
    assert not window.plan_straight()
    assert window._queued_straight is not None and window.session.trajectory is None
    window.slot_picker._map_future = None
    window.receive_scan(scan(100.), fresh=True)
    wait_plan(window, observer[0])
    assert window.session.state == SessionState.READY and window.session.run_link is None
    assert window.session.trajectory.length == pytest.approx(.5, abs=.002)
    assert window._queued_straight is None


def test_early_50cm_is_cancelled_when_pi_changes(observer):
    window, bar, _ = install_map(observer)
    window.accept_pi_stream("test", (1, 0))
    window._c1_fresh = True
    assert window.reset_trial_map()
    assert not window.plan_straight(reverse=True)
    assert window._queued_straight is not None
    window.accept_pi_stream("test", (1, 1))
    assert window._queued_straight is None and window.session.trajectory is None


def test_direct_listener_ignores_ui_delays_and_drops_backlog():
    src = SimpleNamespace(closed=False, feed_kind="live", on_scan=Mock(), set_feed_kind=Mock(),
                          perf=lambda: 8.0, config=SimpleNamespace(max_pose_age_s=0.25))
    inbox = ScanInbox(src)
    inbox(scan(8.0), 950_000_000, 1_000_000_000)
    assert src.on_scan.call_args.kwargs["t_perf"] == pytest.approx(7.95)
    src.perf = lambda: 9.0
    inbox(scan(9.0), 1_050_000_000, 1_100_000_000)
    src.set_feed_kind.assert_called_once_with(None)
    assert src.on_scan.call_count == 1


def test_late_packet_keeps_map_but_invalidates_pose(setup_map):
    real, _ = setup_map
    from autopark.application.fsd_localization import build_fsd_source
    from autopark.lidar.pose_config import load_lidar_pose_config
    from autopark.lidar.pose_estimator import LATCHED
    src = build_fsd_source(real, CFG, load_lidar_pose_config(), mirror=False, threaded=False, perf=lambda: 9.)
    src.set_feed_kind("live")
    src.set_lidar_mirror(False)
    try:
        src.run_started()
        src.pump()
        ScanInbox(src)(scan(8.), 950_000_000, 1_000_000_000)
        assert src.latest() is None and not src.available and src.last_scan is None
        assert src.feed_kind == "live"
        src.pump()
        assert src.estimator.state == LATCHED and src.start_problems()[0]
    finally:
        src.close()


def test_binding_matches_pi_and_scan_generation(setup_map):
    real, _ = setup_map
    remote = RemoteSensorLink("demo")
    tracking = FsdLive(clock=lambda: 10.0)
    subscribe = partial(remote.subscribe_fsd, 0, 0)
    tracking.capture(real, CFG, "demo", ("a",), subscribe)
    source = tracking.source
    try:
        assert source is not None
        remote._publish_fsd(scan(10.0), 0, 1_000_000_000, 1_000_000_000)
        assert source.scans_received == 1
        other = SimpleNamespace(mode="pi", target="other", acquire_autopark=Mock())
        with pytest.raises(VehicleLinkError):
            tracking.borrow(other, object(), real, ("a",))
        other.acquire_autopark.assert_not_called()
        remote._publish_fsd(scan(10.1), 1, 1_100_000_000, 1_100_000_000)
        assert source.feed_kind is None and source.latest() is None
        same_pi = SimpleNamespace(mode="pi", target="demo", acquire_autopark=Mock())
        with pytest.raises(VehicleLinkError, match="C1 trực tiếp"):
            tracking.borrow(same_pi, object(), real, ("a",))
        same_pi.acquire_autopark.assert_not_called()
        tracking.feed(scan(10.1), "demo", ("a",))
        assert tracking.source is None
        assert remote._fsd_binding is None
    finally:
        tracking.close()
        remote.close()


def test_source_failure_cannot_silently_start_simulation(observer, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    window, bar, _ = install_map(observer)
    window.plan_straight()
    wait_plan(window, observer[0])
    window._c1_fresh = True
    connection = SimpleNamespace(mode="pi", connected=True, io=object(), target="demo",
                                 acquire_autopark=Mock())
    monkeypatch.setattr(window, "_shared_car_connection", connection)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    warn = Mock()
    monkeypatch.setattr(QMessageBox, "warning", warn)
    bar.bridge.run()
    warn.assert_called_once()
    connection.acquire_autopark.assert_not_called()
    assert window.session.state == SessionState.READY


def test_live_plan_keeps_real_mode_after_pi_disconnect(observer, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    window, _, _ = install_map(observer)
    window._capture_context = ("pi", "scan")
    assert window.plan_straight()
    wait_plan(window, observer[0])
    disconnected = SimpleNamespace(mode="pi", connected=False, requested=False)
    monkeypatch.setattr(window, "_shared_car_connection", disconnected)
    warning = Mock()
    monkeypatch.setattr(QMessageBox, "warning", warning)
    window.run()
    warning.assert_called_once()
    assert window.session.state == SessionState.READY
    assert window.session.run_link is None and window.session.world is None


def test_new_stream_after_ready_discards_path_and_automatically_builds_new_map(observer, monkeypatch):
    from tests.test_fsd_goal_sync import install_map
    panel, bar, _ = install_map(observer)
    assert panel.plan_straight()
    from tests.test_fsd_drive import wait_plan
    wait_plan(panel, observer[0])
    assert panel.session.state == SessionState.READY
    panel.tracking.disconnected = True
    panel.tracking.error = "Mất nguồn C1"
    panel.accept_pi_stream("pi", ("new", 2))
    monkeypatch.setattr(panel.fsd, "live_scans", lambda: ([], None))
    remap = Mock(return_value=True)
    monkeypatch.setattr(bar, "find_live", remap)
    panel.receive_scan(scan(100.), fresh=True, allow_auto_map=True)
    assert panel.session.state == SessionState.EDITING
    assert panel.session.trajectory is None and panel.slot_picker.active_real_map() is None
    assert panel.session.run_link is None and not bar.bridge.snapshot().can_run
    remap.assert_called_once()


def test_changed_pi_during_capture_cannot_publish_or_bind_old_map(observer):
    panel, _, _ = install_map(observer)
    real = panel.slot_picker.active_real_map()
    original_scene = panel.session.scenario
    panel.accept_pi_stream("pi-cu", (1, 0))
    panel._capture_context = panel._live_context()
    subscribe = Mock()
    panel.accept_pi_stream("pi-moi", (2, 1), subscribe)
    assert not panel.use_real_lidar_map(real, original_scene)
    subscribe.assert_not_called()
    assert panel.session.scenario is original_scene and panel.session.run_link is None


def test_hidden_observer_retains_survey_frame_without_drawing_c1(observer, monkeypatch):
    from autopark.rig.remote_view_link import RemoteViewSnapshot

    _, parent = observer
    panel, fsd = parent.fsd_2d, parent.fsd_beta
    parent.tabs.setCurrentWidget(panel)
    link = RemoteSensorLink("demo", camera_count=4)
    parent.link, parent.link_host = link, "demo"
    now = [100.0]
    parent.clock = fsd.clock = lambda: now[0]
    find = Mock(return_value=True)
    monkeypatch.setattr(fsd.drive_bar, "find_live", find)

    def publish(seq, epoch=1, stream=1):
        link._snapshot = RemoteViewSnapshot(status="live", scan=scan(now[0]), scan_seq=seq, scan_at=now[0],
                                            cameras=(None,) * 4, lidar_pose=(.01 * seq, 0., 0.),
                                            lidar_pose_epoch=epoch, stream_generation=stream)

    publish(1)
    parent.refresh()
    first = fsd._drawn_scan
    context = panel._live_context()
    assert first is not None

    for seq in range(2, 16):
        now[0] += .1
        publish(seq)
        parent._tick()
        fsd._tick()
    assert panel._live_context() == context and fsd.scan_fresh()
    assert fsd._drawn_scan is first and fsd._last_scan is link.snapshot().scan
    assert fsd.capture_odometry([link.snapshot().scan]) == (.15, 0., 0.)
    find.assert_not_called()

    parent.refresh()
    assert fsd._drawn_scan is link.snapshot().scan
    now[0] += .1
    publish(15, epoch=2)
    parent._tick()
    assert panel._live_context() != context and len(fsd._live) == 1
    context = panel._live_context()
    publish(15, epoch=2, stream=2)
    parent._tick()
    assert panel._live_context() != context and len(fsd._live) == 1
