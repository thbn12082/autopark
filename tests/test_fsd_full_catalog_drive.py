"""Danh mục Đỗ xe qua hai tab FSD, bản quét tổng hợp và giao thức bo 1.13."""
from dataclasses import replace
from functools import partial
import json
import math
import os
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QMessageBox

from autopark.application import fsd_live
from autopark.application.c1_cases import head_in_case
from autopark.application.scenario_catalog import entries
from autopark.application.session import SessionState
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Obstacle, ParkingSlot, Pose, wrap_angle
from autopark.evaluation.classroom_layout import classroom_scene
from autopark.evaluation.collision_oracle import pose_ok
from autopark.evaluation.parking_rehearsal import inside_bay
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.rig.remote_view_link import RemoteSensorLink
from autopark.transport.protocol import State
from autopark.ui.car_connection import CarConnection
from tests.test_fsd_c1_drive import Rig, CFG
from tests.test_fsd_drive import wait_plan
from tests.test_fsd_goal_sync import observer


catalog = entries()
perpendicular = next(e for e in catalog if e.key == "demo_vuong_goc")


def _make_rig():
    load = os.environ.get("AUTOPARK_TEST_C1_LOAD", "normal")
    if load == "heavy":
        from tests.test_reverse_load_1039 import EarlyLoadRig
        return EarlyLoadRig(.12)
    assert load == "normal"
    return Rig(breakaway=126)


@pytest.fixture(scope="module")
def common_profile():
    from tests.drive_calibration_fixture import measured_on_rig
    # Mỗi cấu hình xe chỉ đo một lần trước khi chạy toàn bộ bài của cấu hình đó.
    rig = _make_rig()
    return measured_on_rig(rig=rig, compact=rig.turn_drag_mps > 0.)


@pytest.mark.parametrize("entry", [*catalog, head_in_case(perpendicular)], ids=lambda e: e.key)
def test_fsd_catalog_fitted(observer, tmp_path, monkeypatch, entry, request, common_profile):
    _exercise_catalog(observer, tmp_path, monkeypatch, entry, request, common_profile)


@pytest.mark.parametrize("entry", [*catalog, head_in_case(perpendicular)], ids=lambda e: e.key)
def test_fsd_catalog_on_board(observer, tmp_path, monkeypatch, entry, request):
    _exercise_catalog(observer, tmp_path, monkeypatch, entry, request, None)


@pytest.mark.parametrize("direction", [1, -1], ids=["dau_xe", "duoi_xe"])
def test_drag_perpendicular_in_fsd(observer, tmp_path, monkeypatch, request, common_profile, direction):
    # Cùng khe giữa xe 2 và xe 3 của sa bàn gốc. Chỉ gửi tọa độ và hướng
    # như khi nhả chuột trong FSD 3D, bấm đi từ FSD 2D.
    monkeypatch.setenv("AUTOPARK_TEST_C1_LAYOUT", "original")
    target = Pose(.34, -.71 + direction*.10, -direction*math.pi/2)
    bay = ParkingSlot(1.06, 1.26, math.pi/2, .354, .22)
    _exercise_catalog(observer, tmp_path, monkeypatch, perpendicular, request, common_profile,
                      manual=(target, bay, direction))


@pytest.mark.parametrize("mode", ["forward", "reverse", "parallel"])
def test_drag_two_boxes_in_fsd(observer, tmp_path, monkeypatch, request, common_profile, mode):
    from autopark.storage.vehicle_trial import load_demo_bays
    entry = {"forward": head_in_case(perpendicular), "reverse": perpendicular,
             "parallel": next(e for e in catalog if e.key == "demo_song_song")}[mode]
    monkeypatch.setenv("AUTOPARK_TEST_C1_LAYOUT", "classroom")
    b = load_demo_bays()[mode]
    origin = load_lidar_pose_config().mount.vehicle_pose(Pose(0, 0, 0))
    goal = Pose(b.center_x_m - (CFG.length/2 - CFG.rear_overhang), b.center_y_m, 0.)
    bay = ParkingSlot(*origin.to_world(b.center_x_m, b.center_y_m), origin.yaw, b.length_m, b.width_m)
    # Đích tự do song song cho phép tiến chỉnh sau khi lùi vào. Với xe
    # có đủ đáp ứng lái, vẫn yêu cầu chỉ lùi như trước.
    finish = 1 if mode == "forward" else -1
    if mode == "parallel" and os.environ.get("AUTOPARK_TEST_C1_LOAD") == "heavy":
        finish = 1
    _exercise_catalog(observer, tmp_path, monkeypatch, entry, request, common_profile,
                      manual=(goal, bay, finish))


