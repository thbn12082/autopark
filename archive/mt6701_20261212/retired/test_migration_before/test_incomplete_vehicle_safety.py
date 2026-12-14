"""Kiểm hồi quy của xe đang thiếu ToF trước/sau, trên đường byte mô phỏng qua Wi-Fi.

Không dùng cổng thật, không ARM ESP32. Số liệu của bài thử là thời gian/quãng đường mô phỏng, không phải nghiệm thu xe.
ToF v1 chỉ báo một cờ hợp lệ: None có thể là ngoài tầm hoặc lỗi cảm biến. Chốt hồ sơ thật phải chặn khi đã biết
thiếu; mô phỏng không suy diễn None thành làn đường trống và vẫn kiểm độc lập nguồn tư thế + phản hồi + liên lạc.
"""
from dataclasses import replace
import json

import pytest

from autopark.application import sensor_monitor
from autopark.application.session import Session, SessionError, SessionState
from autopark.application.vehicle_link import DriveMode, LinkParams, NoPoseSource, SimTruthPose, VehicleLink, VehicleLinkError
from autopark.domain.types import ParkingGoal, Pose, VehicleState
from autopark.safety.fault_injection import FreezablePoseSource, PoseFault
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.protocol import Action, State
from autopark.transport.vehicle_io import (SIM_FIRMWARE_DEFAULT, SimIOConfig, SimLinkConfig, SimSensorConfig, SimVehicleIO)
from tests.conftest import PROJECT_ROOT
from tests.test_session_vehicle import advance_until, record_commands, record_requests, run_until_done


def setup_run(scenario, direction=1, *, start=True, health=False):
    """Kích thước và giới hạn đã ghi của MN300; cơ cấu, trễ, nhiễu là giả định kiểm phần mềm."""
    cfg = load_vehicle_config(PROJECT_ROOT / "configs" / "vehicle_measured.json")
    scenario.obstacles = []
    scenario.start = Pose(1.25, 1.0, 0.0)
    scenario.goal = ParkingGoal(Pose(1.25 + direction * 0.45, 1.0, 0.0))
    session = Session(scenario, cfg)
    assert session.plan_sync().ok
    fw = replace(SIM_FIRMWARE_DEFAULT, boot_hold_ms=200, max_steer_mrad=450, fw_minor=int(health),
                 max_accel_mm_s2=1500, max_decel_mm_s2=1500, stop_decel_mm_s2=1500)
    sim = SimIOConfig(firmware=fw, link=SimLinkConfig(host_to_device_latency_ms=15, device_to_host_latency_ms=15,
                                                     jitter_ms=20, stall_probability=0.01, stall_ms=100),
                      sensors=SimSensorConfig(speed_noise_std_mps=0.0, steer_noise_std_rad=0.0), seed=17)
    io = SimVehicleIO(cfg, sim, start=VehicleState(scenario.start, 0.0, 0.0, 0.0))
    io.tof_model = lambda truth: (None, None, 0.18, 0.22)
    if health:
        io.tof_health_model = lambda truth: (True, True, True, True)
    pose = FreezablePoseSource(SimTruthPose(io), clock=io.now)
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=pose, params=LinkParams.for_pi(0.25))
    session.set_vehicle_link(link)
    if start:
        session.start_run()
    return session, io, link, pose


def restore_during_stop(session, io, link, restore, initial_events=0):
    """Hồi phục đầu vào ngay lúc laptop đã quyết định dừng, rồi đợi xác nhận đứng yên."""
    for _ in range(100):
        session.advance(0.02)
        if len(session.safety_events) > initial_events:
            break
    assert len(session.safety_events) > initial_events, "không phát hiện lỗi trong 2 s mô phỏng"
    first_stop = session.safety_events[initial_events]
    assert session.state != SessionState.RUNNING
    n = len(link.command_rows)
    restore()
    run_until_done(session, step=0.05)
    assert session.state in (SessionState.STOPPED, SessionState.FAULT)
    assert session.report is not None and not session.report.completed and not session.report.collided
    assert session.path_invalidated
    assert not any(r["kind"] == "TRACK" and r["sent"] for r in link.command_rows[n:])
    return first_stop


