"""Phím hiệu chuẩn và nạp lại bảng sau khi đóng app. Chỉ dùng thư mục tạm và bo giả."""

import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from autopark.application.session import SessionState
from autopark.storage.drive_profile import load_profile, vehicle_key
from autopark.storage.vehicle_trial import save_trial
from tests.test_fsd_drive import wait_plan
from tests.test_fsd_goal_sync import install_map, observer
from tests.test_shared_drive_profile import signals


@pytest.mark.parametrize("tab", ["fsd_2d", "fsd_beta"])
def test_calibration_keyboard_only_plans(observer, monkeypatch, tab):
    app, parent = observer
    panel, bar, _ = install_map(observer)
    view = getattr(parent, tab)
    parent.tabs.setCurrentWidget(view)
    parent.resize(1200, 900)
    parent.show()
    parent.activateWindow()
    app.processEvents()
    panel._c1_fresh = True
    confirm = Mock(side_effect=AssertionError("Phím lập đường không được hỏi chạy xe"))
    monkeypatch.setattr(QMessageBox, "question", confirm)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_F7, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert panel.session.route_intent == "drive_calibration"
    wait_plan(panel, app)
    assert panel.session.state == SessionState.READY
    assert panel.session.trajectory.n_cusps == 1 and not panel.session.simulating
    assert panel.session.run_link is None and not confirm.called
    assert bar.bridge.set_goal(.45, .65, -1.5707963267948966)
    assert panel.session.route_intent is None and panel.session.trajectory is None


@pytest.mark.parametrize("tab", ["fsd_2d", "fsd_beta"])
def test_extra_scan_stays_on_current_stream(observer, monkeypatch, tab):
    app, parent = observer
    panel, bar, _ = install_map(observer)
    view = getattr(parent, tab)
    parent.tabs.setCurrentWidget(view)
    parent.show()
    parent.activateWindow()
    app.processEvents()
    panel.accept_pi_stream("pi-test", (1, 0))
    panel._c1_fresh, panel._c1_source = True, "pi_lidar"
    panel.tracking.map = panel.slot_picker.active_real_map()
    panel.tracking.context = panel._live_context()
    action = Mock(wraps=panel._restart_capture)
    monkeypatch.setattr(panel, "_restart_capture", action)
    panel._c1_source = "replay"
    assert not panel._add_c1_view() and not action.called
    panel._c1_source = "pi_lidar"
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    app.processEvents()
    action.assert_called_once()
    assert panel._survey and not panel.session.simulating and panel.session.run_link is None
    assert not bar.bridge.snapshot().can_run
    panel.accept_pi_stream("pi-test", (1, 1))
    assert panel._survey is None


def _mock_saved_course(root, cfg, goal, *, gain=1.):
    # Dữ liệu giao thức tổng hợp ở thư mục pytest, tuyệt đối không ghi vào runs/thu_xe.
    key = vehicle_key(cfg, "pi-test", "1.13")
    scans, frames = signals(gain)
    result = dict(transport="SshSerialPort", esp32_via_pi=True, firmware="1.13", vehicle_key=key,
                  calibration_course=True, outcome="COMPLETED", leg_directions=[1, -1],
                  final_estimate=dict(within_goal_and_stopped=True), profile_loaded=False,
                  neutral_confirmed=True, disarm_ack=True, end_stop_seq=5,
                  disarm_evidence=dict(ack=True, ack_t=15., telemetry_t=15.04, board_state="DISARMED",
                                       fault=0, effort=0., sequences=[6], ack_seq=6, deadline=15.2),
                  localization=scans, motor_feedback=frames, fixture="offline", wheelbase_m=cfg.wheelbase)
    commands = [dict(kind="TRACK", pose_simulated=0, sent=1, target_speed_mps=v) for v in (.1, -.1)]
    feedback = []
    task = save_trial(root, goal, result, commands, [], feedback.append)
    task.join(3)
    assert not task.is_alive() and len(feedback) == 1
    assert feedback[0].startswith("Đã lưu bảng ga chung"), feedback
    file = root / "hieu_chuan" / "bang_ga.json"
    saved = json.loads(file.read_text(encoding="utf8"))
    assert (root / saved["trial"]).is_file() and len(saved["points"]) == 12
    return key


def test_saved_course_reload_in_new_process(observer, tmp_path):
    panel, _, _ = install_map(observer)
    key = _mock_saved_course(tmp_path, panel.session.cfg, panel.session.scenario.goal)
    script = """
import sys
from pathlib import Path
from autopark.storage.scenario_store import load_vehicle_config
from autopark.storage.drive_profile import load_profile, vehicle_key
cfg = load_vehicle_config(Path('configs/vehicle_measured.json'))
key = vehicle_key(cfg, 'pi-test', '1.13')
assert key == sys.argv[2]
profile = load_profile(Path(sys.argv[1]), key)
assert len(profile.points) == 12
assert profile.steering_gain == 1.
assert load_profile(Path(sys.argv[1]), vehicle_key(cfg, 'pi-test', '1.14')) is None
print(profile.lookup(-1, .08, 0.))
"""
    value = subprocess.check_output([sys.executable, "-B", "-X", "utf8", "-c", script,
                                     str(tmp_path), key], cwd=Path(__file__).resolve().parents[1],
                                    text=True, timeout=15)
    assert float(value) == pytest.approx(.42)