@pytest.mark.parametrize("side", [1, -1], ids=["left_90", "right_90"])
def test_drag_reverse_ninety_two_boxes(observer, tmp_path, monkeypatch, request, common_profile, side):
    # Tâm trục sau đích như lượt 12 giờ. Xếp hai hộp dọc trục ô.
    # Tọa độ hộp chỉ đưa cho bộ phát tia và bộ chấm độc lập.
    monkeypatch.setenv("AUTOPARK_TEST_C1_LAYOUT", "classroom")
    b = load_lidar_pose_config()
    world = classroom_scene(perpendicular, perpendicular.build().scenario, b)
    start = world.start
    target = Pose(.45, side*.65, -side*math.pi/2)
    cx, cy = target.to_world(CFG.length/2 - CFG.rear_overhang, 0.)
    bay = ParkingSlot(*start.to_world(cx, cy), start.yaw + target.yaw, .46, .44)
    boxes = [Obstacle(f"hop_{i}", *start.to_world(cx+i*(bay.width+.15)/2, cy),
                      .20, .15, bay.yaw) for i in (-1, 1)]
    _exercise_catalog(observer, tmp_path, monkeypatch, perpendicular, request, common_profile,
                      manual=(target, bay, -1), floor=replace(world, obstacles=boxes))


@pytest.fixture(scope="module")
def loaded_profile(request):
    if os.environ.get("AUTOPARK_TEST_C1_LOAD") == "heavy":
        return request.getfixturevalue("common_profile")
    from tests.drive_calibration_fixture import measured_on_rig
    from tests.test_reverse_load_1039 import EarlyLoadRig
    return measured_on_rig(rig=EarlyLoadRig(.12), compact=True)


@pytest.mark.parametrize("entry", [e for e in catalog if e.key.startswith(
    ("maneuver_turn_", "maneuver_columns_", "maneuver_correction_"))], ids=lambda e: e.key)
def test_same_target_with_free_gears(observer, tmp_path, monkeypatch, request, entry, loaded_profile):
    # Đặt đúng đích của bài tập bằng thao tác kéo. Không truyền tên bài
    # hoặc số lần đổi chiều cho FSD. Vẫn chấm theo dung sai của đề gốc.
    monkeypatch.setenv("AUTOPARK_TEST_C1_LAYOUT", "classroom")
    monkeypatch.setenv("AUTOPARK_TEST_C1_LOAD", "heavy")
    scene = entry.build().scenario
    x, y = scene.start.to_body(scene.goal.pose.x, scene.goal.pose.y)
    target = Pose(x, y, scene.start.heading_error_to(scene.goal.pose))
    start = load_lidar_pose_config().mount.vehicle_pose(Pose(0., 0., 0.))
    centre = target.to_world(CFG.length/2 - CFG.rear_overhang, 0.)
    bay = ParkingSlot(*start.to_world(*centre), start.yaw + target.yaw, .39, .25)
    _exercise_catalog(observer, tmp_path, monkeypatch, entry, request, loaded_profile,
                      manual=(target, bay, 1 if x > 0 else -1), reference=scene.goal)