@pytest.mark.parametrize("direction", [1, -1], ids=["forward", "reverse"])
@pytest.mark.parametrize("fault", ["wifi", "pose", "speed"])
def test_incomplete_tof_setup_does_not_bypass_independent_stops_or_auto_restart(scenario, direction, fault):
    session, io, link, pose = setup_run(scenario, direction)
    received = record_commands(io)
    requests = record_requests(io)
    try:
        advance_until(session, lambda: abs(io.truth.speed) > 0.08, step=0.02)
        assert session.state == SessionState.RUNNING
        assert io.latest().tof_m[:2] == (None, None)
        assert io.latest().tof_m[2:] == (0.18, 0.22)
        assert io.truth.speed * direction > 0.08
        t_cut, p_cut = session.world.time, io.truth.pose
        # ToF vẫn khuyết ở cả ba phép thử: lỗi khác phải buộc dừng bất kể hai cạnh còn đo được.
        if fault == "wifi":
            io.set_link(False)
            restore = lambda: io.set_link(True)
            expected = {"STALE_TELEMETRY", "TELEMETRY_STALE", "LINK_ERROR"}
            detect_limit = 0.39  # tuổi tối đa 0,30 s + trễ bước mô phỏng
        elif fault == "pose":
            pose.stop(PoseFault.SILENT, t_session=link.session_time_now())
            restore = pose.resume
            expected = {"STALE_POSE"}
            detect_limit = 0.06
        else:
            original_sensors = io.config.sensors
            io.config = replace(io.config, sensors=replace(original_sensors, speed_available=False))

            def restore():
                io.config = replace(io.config, sensors=original_sensors)

            expected = {"NO_MEASURED_STATE"}
            detect_limit = 0.24  # telemetry mới tới sau chu kỳ + rung trễ/nghẽn Wi-Fi đã định
        stop = restore_during_stop(session, io, link, restore)
        assert stop.code in expected
        delay = stop.stamp.t - t_cut
        assert 0 <= delay <= detect_limit
        displacement = io.truth.pose.distance_to(p_cut)
        assert displacement <= 0.22
        assert abs(io.truth.speed) <= 1e-3
        # Hồi phục cả laptop lẫn bo rồi tiếp tục bơm thời gian: không tự bật chạy lại.
        enabled_before = sum(c[1] for c in received)
        parked = io.truth.pose
        state = session.state
        for _ in range(50):
            io.advance(0.02)
            session.advance(0.02)
        assert session.state == state and io.truth.pose == parked and io.truth.speed == 0.0
        assert sum(c[1] for c in received) == enabled_before
        assert Action.ARM not in requests and io.firmware.state is State.DISARMED
        with pytest.raises(SessionError, match="Chưa có đường"):
            session.start_run()
        print(f"{fault}/{direction:+}: event={stop.code} detect={delay:.3f}s displacement={displacement:.3f}m final={state.name}")
    finally:
        session.close()


@pytest.mark.parametrize("direction", [1, -1], ids=["forward", "reverse"])
def test_low_obstacle_stop_stays_latched_when_next_tof_measurement_is_lost(scenario, direction):
    session, io, link, _ = setup_run(scenario, direction)
    try:
        advance_until(session, lambda: abs(io.truth.speed) > 0.08, step=0.02)
        assert session.state == SessionState.RUNNING
        body = session.cfg.wheelbase + session.cfg.front_overhang if direction > 0 else -session.cfg.rear_overhang
        wall = io.truth.pose.x + body + direction * 0.24

        def sense(truth):
            d = direction * (wall - truth.pose.x - body)
            return (d, None, 0.18, 0.22) if direction > 0 else (None, d, 0.18, 0.22)

        missing = io.tof_model
        io.tof_model = sense
        stop = restore_during_stop(session, io, link, lambda: setattr(io, "tof_model", missing))
        assert stop.code == "TOF_OBSTACLE"
        clearance = direction * (wall - io.truth.pose.x - body)
        assert clearance > 0.0 and io.truth.speed == 0.0
        assert session.state == SessionState.STOPPED and io.firmware.state is State.DISARMED
        print(f"tof/{direction:+}: clearance={clearance:.3f}m final={session.state.name}")
    finally:
        session.close()


