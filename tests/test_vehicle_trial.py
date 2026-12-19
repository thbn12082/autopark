"""Lặp lại quy trình thử pin với nhánh USB giả hoặc Qt offscreen."""
import json
import math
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
        panel = prepare_trial_window(window)
        app.processEvents()
        connect.assert_called_once_with("pi", "pi-da-luu")
        observer_page = window.page_widget("quan_sat_pi")
        assert window.current == "quan_sat_pi" and observer_page.tabs.currentWidget() is observer_page.fsd_2d
        from PySide6.QtWidgets import QToolBar, QComboBox
        assert panel is observer_page.fsd_2d
        connection_page = window.page_widget("ket_noi_xe")
        assert not connection_page.findChildren(QComboBox)
        assert connection_page.host.text() == "pi-da-luu"
        assert not c.driving_allowed and c.io is None
        assert not window.findChild(QToolBar, "vehicleTrialBar")
        for view in (panel, observer_page.fsd_beta):
            observer_page.tabs.setCurrentWidget(view)
            app.processEvents()
            assert not view.header.isVisible()
            assert not any(widget.isVisible() for widget in view.findChildren(QComboBox))
            assert not observer_page.observation_header.isVisible()
            assert not observer_page.rig_calib_button.isVisible()
        assert parse_args(["--thu-xe"]).thu_xe
        assert not c.autopark_active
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
    assert window.session.route_intent == ("reverse" if reverse else "forward")
    assert traj.length == pytest.approx(.5, abs=1e-6)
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
        assert report["transport"] == "FirmwareSerialLoopback"
        assert report["esp32_via_pi"] is False and report["firmware"] == "1.13"
        scans = report["localization"]
        assert any(row["phase"] == "before_start" for row in scans)
        assert any(row["phase"] == "run" and row["check_used"] for row in scans)
        assert all("a_matched_fraction" in row and "a_second_ratio" in row for row in scans)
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


@pytest.mark.parametrize("threshold,expected", [(126,"COMPLETED"),(130,"COMPLETED"),(131,"COMPLETED"),(175,"COMPLETED"),(176,"STOPPED")])
def test_manual_reverse_goal_keeps_tracking_cap(threshold, expected):
    rig = Rig(-.50, breakaway=threshold)
    try:
        # Trùng hình học 50 cm nhưng đích chọn thủ công vẫn là đỗ thông thường.
        rig.link._segment_launch = False
        rig.link.parking_demo = True
        rig.run()
        assert rig.session.state.value == expected
        assert rig.peak <= 175
        from autopark.transport.protocol import Command, FrameParser
        sent = {m.sequence:m for m in FrameParser().feed(b"".join(rig.port.written))
                if isinstance(m, Command) and m.enable}
        assisted = [sent[r["seq"]] for r in rig.link.command_rows if r["sent"] and "khởi hành" in r["note"]]
        assert assisted and all(m.validity_ms <= 100 and -175 <= m.speed_mm_s < 0 for m in assisted)
        if expected == "COMPLETED":
            assert abs(rig.x + .50) < .05
        else:
            assert rig.x == 0 and rig.session.world.time <= 1.05
    finally:
        rig.close()

@pytest.mark.parametrize("fresh,issues_after,starts", [(False, [], 0), (True, ["C1 cũ"], 0), (True, [], 1)])
def test_reverse_trial_one_click_revalidates_and_binds(observer,monkeypatch,tmp_path,fresh,issues_after,starts):
    from types import SimpleNamespace
    w, _, _ = install_map(observer)
    w.trial_directory = tmp_path
    conn = SimpleNamespace(connected=True, mode="pi", io=object())
    monkeypatch.setattr(w,"_shared_car_connection",conn)
    w.plan_straight(reverse=True)
    wait_plan(w,observer[0])
    w._c1_fresh=fresh
    issues = Mock(side_effect=[[],issues_after])
    link=Mock()
    borrow=Mock(return_value=link)
    monkeypatch.setattr(w.tracking,"start_issues",issues)
    monkeypatch.setattr(w.tracking,"borrow",borrow)
    monkeypatch.setattr(w.session,"set_vehicle_link",Mock())
    start=Mock()
    monkeypatch.setattr(w,"_start_selected_run",start)
    confirm=Mock(side_effect=AssertionError("Không mở hộp xác nhận"))
    monkeypatch.setattr(QMessageBox,"question",confirm)
    monkeypatch.setattr(QMessageBox,"warning",Mock())
    hint = w.real_run_hint(w.session.trajectory)
    assert "lùi trước" in hint and "60%" in hint and "70%" in hint and "52%" in hint
    w.run()
    confirm.assert_not_called()
    assert issues.call_count == (2 if fresh else 0)
    assert start.call_count == borrow.call_count == starts
    if starts:
        assert link.reverse_trial and not link.parking_demo and callable(link.on_trial_end)