def test_both_views_explain_missing_steering_or_missing_leg(observer, tmp_path):
    app, parent = observer
    panel, bar, _ = install_map(observer)
    panel._c1_fresh = True
    assert panel.plan_calibration()
    wait_plan(panel, app)
    assert panel.session.state == SessionState.READY
    path = panel.session.trajectory
    panel.session.state = SessionState.COMPLETED
    key = _mock_saved_course(tmp_path, panel.session.cfg, panel.session.scenario.goal)
    file = tmp_path / "hieu_chuan" / "bang_ga.json"
    old = json.loads(file.read_text(encoding="utf8"))
    data = json.loads((tmp_path / old["trial"]).read_text(encoding="utf8"))
    for missing in (False, True):
        for row in data["motor_feedback"]:
            if row["effort"] < 0 and row["steer_rad"] < 0:
                row["gyro_z_rad_s"] = None if missing else row["gyro_z_rad_s"]*.8
        before = file.read_bytes()
        worker = save_trial(tmp_path, panel.session.scenario.goal, data, data["commands"], [],
                            lambda msg: panel.calibration_saved.emit(path, msg))
        worker.join(3)
        assert not worker.is_alive()
        app.processEvents()
        notice = panel.fsd_notice()
        assert notice == panel.fsd_status.text() == bar.status.text()
        if missing:
            assert "Thiếu mẫu ga ổn định · lùi phải" in notice
            assert file.read_bytes() == before
        else:
            reason = "C1 và BNO085 lệch nhau khi lùi phải"
            assert reason in notice and "Đã lưu bảng ga chung" in notice
            assert load_profile(tmp_path, key).steering_gain is None
            assert json.loads(file.read_text(encoding="utf8"))["steering_issue"] == reason
    assert not panel.session.simulating and panel.session.run_link is None


@pytest.mark.parametrize("tab", ["fsd_2d", "fsd_beta"])
@pytest.mark.parametrize("state", ["matched", "unknown", "switched", "replaced", "other_vehicle"])
def test_reuse_from_either_view(observer, monkeypatch, tmp_path, tab, state):
    app, parent = observer
    panel, bar, _ = install_map(observer)
    parent.tabs.setCurrentWidget(getattr(parent, tab))
    panel.trial_directory = tmp_path
    key = _mock_saved_course(tmp_path, panel.session.cfg, panel.session.scenario.goal)
    io = SimpleNamespace(hello=SimpleNamespace(firmware_version="1.13"))
    target = "other" if state == "unknown" else "pi-test"
    conn = SimpleNamespace(connected=True, mode="pi", io=io, target=target)
    monkeypatch.setattr(panel, "_shared_car_connection", conn)
    panel.plan_straight(reverse=tab == "fsd_beta")
    wait_plan(panel, app)
    if state == "replaced":
        assert panel.session.planner_params.steering_gain == 1.
        _mock_saved_course(tmp_path, panel.session.cfg, panel.session.scenario.goal, gain=.68)
        assert load_profile(tmp_path, key).steering_gain == .68
    if state == "other_vehicle":
        conn.target = "other"
    panel._c1_fresh = True
    link = Mock()
    monkeypatch.setattr(panel.tracking, "start_issues", Mock(return_value=[]))
    monkeypatch.setattr(panel.tracking, "borrow", Mock(return_value=link))
    monkeypatch.setattr(panel.session, "set_vehicle_link", Mock())
    start = Mock()
    monkeypatch.setattr(panel, "_start_selected_run", start)
    def preflight(*args):
        if state == "switched" and panel.tracking.start_issues.call_count == 2:
            conn.target = "other"
        return []

    panel.tracking.start_issues.side_effect = preflight
    confirm = Mock(side_effect=AssertionError("Không hỏi lại sau nút Đi bám đường"))
    monkeypatch.setattr(QMessageBox, "question", confirm)
    monkeypatch.setattr(QMessageBox, "warning", Mock())
    panel._refresh_status()
    bar.refresh(force=True)
    follow = bar.btn_run if tab == "fsd_beta" else panel.follow_action
    if state != "other_vehicle":
        assert ("mặc định" if state == "unknown" else "bảng đã đo") in follow.toolTip()
    follow.click()
    confirm.assert_not_called()
    if state in ("switched", "other_vehicle"):
        start.assert_not_called()
        panel.tracking.borrow.assert_not_called()
        return
    start.assert_called_once()
    if state == "unknown":
        assert link.drive_profile is None
        return
    if state == "replaced":
        assert link.drive_profile.steering_gain == 1.
        panel.plan_straight(reverse=tab == "fsd_beta")
        wait_plan(panel, app)
        assert panel.session.planner_params.steering_gain == .68
        return
    assert link.drive_profile == load_profile(tmp_path, key)
    assert len(link.drive_profile.points) == 12