def test_real_pi_gate_refuses_missing_front_rear_before_transport_even_if_pose_available(tmp_path, monkeypatch):
    # Không phụ thuộc hồ sơ lắp đặt đang thay đổi. Dùng hồ sơ giả: mọi cảm biến khác đã sẵn sàng, còn trước/sau thiếu.
    path = tmp_path / "sensors.json"
    not_ready = {"tof_front", "tof_rear"}
    path.write_text(json.dumps({"schema_version": 1, "sensors": {k: {"ready": k not in not_ready, "reason": "test"}
                                                                   for k in sensor_monitor.SENSOR_KEYS}}), encoding="utf-8")
    real_blockers = sensor_monitor.readiness_blockers
    monkeypatch.setattr(sensor_monitor, "readiness_blockers", lambda: real_blockers(path))
    source = NoPoseSource()
    source.available = True  # Chỉ kiểm chốt cảm biến; coi chốt nguồn tư thế đã qua.
    link = VehicleLink.pi_bridge(DriveMode.VEHICLE_IO, "192.0.2.7", pose_source=source)
    try:
        with pytest.raises(VehicleLinkError, match="VL53L1X trước.*VL53L1X giữa đuôi"):
            link.begin_run(None, None, 0.02)
        assert link.io.transport is None and link.io.stats.frames_sent == 0 and link.io.stats.commands_sent == 0
        assert link.start_refusals[-1]["code"] == "START_SENSORS_UNVERIFIED"
    finally:
        link.close()


def test_noisy_signed_encoder_samples_cannot_cancel_into_standstill(scenario, monkeypatch):
    session, io, link, _ = setup_run(scenario, start=False)
    requests = record_requests(io)
    original = link._new_telemetry

    def noisy(after, count):
        frames = original(after, count)
        if count == link.params.start_samples:
            assert count == 3
            return [replace(t, speed_mps=v) for t, v in zip(frames, (0.12, -0.12, 0.0))]
        return frames

    monkeypatch.setattr(link, "_new_telemetry", noisy)
    try:
        with pytest.raises(SessionError, match="tốc độ chưa ổn định"):
            session.start_run()
        assert Action.ARM not in requests and io.stats.commands_sent == 0
        assert io.firmware.state is State.DISARMED and session.state == SessionState.READY
    finally:
        session.close()


@pytest.mark.parametrize("direction", [1, -1], ids=["forward", "reverse"])
def test_fw_1_1_health_distinguishes_out_of_range_then_true_sensor_loss(scenario, direction):
    session, io, link, _ = setup_run(scenario, direction, health=True)
    received = record_commands(io)
    try:
        advance_until(session, lambda: abs(io.truth.speed) > 0.08, step=0.02)
        # Out-of-range is still unknown distance, but the independent health indicates a working sensor.
        assert io.latest().tof_m[:2] == (None, None)
        assert io.latest().tof_healthy == (True, True, True, True)
        assert session.state == SessionState.RUNNING
        old = io.tof_health_model
        t_cut = session.world.time
        io.tof_health_model = lambda truth: ((False, True, True, True) if direction > 0 else (True, False, True, True))
        stop = restore_during_stop(session, io, link, lambda: setattr(io, "tof_health_model", old))
        assert stop.code == "TOF_SENSOR_LOST"
        assert ("trước" if direction > 0 else "sau") in stop.message
        assert stop.stamp.t - t_cut <= 0.24
        parked = io.truth.pose
        count = sum(c[1] for c in received)
        io.advance(1.0)
        session.advance(1.0)
        assert io.truth.pose == parked and sum(c[1] for c in received) == count
        assert session.state == SessionState.STOPPED and io.firmware.state == State.DISARMED
        assert io.latest().tof_healthy == (True, True, True, True)
        print(f"tof_health/{direction:+}: detect={stop.stamp.t-t_cut:.3f}s no-auto-restart")
    finally:
        session.close()


def test_fw_1_1_refuses_start_when_health_is_bad_even_with_range_bits(scenario):
    session, io, link, _ = setup_run(scenario, start=False, health=True)
    requests = record_requests(io)
    io.tof_health_model = lambda _: (False, True, True, True)
    io.tof_model = lambda _: (0.18, 0.18, 0.18, 0.18)
    try:
        with pytest.raises(SessionError, match="VL53L1X không khỏe"):
            session.start_run()
        assert io.latest().tof_m[0] is None  # unhealthy range bit is masked at wire generation
        assert Action.ARM not in requests and io.stats.commands_sent == 0
    finally:
        session.close()