@pytest.mark.parametrize("mode", ["parallel", "forward", "reverse"])
def test_demo_goal_binds_real_branch_without_auto_start(observer, monkeypatch, tmp_path, mode):
    from types import SimpleNamespace
    from autopark.storage.vehicle_trial import load_demo_bays
    panel, bar, _ = install_map(observer)
    panel.trial_directory = tmp_path
    scene = panel.session.scenario
    obstacles = tuple(scene.obstacles)
    assert not panel.slot_picker.candidates
    bay = load_demo_bays()[mode]
    assert panel.place_demo_goal(bay)
    assert scene.goal.pose.distance_to(bay.goal(scene.start, panel.session.cfg)) < 1e-9
    assert tuple(scene.obstacles) == obstacles and panel.session.run_link is None
    bar.bridge.plan()
    wait_plan(panel, observer[0])
    assert panel.session.trajectory is not None and panel.session.run_link is None
    panel._c1_fresh = True
    conn = SimpleNamespace(connected=True, mode="pi", io=object())
    link = Mock()
    monkeypatch.setattr(panel, "_shared_car_connection", conn)
    monkeypatch.setattr(panel.tracking, "start_issues", Mock(return_value=[]))
    monkeypatch.setattr(panel.tracking, "borrow", Mock(return_value=link))
    monkeypatch.setattr(panel.session, "set_vehicle_link", Mock())
    start = Mock()
    monkeypatch.setattr(panel, "_start_selected_run", start)
    monkeypatch.setattr(QMessageBox, "question", Mock(return_value=QMessageBox.StandardButton.Yes))
    panel.run()
    start.assert_called_once()
    assert link.parking_demo and not link.reverse_trial


def test_parking_assist_refuses_invalid_legs_and_keeps_tracking_cap():
    from autopark.application.vehicle_link import VehicleLinkError
    rig = Rig()
    try:
        rig.link.parking_demo = True
        path = rig.session.trajectory
        for changes in (1, 2, 3):
            with pytest.raises(VehicleLinkError):
                rig.link.prepare_trajectory(replace(path, segments=[path.segments[0]] * (changes+1)))
        rig.link.prepare_trajectory(path)
        assert rig.link.demo_assist_active and rig.link.throttle.adaptive_parking
        assert rig.link.throttle.launch_cap == .60 and rig.link.throttle.throttle_cap == .52
        assert rig.link.steering_deadband == pytest.approx((.003, math.radians(.7)))
    finally:
        rig.close()


@pytest.mark.parametrize("issue", ["obstacle", "silent", "stall"])
def test_demo_profile_aborts_after_fault(issue):
    rig = Rig(-.50, breakaway=126)
    trials = []
    try:
        rig.link.parking_demo = True
        rig.link._segment_launch = False
        rig.link.on_trial_end = lambda result, *_: trials.append(result)
        rig.run(issue)
        assert rig.link.demo_assist_active and rig.session.state.value in ("STOPPED", "FAULT")
        expected = {"obstacle": "vật cản", "silent": "cũ", "stall": "không tiến gần"}
        assert expected[issue] in rig.session.stop_reason
        assert rig.peak <= 175 and rig.fw.effort_permille == 0
        assert len(trials) == 1 and trials[0]["disarm_ack"]
        assert trials[0]["outcome"] in ("STOPPED", "FAULT")
        assert any(row["phase"] == "run" for row in trials[0]["localization"])
    finally:
        rig.close()


@pytest.mark.parametrize("case", ["forward50", "reverse50", "forward", "reverse", "parallel", "reverse90", "reverse90_3d",
                                    "calibration", "calibration_3d",
                                    "drag30", "drag_back30", "corner2d", "corner3d", "heavy2d", "heavy3d", "replan"])
def test_confirmed_ui_run_goes_through_shared_pi_profile(observer, tmp_path, monkeypatch, case, request):
    _run_ui_trial(observer, tmp_path, monkeypatch, case, request)


@pytest.mark.parametrize(("measure", "drive"), [
    ("calibration", "reverse90_3d"), ("calibration_3d", "reverse90")])
