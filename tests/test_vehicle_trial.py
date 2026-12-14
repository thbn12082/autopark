"""Lặp lại quy trình thử pin với nhánh USB giả hoặc Qt offscreen."""
import json
import os
from unittest.mock import Mock
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PySide6.QtWidgets import QMessageBox, QApplication
from PySide6.QtCore import QSettings
from autopark.application.straight_trial import straight_trial_matches
from autopark.bootstrap.cli import parse_args
from autopark.bootstrap.desktop import build_window, create_services
from autopark.bootstrap.pages import ShellOptions
from autopark.domain.types import Pose, Obstacle
from autopark.storage.vehicle_trial import save_trial
from autopark.ui.vehicle_trial import prepare_trial_window
from autopark.ui.car_connection import CarConnection
from tests.test_fsd_goal_sync import observer, install_map
from tests.test_fsd_drive import wait_plan
from tests.test_fsd_c1_drive import Rig


def test_launcher_and_shared_connection(tmp_path, monkeypatch):
    from autopark.ui.remote_sensor_view import RemoteSensorLink
    app = QApplication.instance() or QApplication([])
    # Dựng đúng cửa sổ thật và chặn mọi I/O ở cổng, ghi số lần yêu cầu.
    c = CarConnection(auto_tick=False)
    connect = Mock(return_value=True)
    monkeypatch.setattr(c, "connect_to", connect)
    monkeypatch.setattr(RemoteSensorLink, "start", Mock(side_effect=AssertionError("Chỉ thử ngoại tuyến")))
    settings = QSettings(str(tmp_path/"trial.ini"), QSettings.Format.IniFormat)
    settings.setValue("ket_noi_xe/mode", "sim")
    settings.setValue("ket_noi_xe/host", "pi-da-luu")
    services = create_services(connection=c, settings=settings)
    window = build_window(ShellOptions(auto_connect=False), services=services, start_page="lai_tay")
    try:
        window.show()
        bar = prepare_trial_window(window)
        app.processEvents()
        connect.assert_called_once_with("pi", "pi-da-luu")
        assert window.current == "lai_tay" and window.page_widget("lai_tay").speed.value() == 60
        assert window.page_widget("ket_noi_xe")._mode() == "pi"
        assert not c.driving_allowed and c.io is None
        assert len(bar.actions()) >= 4
        bar.actions()[3].trigger()
        assert window.current == "lai_tay" and not c.driving_allowed
        assert parse_args(["--thu-xe"]).thu_xe
    finally:
        window.close()
        services.shutdown()
        app.processEvents()


@pytest.mark.parametrize("reverse", [False, True])
def test_both_straight_plans_use_vehicle_axis(observer, reverse):
    window, bar, _ = install_map(observer)
    window.plan_straight(reverse=reverse)
    wait_plan(window, observer[0])
    traj, start = window.session.trajectory, window.session.scenario.start
    assert window._trial_problem() == ""
    assert window.session.run_link is None and straight_trial_matches(start, traj, reverse)
    assert not straight_trial_matches(start, traj, not reverse)
    assert start.to_body(traj.goal.x,traj.goal.y) == pytest.approx((-.5 if reverse else .5, 0))
    pts = list(traj.points)
    pts[1] = replace(pts[1], pose=Pose(*start.to_world(0, .05), start.yaw))
    assert not straight_trial_matches(start, replace(traj, points=pts), reverse)


def test_obstacle_behind_aborts_old_ready_plan(observer, monkeypatch):
    w, bar, _ = install_map(observer)
    w.plan_straight()
    wait_plan(w, observer[0])
    s = w.session.scenario.start
    w.session.scenario.obstacles.append(Obstacle("hop", *s.to_world(-.25,0), .06,.08))
    w.plan_straight(reverse=True)
    assert w._trial_problem()
    warn = Mock()
    monkeypatch.setattr(QMessageBox,"warning",warn)
    w.run()
    warn.assert_called_once()
    assert w.session.run_link is None


