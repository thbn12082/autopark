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