def test_calibrate_close_reopen_and_park(tmp_path, monkeypatch, request, measure, drive):
    """Cùng xe giả, hai phiên độc lập. Chỉ bảng ghi trong tmp_path đi qua hai lượt."""
    from tests.test_fsd_goal_sync import offline_observer
    path = tmp_path / "hieu_chuan" / "bang_ga.json"
    with monkeypatch.context() as patch, offline_observer(patch) as window:
        _run_ui_trial(window, tmp_path, patch, measure, request, local_bridge=True)
    assert path.is_file()
    raw = path.read_bytes()
    measured = json.loads(raw)
    assert measured["steering_delay_ms"] == pytest.approx(100, abs=20)
    assert measured["steering_gain"] == pytest.approx(.68, abs=.015)
    assert not measured["steering_issue"]
    assert len(measured["points"]) >= 6
    assert (tmp_path / measured["trial"]).is_file()
    request.node.user_properties.extend([("profile_points", len(measured["points"])),
                                        ("steering_gain", measured["steering_gain"])])
    with monkeypatch.context() as patch, offline_observer(patch) as window:
        _run_ui_trial(window, tmp_path, patch, drive, request, local_bridge=True)
    assert path.read_bytes() == raw
    assert len(list(tmp_path.glob("*.json"))) == 2
    assert not list(tmp_path.rglob("*.partial"))


@pytest.mark.parametrize("side", [1, -1], ids=["left", "right"])
def test_calibrate_then_park_without_reconnect(observer, tmp_path, monkeypatch, request, side):
    """Cùng một xe, cửa sổ và phiên bo giả từ lúc hiệu chuẩn tới khi lùi vào giữa hai hộp."""
    case = "calibration_3d" if side > 0 else "calibration"
    _run_ui_trial(observer, tmp_path, monkeypatch, case, request, local_bridge=True, next_side=side)


def test_reverse_first_calibration_saves_profile(observer, tmp_path, monkeypatch, request):
    """Cùng cổng giả 1.13, kiểm cả chiều đầu, một lần bấm chạy và dữ liệu lưu."""
    _run_ui_trial(observer, tmp_path, monkeypatch, "calibration_reverse", request, local_bridge=True)
    profile = json.loads((tmp_path / "hieu_chuan" / "bang_ga.json").read_text(encoding="utf8"))
    assert profile["steering_gain"] == pytest.approx(.68, abs=.015)
    assert len(profile["points"]) >= 6


