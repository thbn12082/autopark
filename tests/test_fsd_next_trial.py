"""Chạy liên tiếp hai lượt qua FSD, C1 tổng hợp và đường byte ESP32 trên cùng một kết nối."""
from functools import partial
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QMessageBox

from autopark.application import fsd_live
from autopark.application.session import SessionState
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.rig.remote_view_link import RemoteSensorLink
from autopark.transport.protocol import Command, FrameParser, State
from autopark.ui.car_connection import CarConnection
from autopark.evaluation.collision_oracle import pose_ok
from autopark.evaluation.parking_rehearsal import inside_bay
from autopark.storage.vehicle_trial import load_demo_bays
from tests.test_classroom_demo import floor_layout
from tests.test_fsd_c1_drive import Rig, CFG
from tests.test_fsd_drive import wait_plan
from tests.test_fsd_goal_sync import observer


@pytest.mark.parametrize("pause_at_stop, selector", [
    (False, None), (True, None), (False, "C1"), (False, "demo"),
], ids=("immediate", "after_standing", "direct_3d", "demo_bay"))
def test_forward_then_reverse_with_new_live_map(observer, tmp_path, monkeypatch, request, pause_at_stop, selector):
    app, parent = observer
    panel, fsd = parent.fsd_2d, parent.fsd_beta
    rig = Rig(breakaway=126)
    conn = CarConnection(auto_tick=False, clock=rig.clock)
    remote = RemoteSensorLink("loopback")
    conn.io, conn.mode, conn.target = rig.io, "pi", "loopback"
    panel.tracking.clock = fsd.clock = rig.clock
    monkeypatch.setattr(panel, "_shared_car_connection", conn)
    monkeypatch.setattr(fsd_live, "build_fsd_source", partial(fsd_live.build_fsd_source, threaded=False))
    warning = Mock()
    confirm = Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", warning)
    monkeypatch.setattr(QMessageBox, "question", confirm)
    # Kiểm cả ứng dụng thông thường và chế độ có ghi kết quả sau khi thay pin.
    panel.trial_directory = tmp_path / "trials" if pause_at_stop else None
    fsd.drive_bar.record_root = tmp_path / "scans"
    panel.accept_pi_stream(conn.target, (id(remote), 0), partial(remote.subscribe_fsd, 0, 0))

    def scan():
        now = rig.clock()
        angles, ranges = rig.scanner.scan(rig.truth)
        frame = LidarScan(SourceStamp("pi_lidar", now, frame_id="lidar"), tuple(angles), tuple(ranges))
        remote._publish_fsd(frame, 0, round(now*1e9), round(now*1e9))
        if panel.tracking.source is not None:
            panel.tracking.source.pump()
        # Mô phỏng cả trường hợp Pi đang đưa vòng C1 lên nhưng chưa có odometry hiển thị.
        fsd.submit(frame, None, 0, received_at=now)
        panel.receive_scan(frame, fresh=True, allow_auto_map=True)

    try:
        port = conn.io.transport
        previous_map = None
        distances = []
        for reverse in (False, True):
            if selector:
                # Di chuyển xe và hai hộp khi bo đã DISARM, vẫn dùng cùng cổng và cùng luồng.
                assert rig.fw.state == State.DISARMED
                mode = "reverse" if reverse else "forward"
                bay = load_demo_bays()[mode]
                world, stall = floor_layout(mode, bay)
                rig.truth, rig.scanner.scenario = world.start, world
                key = "demo_vuong_goc" if reverse else "c1_head_in"
                if selector == "C1":
                    assert panel.select_c1_case(key)
                    assert panel._pending_case[0] == key
                else:
                    assert panel.place_demo_goal(bay)
                assert "Chờ bản đồ C1 mới" in panel.fsd_status.text()
                assert panel.session.trajectory is None and not conn.autopark_active
                confirm.assert_not_called()
            if reverse:
                cutoff = rig.clock()
                if pause_at_stop:
                    # Đủ vòng sau dừng trước khi người dùng chọn bài tiếp theo.
                    for _ in range(34):
                        rig.port.advance(100)
                        conn.tick()
                        scan()
                    paused_scans, reason = fsd.live_scans()
                    assert paused_scans and all(frame.stamp.t > cutoff for frame in paused_scans), reason
                    cutoff = rig.clock()
                if not selector:
                    panel.plan_action.click()
                assert panel.session.state == SessionState.EDITING
                assert panel.slot_picker.active_real_map() is None
                assert panel.session.trajectory is None and not conn.autopark_active
                # Đích mới luôn bỏ các vòng trước lúc bấm, kể cả khi xe đã
                # đứng yên đủ lâu vì vật cản có thể vừa được di chuyển.
                assert not fsd.live_scans()[0]
            # FSD thu thêm tới 5,4 s để thấy góc cuối cung.
            # Ở 10 Hz, 45 vòng chưa thể đạt cửa sổ này.
            for _ in range(60):
                rig.port.advance(100)
                conn.tick()
                scan()
                if panel.slot_picker.busy:
                    assert panel.slot_picker.wait(30)
                if panel.slot_picker.active_real_map() is not None:
                    break
            real = panel.slot_picker.active_real_map()
            assert real is not None and real is not previous_map
            if reverse:
                ready_scans, reason = fsd.live_scans()
                assert ready_scans and all(frame.stamp.t > cutoff for frame in ready_scans), reason
            previous_map = real
            for _ in range(16):
                rig.port.advance(100)
                conn.tick()
                scan()
            if selector:
                assert panel._pending_case is None
                if selector == "C1":
                    assert fsd.drive_bar.bridge.service.case_key == key
                else:
                    assert panel.session.scenario.goal.pose.distance_to(bay.goal(real.start, CFG)) < 1e-6
                assert panel.plan_action.isEnabled() and not panel.follow_action.isEnabled()
                panel.plan_action.click()
            else:
                assert panel.plan_straight(reverse=reverse)
            wait_plan(panel, app)
            panel._refresh_status()
            assert panel.session.state == SessionState.READY and rig.fw.state == State.DISARMED
            assert conn.io.transport is port and not conn.autopark_active
            before = rig.x
            panel.follow_action.click()
            assert panel.session.state == SessionState.RUNNING, warning.call_args
            assert conn.autopark_active
            assert panel.session.run_link.reverse_trial is (reverse and selector is None)
            effort_offset = len(rig.efforts)
            for tick in range(600):
                rig.port.advance(20)
                if selector:
                    assert pose_ok(CFG, rig.truth, world.obstacles, world.bounds)
                if tick % 5 == 0:
                    scan()
                panel.session.advance(.02)
                if not panel.session.simulating:
                    break
            assert panel.session.state == SessionState.COMPLETED, panel.session.stop_reason
            panel._on_tick()
            assert not conn.autopark_active and conn.io.connected
            assert panel.session.run_link._end_disarmed and rig.fw.state == State.DISARMED
            distance = rig.x - before
            if selector:
                assert inside_bay(rig.truth, stall, CFG)
            else:
                assert abs(distance - (-.5 if reverse else .5)) < .05
            distances.append(round(100 * distance, 2))
            if reverse:
                # Bất kể cách đặt đích, chỉ lệnh khởi hành ngắn được vượt trần bám.
                limit = 175
                assert -limit <= min(rig.efforts[effort_offset:]) < 0
                sent = {m.sequence: m for m in FrameParser().feed(b"".join(rig.port.written))
                        if isinstance(m, Command) and m.enable}
                for row in panel.session.run_link.command_rows:
                    if not row["sent"] or row["kind"] != "TRACK":
                        continue
                    packet = sent[row["seq"]]
                    if abs(packet.speed_mm_s) > 130:
                        assert -175 <= packet.speed_mm_s < -130
                        assert row["obs_speed_mps"] == 0 and "khởi hành" in row["note"]
                        assert packet.validity_ms <= 100
        confirm.assert_not_called()
        warning.assert_not_called()
        request.node.user_properties.extend(zip(("forward_cm", "reverse_cm"), distances))
    finally:
        panel.tracking.close()
        remote.close()
        panel.session.close()
        conn.io = None
        conn.shutdown()
        rig.close()