def _exercise_catalog(observer, tmp_path, monkeypatch, entry, request, profile, *,
                      manual=None, floor=None, reference=None):
    from autopark.storage import drive_profile
    # Không để bộ thử đọc bảng trên xe thật hoặc thay đổi bảng theo tên bài.
    monkeypatch.setattr(drive_profile, "load_profile", lambda *_: profile)
    app, parent = observer
    panel, fsd = parent.fsd_2d, parent.fsd_beta
    original = entry.build().scenario
    layout = os.environ.get("AUTOPARK_TEST_C1_LAYOUT", "classroom")
    assert layout in ("classroom", "original", "original_survey", "original_survey_tracked")
    world = floor or (original if layout.startswith("original")
                      else classroom_scene(entry, original, load_lidar_pose_config()))
    request.node.user_properties.append(("layout", layout))
    demo_modes = {"c1_head_in": "head_in", "demo_vuong_goc": "reverse_in", "demo_song_song": "parallel"}
    logged_mode = demo_modes.get(entry.key) if layout == "classroom" and manual is None else None
    log_workers = []
    if logged_mode:
        from autopark.storage import vehicle_trial
        save_trial = vehicle_trial.save_trial

        def save(*args):
            worker = save_trial(*args)
            log_workers.append(worker)
            return worker

        monkeypatch.setattr(vehicle_trial, "save_trial", save)
        panel.trial_directory = tmp_path / "thu_xe"
    rig = _make_rig()
    request.node.user_properties.append(("turn_drag_mps", rig.turn_drag_mps))
    rig.truth, rig.scanner.scenario = world.start, world
    conn = CarConnection(auto_tick=False, clock=rig.clock)
    remote = RemoteSensorLink("loopback")
    conn.io, conn.mode, conn.target = rig.io, "pi", "loopback"
    panel.tracking.clock = fsd.clock = rig.clock
    monkeypatch.setattr(panel, "_shared_car_connection", conn)
    monkeypatch.setattr(fsd_live, "build_fsd_source", partial(fsd_live.build_fsd_source, threaded=False))
    imu_enabled = os.environ.get("AUTOPARK_TEST_C1_IMU", "1") != "0"
    if not imu_enabled:
        borrow = fsd_live.borrow_fsd_link

        def without_imu(*args):
            link = borrow(*args)
            link.params = replace(link.params, predict_with_gyro=False)
            return link

        monkeypatch.setattr(fsd_live, "borrow_fsd_link", without_imu)
    warning, confirm = Mock(), Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    monkeypatch.setattr(QMessageBox, "question", confirm)
    fsd.drive_bar.record_root = tmp_path
    panel.accept_pi_stream(conn.target, (id(remote), 0), partial(remote.subscribe_fsd, 0, 0))

    from autopark.lidar.scan_odometry import ScanOdometry
    survey_odometry = (ScanOdometry(load_lidar_pose_config().odometry)
                       if layout == "original_survey_tracked" else None)
    survey_poses = {}

    def scan():
        now = rig.clock()
        angles, ranges = rig.scanner.scan(rig.truth)
        frame = LidarScan(SourceStamp("pi_lidar", now, frame_id="lidar"), tuple(angles), tuple(ranges))
        stamp = round(now*1e9)
        remote._publish_fsd(frame, 0, stamp, stamp)
        if panel.tracking.source is not None:
            panel.tracking.source.pump()
        odo = survey_odometry.update(angles, ranges, now) if survey_odometry is not None else None
        if odo and odo.status == "OK":
            survey_poses[now] = odo.pose
        fsd.submit(frame, odo.pose if odo and odo.status == "OK" else None, 0, received_at=now)
        panel.receive_scan(frame, fresh=True, allow_auto_map=True)

    def settle():
        # C1 ở 10 Hz cần 5,4 giây dựng bản đồ, sau đó cần thêm
        # các vòng độc lập để xác nhận đứng yên trước khi chạy.
        for _ in range(75):
            rig.port.advance(100)
            conn.tick()
            scan()
            if panel.slot_picker.busy:
                assert panel.slot_picker.wait(30)
    try:
        if layout.startswith("original_survey"):
            # Hai chỗ đứng để quét tay trước START. Chỉ bộ phát tia thấy tọa độ này.
            # Trở lại xuất phát để chốt bản đồ, không cung cấp tư thế thật cho bộ ghép.
            b = world.bounds
            poses = [Pose(b.xmin + x*b.width, b.ymin + y*b.height, yaw)
                     for x, y, yaw in ((.35, .30, .25), (.65, .70, -.25), (.5, .5, 0))]
            views = [p for p in poses if pose_ok(CFG, p, world.obstacles, world.bounds, margin=.01)][:2]
            if survey_odometry is not None:
                # Chỉ đi qua chỗ đủ rộng để đẩy mô hình từ góc khảo sát về mốc xuất phát.
                def transfer(a, b):
                    n = max(2, math.ceil(a.distance_to(b) / .02),
                            math.ceil(abs(a.heading_error_to(b)) / math.radians(3)))
                    return [Pose(a.x + (b.x-a.x)*i/n, a.y + (b.y-a.y)*i/n,
                                 a.yaw + a.heading_error_to(b)*i/n) for i in range(1,n+1)]
                views = [v for v in poses if all(pose_ok(CFG, p, world.obstacles, world.bounds)
                         for p in [v, *transfer(v, world.start)])][:1]
            assert views
            rig.truth = views[0]
            settle()
            for index, point in enumerate([*views[1:], world.start], start=2):
                if survey_odometry is not None:
                    for pose in transfer(rig.truth, point):
                        rig.truth = pose
                        rig.port.advance(100)
                        conn.tick()
                        scan()
                rig.truth = point
                if profile is None:
                    assert panel.select_c1_case("c1_add_view")
                else:
                    action, = [a for a in fsd.drive_bar.status.actions()
                               if a.shortcut().toString() == "Ctrl+Shift+R"]
                    action.trigger()
                    assert panel._survey and not conn.autopark_active and not confirm.called
                settle()
                joined = panel.slot_picker.active_real_map()
                assert joined is not None, panel.slot_picker.map_error
                assert len(joined.sources) == index
                if survey_odometry is not None:
                    from autopark.lidar.recording import read_recording
                    latest_record = read_recording(joined.sources[0])
                    previous_record = read_recording(joined.sources[1])
                    assert latest_record.t[0] > previous_record.t[-1]
                    latest = latest_record.meta["fsd_survey"]
                    previous = previous_record.meta["fsd_survey"]
                    assert latest["frame"] == previous["frame"]
                    assert latest["sensor_pose"] == pytest.approx(survey_poses[latest_record.t[-1]])
                    assert math.dist(latest["sensor_pose"][:2], previous["sensor_pose"][:2]) > .05
        else:
            settle()
        real = panel.slot_picker.active_real_map()
        assert real is not None
        if manual is None:
            # Kịch bản là đầu vào của bộ kiểm thử, không có danh sách bài trên xe.
            assert panel.select_c1_case(entry.key)
            assert fsd.drive_bar.bridge.service.case_key == entry.key
        else:
            manual_goal, bay, last_direction = manual
            # Kiểm thử tắt bộ hẹn giờ Qt, cần vẽ bản đồ mới trước khi kéo.
            fsd.drive_bar.refresh(force=True)
            fsd.schematic.on_goal_selected(manual_goal.x, manual_goal.y, manual_goal.yaw)
            assert not fsd.drive_bar.bridge.service.case_key
            assert panel.session.goal_slot is None and panel.session.route_intent is None
            assert fsd.drive_bar.bridge.snapshot().goal_source == "manual"
            target = panel.session.scenario.goal.pose
            assert real.start.to_body(target.x, target.y) == pytest.approx((manual_goal.x, manual_goal.y))
            assert real.start.heading_error_to(target) == pytest.approx(manual_goal.yaw)
        snap = fsd.drive_bar.bridge.snapshot()
        assert rig.fw.state == State.DISARMED and not conn.autopark_active
        if entry.key == "park_invalid_start" or "refuse_" in entry.key:
            assert not snap.can_plan and not snap.can_run and "Từ chối" in snap.label
            assert max(map(abs, rig.efforts)) == 0 and not confirm.called
            request.node.user_properties.append(("outcome", "REFUSED"))
            return
        request.node.user_properties.append(("selection", snap.label))
        assert snap.can_plan, snap.label
        fsd.drive_bar.refresh(force=True)
        plan_button = panel.plan_action if profile is None else fsd.drive_bar.btn_plan
        assert plan_button.isEnabled()
        plan_button.click()
        wait_plan(panel, app)
        panel._refresh_status()
        fsd.drive_bar.refresh(force=True)
        request.node.user_properties.append(("plan", str(panel.session.plan_result.status) if panel.session.plan_result else panel.session.state.value))
        assert panel.session.state == SessionState.READY, panel.session.plan_result
        start_button = fsd.drive_bar.btn_run if profile is None else panel.follow_action
        assert start_button.isEnabled()
        start_button.click()
        assert panel.session.state == SessionState.RUNNING, warning.call_args
        assert conn.autopark_active and not confirm.called
        directions = []
        for tick in range(1800):
            rig.port.advance(20)
            assert pose_ok(CFG, rig.truth, world.obstacles, world.bounds)
            if abs(rig.velocity) > .01:
                sign = 1 if rig.velocity > 0 else -1
                if not directions or sign != directions[-1]:
                    directions.append(sign)
            if tick % 5 == 0:
                scan()
            panel.session.advance(.02)
            if not panel.session.simulating:
                break
        panel._on_tick()
        dx, dy = world.start.to_body(rig.truth.x, rig.truth.y)
        truth = Pose(*real.start.to_world(dx, dy), wrap_angle(real.start.yaw+rig.truth.yaw-world.start.yaw))
        goal = panel.session.scenario.goal
        xy = truth.distance_to(goal.pose)
        yaw = abs(truth.heading_error_to(goal.pose))
        outcome = panel.session.state.value
        link = panel.session.run_link
        assert link.drive_profile is profile
        if profile is not None:
            request.node.user_properties.append(("steering_gain", profile.steering_gain))
            assert panel.session.planner_params.steering_gain == profile.steering_gain
            assert panel.session.tracker.steering_gain == profile.steering_gain
        request.node.user_properties.append(("calibration_hits", sum(
            row["profile_level"] is not None for row in link._control_trace)))
        changes = [row for row in link._control_trace if row["profile_trim"]]
        request.node.user_properties.append(("calibration_adjustments", len(changes)))
        assert all(abs(row["profile_trim"]) <= .020001 and
                   (row["profile_trim"] < 0 or row["validity_ms"] <= 100) for row in changes)
        if profile is None:
            assert not changes
        imu_hints = sum(row["imu_hint_deg"] != "" for row in link.pose_source.log_rows())
        request.node.user_properties.extend([("outcome",outcome), ("reason",panel.session.stop_reason),
             ("error_cm",round(100*xy,2)), ("error_deg",round(math.degrees(yaw),2)), ("legs",str(directions)),
             ("imu_pose_updates", link.imu_pose_updates), ("imu_scan_hints", imu_hints),
             ("disarm_ack", link._end_disarmed)])
        if (outcome != "COMPLETED" or xy > goal.tolerance_xy or yaw > goal.tolerance_yaw
                or rig.fw.effort_permille or rig.fw.state != State.DISARMED):
            trace = dict(commands=link.command_rows, events=link.event_rows, effort=rig.efforts,
                         source=panel.session.trajectory.source_id, assist=link.demo_assist_active,
                         segments=[(panel.session.trajectory.points[a].direction,
                                    panel.session.trajectory.points[b].s-panel.session.trajectory.points[a].s)
                                   for a,b in panel.session.trajectory.segments])
            (tmp_path / (entry.key+".json")).write_text(json.dumps(trace,default=str), encoding="utf-8")
        assert outcome == "COMPLETED", (panel.session.stop_reason, directions, xy, yaw)
        if profile is not None and (logged_mode or manual is not None):
            assert any(row["profile_level"] is not None for row in link._control_trace)
        assert xy <= goal.tolerance_xy and yaw <= goal.tolerance_yaw
        if panel.session.goal_slot:
            assert inside_bay(truth, panel.session.goal_slot, CFG)
        if manual is not None:
            # Khung chấm độc lập, không gửi cho bộ lập đường hoặc định vị.
            assert inside_bay(rig.truth, bay, CFG)
            assert directions[-1] == last_direction
            if floor is not None:
                assert directions == [1, -1]
            if entry.key == "demo_song_song":
                assert directions == ([-1, 1] if last_direction == 1 else [-1])
            if reference is not None:
                assert xy <= reference.tolerance_xy and yaw <= reference.tolerance_yaw
                assert len(directions) > 1
                if entry.key.startswith("maneuver_correction_"):
                    assert directions == [1, -1, 1]
                    path = panel.session.trajectory
                    reserve = link.throttle.launch_stop_reserve_m
                    assert min(path.points[b].s-path.points[a].s for a, b in path.segments) > reserve
                if entry.key.startswith("maneuver_columns_"):
                    # Giữ cả thứ tự đánh lái của chữ S trên chặng tiến.
                    forward = [p for p in panel.session.trajectory.points if p.direction == 1]
                    assert forward[0].steer * manual_goal.y > 0 and forward[-1].steer * manual_goal.y < 0
        planned = [panel.session.trajectory.points[a].direction for a,b in panel.session.trajectory.segments]
        assert directions == planned
        if imu_enabled and (logged_mode or manual is not None):
            assert link.imu_pose_updates > 0 and imu_hints > 0
        if manual is None and entry.key == "c1_head_in":
            assert directions[-1] == 1 and panel.session.goal_slot is not None
        assert not conn.autopark_active and panel.session.run_link._end_disarmed
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        warning.assert_not_called()
        assert panel.session.run_link.demo_assist_active
        if logged_mode:
            assert len(log_workers) == 1
            log_workers[0].join(3)
            report = json.loads(next(panel.trial_directory.glob("*.json")).read_text(encoding="utf-8"))
            assert report["case_key"] == entry.key and report["parking_mode"] == logged_mode
            assert report["transport"] == "FirmwareSerialLoopback" and not report["esp32_via_pi"]
            assert report["wheelbase_m"] == CFG.wheelbase
            assert report["steering_gain"] == getattr(profile, "steering_gain", None)
            assert report["disarm_ack"] and report["outcome"] == "COMPLETED"
            assert report["goal_slot"] and report["final_estimate"]["within_goal_and_stopped"]
    finally:
        panel.tracking.close()
        remote.close()
        panel.session.close()
        conn.io = None
        conn.shutdown()
        rig.close()