def _run_ui_trial(observer, tmp_path, monkeypatch, case, request, *, local_bridge=False, next_side=None):
    from functools import partial
    from autopark.application import fsd_live, fsd_vehicle_link
    from autopark.application.lidar_real_parking import RealLidarMap, scenario_from_map
    from autopark.application.session import SessionState
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.rig.remote_view_link import RemoteSensorLink
    from autopark.storage import vehicle_trial
    from autopark.transport.protocol import State

    app, parent = observer
    panel = parent.fsd_2d
    from autopark.storage.vehicle_trial import load_demo_bays
    from tests.test_classroom_demo import floor_layout, inside_bay
    bay = load_demo_bays().get(case)
    scene, slot = floor_layout(case, bay) if bay else (None, None)
    reverse = case in ("reverse50", "drag_back30", "replan")
    drag = case in ("drag30", "drag_back30", "replan")
    threshold = (175 if reverse else 150) if drag else 126
    corner = case in ("corner2d", "corner3d", "heavy2d", "heavy3d")
    perpendicular = case in ("reverse90", "reverse90_3d")
    calibrating = case.startswith("calibration")
    back_first = case == "calibration_reverse"
    through_worker = case == "parallel" or perpendicular or calibrating
    prior = set(tmp_path.glob("*.json"))
    if local_bridge:
        from tests.pi_firmware_stream import local_pi_stream
        from tests.test_reverse_load_1039 import EarlyLoadRig
        assert through_worker and tmp_path != vehicle_trial.TRIAL_ROOT
        rig = EarlyLoadRig(.12, transport_factory=local_pi_stream)
    elif perpendicular:
        from tests.test_reverse_load_1039 import EarlyLoadRig
        rig = EarlyLoadRig(.12)
    else:
        rig = Rig(breakaway=155 if corner else threshold, scene=scene)
    if corner:
        rig.turn_drag_mps = .16 if case.startswith("heavy") else .12
    conn = CarConnection(auto_tick=False, clock=rig.clock)
    remote = RemoteSensorLink("loopback")
    # Chỉ các biên phần cứng và đồng hồ là giả. FSD dùng đường đăng ký Pi, mượn cổng và START thật của ứng dụng.
    conn.io, conn.mode, conn.target = rig.io, "pi", "loopback"
    if local_bridge:
        conn.target = "autopark-test.invalid"
    if next_side is not None:
        assert local_bridge and calibrating
        panel.fsd.clock = rig.clock
        panel.fsd.drive_bar.record_root = tmp_path / "scans"
    panel.tracking.clock = rig.clock
    monkeypatch.setattr(panel, "_shared_car_connection", conn)
    factory = fsd_live.build_fsd_source
    monkeypatch.setattr(fsd_live, "build_fsd_source", partial(factory, threaded=False))
    confirm = Mock(return_value=QMessageBox.StandardButton.Yes)
    warning = Mock()
    monkeypatch.setattr(QMessageBox, "question", confirm)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    workers = []

    def save(*args):
        worker = save_trial(*args)
        workers.append(worker)
        return worker

    monkeypatch.setattr(vehicle_trial, "save_trial", save)
    if through_worker:
        # Giả lập SSH kích hoạt cả luồng điều khiển thật lẫn nhánh lưu mặc định.
        # Qt cấp từng nhịp cho đồng hồ giả. Chỉ luồng FSD gọi advance.
        from threading import Event, get_ident
        from autopark.application import fsd_control
        permit, finished = Event(), Event()
        advance = panel.session.advance
        qt_thread = get_ident()

        def worker_step(dt):
            assert get_ident() != qt_thread
            assert permit.wait(2.)
            permit.clear()
            try:
                return advance(dt)
            finally:
                finished.set()

        # Sau ACK không còn nhịp lái. Đồng hồ bo giả vẫn phải tiến
        # để có khung DISARMED mới, như bo thật chạy độc lập.
        sleep = fsd_control.sleep

        def board_wait(seconds):
            if panel.session.simulating:
                sleep(seconds)
            else:
                rig.port.advance(max(1, round(1000 * seconds)))

        monkeypatch.setattr(panel.session, "advance", worker_step)
        monkeypatch.setattr(fsd_control, "sleep", board_wait)
        monkeypatch.setattr(vehicle_trial, "TRIAL_ROOT", tmp_path)
        if not local_bridge:
            monkeypatch.setattr(fsd_vehicle_link, "SshSerialPort", type(rig.io.transport))
    else:
        panel.trial_directory = tmp_path
    try:
        panel.accept_pi_stream(conn.target, (id(remote), 0), partial(remote.subscribe_fsd, 0, 0))
        if next_side is None:
            lm = rig.source.estimator.lmap
            real = RealLidarMap(lm.states, lm.grid, rig.start, ["mô phỏng giao thức Pi"])
            panel._capture_context = panel._live_context()
            assert panel.use_real_lidar_map(real, scenario_from_map(real, rig.session.cfg))
            panel.slot_picker.real_map = real, panel.session.scenario

        def scan(*, publish=True):
            angles, ranges = rig.scanner.scan(rig.truth)
            now = rig.clock()
            frame = LidarScan(SourceStamp("pi_lidar", now, frame_id="lidar"), tuple(angles), tuple(ranges))
            ns = round(now * 1e9)
            remote._publish_fsd(frame, 0, ns, ns)
            if publish and panel.tracking.source is not None:
                panel.tracking.source.pump()
            if next_side is not None:
                panel.fsd.submit(frame, None, 0, received_at=now)
            panel.receive_scan(frame, fresh=True, allow_auto_map=next_side is not None)

        def collect(count):
            for _ in range(count):
                rig.port.advance(100)
                conn.tick()
                scan()
                if panel.slot_picker.busy:
                    assert panel.slot_picker.wait(30)

        collect(55 if next_side is not None else 15)
        panel._refresh_status()
        if calibrating:
            if back_first:
                scene = panel.session.scenario
                scene.maneuver = replace(scene.maneuver, area_half_extent_m=1.4)
            status = parent.fsd_beta.drive_bar.status if case.endswith("3d") else panel.fsd_status
            shortcut = "Ctrl+Shift+F7" if back_first else "Ctrl+F7"
            action, = [a for a in status.actions() if a.shortcut().toString() == shortcut]
            action.trigger()
            assert not confirm.called and not conn.autopark_active
        elif corner or perpendicular:
            # Đích 12:04 và đích cuối lượt T5. Kéo xe tự do, không gán
            # kiểu đỗ bằng mã ngoài ứng dụng. Bên phải đối xứng qua cầu 3D.
            x, y, yaw = (.45, .65, -math.pi/2) if perpendicular else (-.5266, .5302, math.radians(-84.07))
            if case.endswith("3d"):
                y, yaw = -y, -yaw
            goal = Pose(*rig.start.to_world(x, y), rig.start.yaw + yaw)
            if not case.endswith("3d"):
                assert panel._commit_goal_pose(goal)
                panel.plan_action.click()
            else:
                bar = parent.fsd_beta.drive_bar
                bar.refresh(force=True)
                px, py, a = bar.bridge.snapshot().pose
                parent.fsd_beta.schematic.on_goal_selected(*Pose(px, py, a).to_body(goal.x, goal.y), goal.yaw - a)
                assert bar.btn_plan.isEnabled() and bar.bridge.snapshot().goal_source == "manual"
                bar.btn_plan.click()
        elif drag:
            goal = Pose(*rig.start.to_world(-.299 if reverse else .299, .008), rig.start.yaw)
            assert panel._commit_goal_pose(goal)
            panel.fsd.drive_bar.bridge.plan()
        elif case in ("reverse", "parallel"):
            assert panel.slot_picker.start() and panel.slot_picker.wait(30)
            assert panel.select_c1_case("demo_song_song" if case == "parallel" else "demo_vuong_goc")
            slot = panel.session.goal_slot
            assert slot is not None
            panel.fsd.drive_bar.bridge.plan()
        elif bay is not None:
            assert panel.place_demo_goal(bay)
            panel.fsd.drive_bar.bridge.plan()
        else:
            assert panel.plan_straight(reverse=reverse)
        wait_plan(panel, app)
        assert panel.session.state == SessionState.READY and not conn.autopark_active
        assert rig.fw.state == State.DISARMED
        panel._refresh_status()
        panel.fsd.drive_bar.refresh(force=True)
        if calibrating:
            assert panel.session.trajectory.source_id == "drive_calibration"
            assert panel.session.trajectory.n_cusps == 1
            if back_first:
                assert "Lùi chữ S" in panel.fsd_notice()
                assert panel.session.trajectory.length == pytest.approx(2.10, abs=.001)
        if perpendicular:
            path = panel.session.trajectory
            assert panel.session.route_intent is None
            assert [path.points[a].direction for a, _ in path.segments] == [1, -1]
            assert path.reverse_corner_reserve_m >= .20
            assert max(abs(p.steer) for p in path.points) <= math.radians(16) + 1e-6
            assert path.end_pose.distance_to(goal) < .001
        if corner:
            assert panel.session.trajectory.n_cusps == 0
            assert all(p.direction == -1 for p in panel.session.trajectory.points)
            assert panel.session.trajectory.end_pose.distance_to(goal) < .001
        use_3d = case in ("parallel", "reverse50", "drag_back30") or case.endswith("3d")
        button = panel.fsd.drive_bar.btn_run if use_3d else panel.follow_action
        assert button.isEnabled()
        hint = button.toolTip()
        assert not conn.autopark_active and not confirm.called
        button.click()
        assert panel.session.state == SessionState.RUNNING, warning.call_args
        assert not confirm.called and conn.autopark_active
        if back_first:
            assert "lùi trước" in hint and "Lùi chữ S" in hint
        link = panel.session.run_link
        if local_bridge:
            assert link.io is rig.io
            assert (link.drive_profile is None) == calibrating
            if not calibrating:
                assert "bảng đã đo" in hint
                assert link.drive_profile.steering_gain == panel.session.planner_params.steering_gain
                assert panel.session.tracker.steering_gain == link.drive_profile.steering_gain
        assert link.hardware_actuators and not link.virtual_board
        loop = panel._control_loop
        assert (loop is not None) == through_worker

        def drive_ticks(limit, delay, *, check=None):
            current = panel._control_loop
            for tick in range(limit):
                if case == "replan" and rig.x < -.065:
                    rig.frozen = True
                rig.port.advance(20)
                if check is not None:
                    check()
                if tick % 5 == 0:
                    scan(publish=not delay)
                if delay and tick % 5 == delay:
                    panel.tracking.source.pump()
                if current is not None:
                    current.pulse()
                    finished.clear()
                    permit.set()
                    assert finished.wait(2.)
                else:
                    panel.session.advance(.02)
                if not panel.session.simulating:
                    break
            if current is not None:
                panel.finish_control()

        drive_ticks(2100 if corner or perpendicular or calibrating else 550,
                    2 if perpendicular else 3 if corner else 0)
        if case == "replan":
            # Kẹt sau khi đã lăn. Chỉ thay việc dựng lưới nặng bằng bản đồ
            # giả lập thứ hai, không bỏ qua chuyển trạng thái và bộ lập đường.
            assert panel.session.state == SessionState.STOPPED, panel.session.stop_reason
            assert link._end_disarmed and panel._replan is not None
            panel._on_tick()
            # Bo xác nhận DISARM trước khi hoàn tất giảm ga về 0.
            rig.port.advance(150)
            conn.tick()
            assert not conn.autopark_active and rig.fw.effort_permille == 0
            before = rig.io.stats.commands_sent
            for _ in range(9):
                rig.port.advance(100)
                conn.tick()
                scan()
            ticket = panel._replan
            source = panel.tracking.source
            sample = source.latest()
            assert ticket.at_capture(sample, rig.clock(), source.config.max_pose_age_s)
            assert ticket.connected(conn, panel._live_context())
            goal = ticket.goal.pose
            monkeypatch.setattr(panel.fsd, "live_scans", lambda: ([source.last_scan], None))

            def rebuild(scans, root=None):
                fresh = RealLidarMap(lm.states, lm.grid, rig.start, ["C1 mới"])
                panel._capture_context = panel._live_context()
                panel._capture_end_t = scans[-1].stamp.t
                assert panel.use_real_lidar_map(fresh, scenario_from_map(fresh, rig.session.cfg))
                panel.slot_picker.real_map = fresh, panel.session.scenario
                return True

            monkeypatch.setattr(panel, "load_live_scans", rebuild)
            panel._check_replan()
            assert panel._replan_capture is not None
            panel._check_replan()
            wait_plan(panel, app)
            assert panel.session.state == SessionState.READY
            assert panel.session.route_intent == "reverse"
            restored = panel.session.scenario.goal.pose
            assert rig.start.to_body(restored.x, restored.y) == pytest.approx(sample.pose.to_body(goal.x, goal.y))
            assert panel._replan is None and rig.io.stats.commands_sent == before
            assert not confirm.called and rig.fw.state == State.DISARMED
            workers[0].join(3)
            return
        assert panel.session.state == SessionState.COMPLETED, panel.session.stop_reason
        if calibrating:
            assert abs(rig.x - (-.10 if back_first else .10)) < .05
        elif slot is not None:
            assert inside_bay(rig.truth, slot, rig.session.cfg)
        elif corner or perpendicular:
            assert abs(rig.truth.heading_error_to(goal)) < math.radians(5)
        else:
            reference = .299 if drag else .50
            assert abs(rig.x - (-reference if reverse else reference)) < .05
        error = rig.truth.distance_to(panel.session.scenario.goal.pose)
        assert error < panel.session.scenario.goal.tolerance_xy
        if local_bridge:
            yaw_error = abs(rig.truth.heading_error_to(panel.session.scenario.goal.pose))
            assert yaw_error <= panel.session.scenario.goal.tolerance_yaw
            step = "calibration" if calibrating else "parking"
            request.node.user_properties.extend([(step + "_error_cm", round(100*error, 2)),
                                                (step + "_yaw_deg", round(math.degrees(yaw_error), 2))])
        request.node.user_properties.append(("simulated_error_cm", round(100 * error, 2)))
        request.node.user_properties.append(("simulated_distance_cm", round(100 * rig.x, 2)))
        panel._on_tick()
        assert link._end_disarmed and not conn.autopark_active and conn.io.connected
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        warning.assert_not_called()
        assert len(workers) == 1
        workers[0].join(3)
        assert not workers[0].is_alive()
        saved_path, = set(tmp_path.glob("*.json")) - prior
        report = json.loads(saved_path.read_text(encoding="utf-8"))
        assert report["outcome"] == "COMPLETED" and report["disarm_ack"]
        assert report["esp32_via_pi"] == through_worker
        if loop is not None:
            assert report["neutral_confirmed"] and report["board_state"] == "DISARMED"
            assert report["control_loop"]["ticks"] > 0
        assert report["reverse_trial"] == (case == "reverse50")
        assert report["tracking_cap"] == .52
        assert report["control_trace"]
        assert ("66%" in hint) == bool(report["curve_legs"])
        assert ("Bù khi đang tiến trên cung" in hint) == bool(report["forward_curve_legs"])
        assert report["forward_curve_cap"] == (.60 if report["forward_curve_legs"] else None)
        assert all(row["sample_age_ms"] is not None and row["validity_ms"] <= 250
                   for row in report["control_trace"])
        assert report["launch_cap"] == (.70 if -1 in report["leg_directions"] else .60)
        assert report["adaptive_parking"]
        assert any(abs(row["effort"]) > 0 for row in report["motor_feedback"])
        if calibrating:
            from autopark.control.drive_profile import fit_profile
            assert report["calibration_course"] and not report["profile_loaded"]
            assert report["leg_directions"] == ([-1, 1] if back_first else [1, -1])
            assert len(fit_profile(report["localization"], report["motor_feedback"], report["control_trace"]).points) >= 6
            app.processEvents()
            if local_bridge:
                assert "Đã lưu bảng ga chung" in panel.fsd_notice(), panel.fsd_notice()
                assert "Hệ số lái" in panel.fsd_notice() and ".json" not in panel.fsd_notice()
                assert panel.fsd_status.text() == panel.fsd_notice()
                assert parent.fsd_beta.drive_bar.status.text() == panel.fsd_notice()
                assert report["transport"] == "SshSerialPort" and report["wheelbase_m"] == .21
            else:
                assert "giữ nguyên bảng ga" in panel.fsd_notice()
                assert "Thiếu xác nhận" in panel.fsd_notice()
                # Cổng bo giả trực tiếp không được xuất bảng hiệu chuẩn.
                assert not (tmp_path / "hieu_chuan" / "bang_ga.json").exists()
        elif perpendicular:
            if local_bridge:
                assert report["profile_loaded"] and not report["calibration_course"]
                assert report["steering_gain"] == link.drive_profile.steering_gain
                assert any(r["profile_level"] is not None for r in report["control_trace"])
                assert any(r["profile_trim"] for r in report["control_trace"])
                request.node.user_properties.extend([
                    ("table_hits", sum(r["profile_level"] is not None for r in report["control_trace"])),
                    ("trim_ticks", sum(bool(r["profile_trim"]) for r in report["control_trace"])),
                ])
            assert report["leg_directions"] == [1, -1]
            assert report["curve_legs"] == [1]
            assert report["end_stop_seq"] is not None
            assert report["disarm_evidence"]["telemetry_t"] > report["disarm_evidence"]["ack_t"]
            assert sum(e["code"] == "START_CHECK" for e in report["events"]) == 1
            assert min(rig.efforts) <= -165 and max(rig.efforts) >= 135
        elif corner:
            assert report["curve_legs"] == [0] and report["curve_cap"] == .66
            assert report["reverse_corner_reserve_m"] > 0
            assert report["leg_directions"] == [-1] and not report["straight_50cm"]
            assert any(z["curve"] == "hold" for z in report["control_trace"])
            assert any(z["curve"] == "apply" for z in report["control_trace"])
        elif drag:
            assert not report["straight_50cm"] and report["parking_assist"]
            assert report["leg_directions"] == ([-1] if reverse else [1])
            assert max(abs(z["effort"]) for z in report["motor_feedback"]) == pytest.approx(threshold/1000)
        elif bay is None:
            assert report["straight_50cm"]
            assert abs(report["straight_metrics"]["displacement_m"]) == pytest.approx(.5, abs=.05)
            assert report["straight_metrics"]["launch_delay_s"] > 0
        assert any(row["phase"] == "run" and row["decision"] == "OK" for row in report["localization"])
        if next_side is not None:
            _park_after_course(panel, rig, conn, tmp_path, next_side, collect, drive_ticks,
                               workers, confirm, warning, request)
    finally:
        panel.tracking.close()
        remote.close()
        panel.session.close()
        conn.io = None
        conn.shutdown()
        rig.close()