def test_trial_disconnected_does_not_move_virtual_car(observer, monkeypatch, tmp_path):
    w, _, _ = install_map(observer)
    w.trial_directory = tmp_path
    w.plan_straight(reverse=True)
    wait_plan(w,observer[0])
    monkeypatch.setattr(QMessageBox,"warning",Mock())
    w.run()
    assert w.session.world is None and w.session.run_link is None


@pytest.mark.parametrize("distance", [.5,-.5])
def test_closed_loop_trials_save_after_disarm(tmp_path,distance):
    rig = Rig(distance)
    workers = []
    saved = []
    goal = rig.session.scenario.goal

    def record(result,cmd,ev):
        assert result["disarm_ack"] and rig.fw.effort_permille == 0
        workers.append(save_trial(tmp_path,goal,result,cmd,ev,saved.append))

    try:
        rig.link.on_trial_end = record
        rig.run()
        workers[0].join(3)
        assert len(saved) == 1
        report=json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
        assert report["outcome"] == "COMPLETED" and report["disarm_ack"]
        assert report["tracking_metrics"]["position_error_m"] < .05
        assert (report["tracking_metrics"]["reverse_m"] > .42) == (distance < 0)
    finally:
        rig.close()
    assert len(workers) == 1


def test_trial_neutral_after_early_close(tmp_path):
    rig = Rig(.5)
    results=[]
    try:
        rig.link.on_trial_end = lambda result,*rest: results.append(result)
        rig.session.start_run()
        rig.session.close()
        assert len(results)==1 and results[0]["outcome"]=="CLOSED" and results[0]["disarm_ack"]
    finally:
        rig.close()


@pytest.mark.parametrize("threshold,expected", [(126,"COMPLETED"),(130,"COMPLETED"),(131,"STOPPED")])
def test_floor_reverse_profile_uses_tracking_cap(threshold, expected):
    rig = Rig(-.50, breakaway=threshold)
    try:
        # Chiều lùi đúng preset xe thật, cổng ở biên vẫn là giả.
        rig.link._segment_launch = False
        rig.link.reverse_trial = True
        rig.run()
        assert rig.session.state.value == expected
        assert rig.peak <= 130
        from autopark.transport.protocol import Command, FrameParser
        sent = {m.sequence:m for m in FrameParser().feed(b"".join(rig.port.written))
                if isinstance(m, Command) and m.enable}
        assisted = [sent[r["seq"]] for r in rig.link.command_rows if r["sent"] and "khởi hành" in r["note"]]
        assert assisted and all(m.validity_ms <= 100 and -130 <= m.speed_mm_s < 0 for m in assisted)
        if expected == "COMPLETED":
            assert abs(rig.x + .50) < .05
        else:
            assert rig.x == 0 and rig.session.world.time <= 1.05
    finally:
        rig.close()

@pytest.mark.parametrize("approve,issues_after,starts", [(False, [], 0), (True, ["C1 cũ"], 0), (True, [], 1)])
def test_reverse_trial_modal_revalidates_and_binds(observer,monkeypatch,tmp_path,approve,issues_after,starts):
    from types import SimpleNamespace
    w, _, _ = install_map(observer)
    w.trial_directory = tmp_path
    conn = SimpleNamespace(connected=True, mode="pi", io=object())
    monkeypatch.setattr(w,"_shared_car_connection",conn)
    w.plan_straight(reverse=True)
    wait_plan(w,observer[0])
    w._c1_fresh=True
    issues = Mock(side_effect=[[],issues_after])
    link=Mock()
    borrow=Mock(return_value=link)
    monkeypatch.setattr(w.tracking,"start_issues",issues)
    monkeypatch.setattr(w.tracking,"borrow",borrow)
    monkeypatch.setattr(w.session,"set_vehicle_link",Mock())
    start=Mock()
    monkeypatch.setattr(w,"_start_selected_run",start)
    answer=QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.Cancel
    confirm=Mock(return_value=answer)
    monkeypatch.setattr(QMessageBox,"question",confirm)
    monkeypatch.setattr(QMessageBox,"warning",Mock())
    w.run()
    assert "lùi" in confirm.call_args.args[2]
    assert issues.call_count == (2 if approve else 1)
    assert start.call_count == borrow.call_count == starts
    if starts:
        assert link.reverse_trial and callable(link.on_trial_end)