def test_health_stop_survives_export_and_replay(scenario, tmp_path, monkeypatch):
    from autopark.storage import run_store
    monkeypatch.setattr(run_store, "environment", lambda: {"test": True})
    session, io, link, _ = setup_run(scenario, health=True)
    replayed = None
    try:
        advance_until(session, lambda: abs(io.truth.speed) > 0.08, step=0.02)
        io.tof_health_model = lambda _: (False, True, True, True)
        run_until_done(session, step=0.05)
        assert session.safety_events[0].code == "TOF_SENSOR_LOST"
        bundle = run_store.export_run(session, tmp_path / "tof_health")
        replayed, report = run_store.replay_vehicle_run(bundle)
        assert report.ok, "\n".join(report.lines())
        assert replayed.state == SessionState.STOPPED and replayed.safety_events[0].code == "TOF_SENSOR_LOST"
    finally:
        session.close()
        if replayed is not None:
            replayed.close()


def test_old_firmware_health_unknown_cannot_arm_even_with_ready_profile(scenario, cfg, monkeypatch):
    # SerialVehicleIO uses a purely in-memory FirmwareSerialLoopback, not a device.
    from autopark.transport.firmware_model import FirmwareModel
    from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
    from autopark.transport.vehicle_io import SerialVehicleIO
    from tests.test_session_vehicle import FAST_FW, FixedPose, still_inputs, straight_session
    session = straight_session(scenario, cfg)
    clock = ManualClock()
    simulated_board = FirmwareModel(FAST_FW, boot_id=0xB007)
    wire = FirmwareSerialLoopback(simulated_board, clock, inputs=still_inputs)
    io = SerialVehicleIO(wire, clock=clock)
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=FixedPose(io, scenario.start),
                       sensor_readiness_required=True)
    monkeypatch.setattr(sensor_monitor, "readiness_blockers", lambda: [])
    session.set_vehicle_link(link)
    try:
        with pytest.raises(SessionError, match="health ToF"):
            session.start_run()
        assert io.latest().tof_healthy is None and io.stats.commands_sent == 0
        assert simulated_board.state == State.DISARMED
    finally:
        session.close()


@pytest.mark.parametrize("minor,reason", [(2, "chỉ đo"), (3, "chỉ đo"),
                                        (5, "thử ga thấp"), (6, "thử ga thấp/ngưỡng"), (7, "thử ga thấp/ngưỡng/trace")])
def test_mt_profile_mismatch_or_sensor_only_never_arms(scenario, cfg, monkeypatch, minor, reason):
    # Loopback in RAM only: pretend physical profile is ready, but never grant the wrong source or sensor-only fw.
    from autopark.transport.firmware_model import FirmwareModel
    from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
    from autopark.transport.vehicle_io import SerialVehicleIO, SPEED_SOURCE_MT6701
    from tests.test_session_vehicle import FAST_FW, FixedPose, still_inputs, straight_session
    session = straight_session(scenario, cfg)
    clock = ManualClock()
    board = FirmwareModel(replace(FAST_FW, fw_minor=minor), boot_id=0xB007)
    wire = FirmwareSerialLoopback(board, clock, inputs=still_inputs)
    io = SerialVehicleIO(wire, clock=clock)
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=FixedPose(io, scenario.start),
                       sensor_readiness_required=True)
    monkeypatch.setattr(sensor_monitor, "readiness_blockers", lambda: [])
    monkeypatch.setattr(sensor_monitor, "configured_speed_source", lambda: SPEED_SOURCE_MT6701)
    session.set_vehicle_link(link)
    try:
        with pytest.raises(SessionError, match=reason):
            session.start_run()
        from autopark.transport import protocol as P
        messages = [msg for data in wire.written for msg in P.FrameParser().feed(data)]
        assert not any(isinstance(msg, P.Request) and msg.action == P.Action.ARM for msg in messages)
        assert io.stats.commands_sent == 0 and board.state is State.DISARMED
    finally:
        session.close()