def _park_after_course(panel, rig, conn, root, side, collect, drive_ticks, workers, confirm, warning, request):
    """Đặt hộp sau khi xe dừng. Chỉ bộ phát tia và bộ chấm biết hình học thật."""
    from autopark.application.session import SessionState
    from autopark.domain.types import ParkingSlot
    from autopark.evaluation.collision_oracle import pose_ok
    from autopark.evaluation.parking_rehearsal import inside_bay
    from autopark.transport.protocol import State

    profile = root / "hieu_chuan" / "bang_ga.json"
    saved = profile.read_bytes()
    old_map = panel.slot_picker.active_real_map()
    session_id = rig.io.session_id
    sent = rig.io.stats.commands_sent
    old_logs = set(root.glob("*.json"))
    # C1 kịp thu đủ sàn trống trong lúc chờ đặt hộp. Cả hai bản đồ
    # phải dựng từ tia tổng hợp trên cùng luồng, bỏ lô trước khi đổi đích.
    collect(40)
    assert panel.fsd.live_scans()[0]
    start = rig.truth
    goal = Pose(*start.to_world(.45, side*.65), start.yaw-side*math.pi/2)
    slot = ParkingSlot(*goal.to_world(.10, 0.), goal.yaw, .46, .44)
    boxes = [Obstacle(f"hộp {x}", *start.to_world(x, side*.55), .20, .15, slot.yaw)
             for x in (.155, .745)]
    rig.scanner.scenario = replace(rig.scanner.scenario, obstacles=boxes)
    bar = panel.fsd.drive_bar
    new_goal = panel.plan_action if side > 0 else bar.btn_plan
    assert new_goal.text() == "Đích mới" and new_goal.isEnabled()
    new_goal.click()
    assert panel.session.state == SessionState.EDITING and panel.session.trajectory is None
    assert panel.slot_picker.active_real_map() is None and panel.session.route_intent is None
    assert not panel.follow_action.isEnabled() and not bar.btn_run.isEnabled()
    assert not panel.fsd.live_scans()[0]
    cutoff = rig.clock()
    collect(55)
    fresh = panel.slot_picker.active_real_map()
    assert fresh is not None and fresh is not old_map, panel.slot_picker.map_error
    from autopark.lidar.recording import read_recording
    assert len(fresh.sources) == 1 and read_recording(fresh.sources[0]).t[0] > cutoff
    assert panel.tracking.map is fresh and not bar.bridge.snapshot().goal_source
    bar.refresh(force=True)
    if side > 0:
        item = panel.goal_item
        assert item.begin_gesture()
        item.set_pose(Pose(*fresh.start.to_world(.45, .65), fresh.start.yaw-math.pi/2))
        item.finish_gesture()
    else:
        panel.fsd.schematic.on_goal_selected(.45, -.65, math.pi/2)
    assert bar.bridge.snapshot().goal_source == "manual"
    new_goal.click()
    wait_plan(panel, QApplication.instance())
    assert panel.session.state == SessionState.READY, panel.session.plan_result
    assert panel.session.planner_params.steering_gain == json.loads(saved)["steering_gain"]
    assert rig.io.stats.commands_sent == sent and rig.fw.state == State.DISARMED
    assert not confirm.called and not conn.autopark_active
    panel._refresh_status()
    bar.refresh(force=True)
    follow = panel.follow_action if side > 0 else bar.btn_run
    assert follow.isEnabled()
    assert "bảng đã đo" in follow.toolTip()
    follow.click()
    assert panel.session.state == SessionState.RUNNING, warning.call_args
    confirm.assert_not_called()
    assert panel.session.run_link.io is rig.io and rig.io.session_id == session_id

    def check():
        assert pose_ok(panel.session.cfg, rig.truth, boxes, rig.scanner.scenario.bounds)

    drive_ticks(2100, 2, check=check)
    panel._on_tick()
    assert panel.session.state == SessionState.COMPLETED, panel.session.stop_reason
    assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
    assert not conn.autopark_active and rig.io.connected and rig.io.session_id == session_id
    assert inside_bay(rig.truth, slot, panel.session.cfg)
    error, yaw = rig.truth.distance_to(goal), abs(rig.truth.heading_error_to(goal))
    assert error <= panel.session.scenario.goal.tolerance_xy and yaw <= panel.session.scenario.goal.tolerance_yaw
    request.node.user_properties.extend([("parking_error_cm", round(error*100, 2)),
                                        ("parking_yaw_deg", round(math.degrees(yaw), 2)),
                                        ("gain", json.loads(saved)["steering_gain"]),
                                        ("profile_points", len(json.loads(saved)["points"]))])
    assert len(workers) == 2
    workers[-1].join(3)
    assert not workers[-1].is_alive() and profile.read_bytes() == saved
    path, = set(root.glob("*.json")) - old_logs
    report = json.loads(path.read_text(encoding="utf8"))
    assert report["profile_loaded"] and not report["calibration_course"]
    assert report["leg_directions"] == [1, -1] and report["neutral_confirmed"]
    assert report["end_stop_seq"] is not None and report["disarm_ack"]
    assert report["disarm_evidence"]["telemetry_t"] > report["disarm_evidence"]["ack_t"]
    assert any(r["profile_trim"] for r in report["control_trace"])
    warning.assert_not_called()
