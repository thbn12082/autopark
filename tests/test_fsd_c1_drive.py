"""Thử kín ngoại tuyến: C1 tổng hợp → Session → giao thức bo giả 1.13 → xe mô hình."""

from dataclasses import replace
from pathlib import Path
import math

import numpy as np
import pytest

from autopark.application.fsd_localization import build_fsd_source
from autopark.application.fsd_vehicle_link import FsdVehicleLink
from autopark.application.lidar_pose_source import build_sim_map
from autopark.application.lidar_real_parking import RealLidarMap, scenario_from_map
from autopark.application.session import Session, SessionError, SessionState
from autopark.application.vehicle_link import DriveMode, LinkParams, PoseSample
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Pose, Bounds, Scenario, ParkingGoal
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.lidar.synthetic import SyntheticScanner
from autopark.simulation.vehicle import integrate_bicycle
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.firmware_model import MANUAL_DRIVE_113, FirmwareInputs, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import Command, FrameParser, State
from autopark.transport.vehicle_io import SerialVehicleIO

CFG = load_vehicle_config(Path(__file__).resolve().parents[1] / "configs/vehicle_measured.json")


def check_assisted_command(row, msg):
    """Kiểm từng loại lệnh ga cao và hạn thực trên dây."""
    assert row["phase"] == "TRACK" and row["sent"] and 0 < msg.validity_ms <= 100
    assert msg.speed_mm_s * row["target_speed_mps"] > 0
    if "ga bám theo nấc" in row["note"]:
        assert abs(msg.speed_mm_s) == 150
    elif "khởi hành" in row["note"]:
        assert row["obs_speed_mps"] == 0
        assert abs(msg.speed_mm_s) <= 225
    elif "bù tải theo tốc độ" in row["note"] or "giữ trong hạn cũ" in row["note"]:
        assert 130 < abs(msg.speed_mm_s) <= 200
        assert .01 < abs(row["obs_speed_mps"]) < min(abs(row["target_speed_mps"]),.12)
        assert row["target_speed_mps"]*row["obs_speed_mps"] > 0
        assert abs(row["obs_steer_deg"]-row["target_steer_deg"]) <= 3.
    elif "bù hụt đà" in row["note"]:
        assert row["obs_speed_mps"] == 0 and abs(msg.speed_mm_s) <= 200
    elif msg.speed_mm_s > 0:
        assert "bù cản trên cung tiến" in row["note"] or "giữ bù trên cùng vòng C1" in row["note"]
        assert 130 < msg.speed_mm_s <= 150
        assert .01 < row["obs_speed_mps"] < min(row["target_speed_mps"], .12)
        assert row["obs_steer_deg"] * row["target_steer_deg"] > 0
        assert min(abs(row["obs_steer_deg"]), abs(row["target_steer_deg"])) >= 10.
        assert abs(row["obs_steer_deg"] - row["target_steer_deg"]) <= 3.
        assert row["distance_to_end_m"] > .2002
    else:
        assert "bù cản trên cung lùi" in row["note"] or "giữ bù trên cùng vòng C1" in row["note"]
        assert -165 <= msg.speed_mm_s < -130
        assert row["target_speed_mps"] < row["obs_speed_mps"] < -.01
        assert abs(row["obs_steer_deg"]) >= 15 and abs(row["target_steer_deg"]) >= 15
        assert abs(row["obs_steer_deg"] - row["target_steer_deg"]) <= 3.
        assert row["distance_to_end_m"] > .2002


class Rig:
    """Không dùng vị trí thật của mô hình để lái. Chỉ bộ phát tia và bài chấm thấy nó."""

    def __init__(self, distance=0.50, *, firmware=13, breakaway=0, scene=None, scan_seed=0,
                 transport_factory=None):
        self.clock = ManualClock()
        self.x = 0.0
        self.truth = None
        self.efforts = []
        self.frozen = False
        self.breakaway = breakaway
        self.turn_drag_mps = 0.
        self.first_motion_effort = None
        self.rolling_direction = 0
        self.velocity = 0.0
        self.peak = 0
        cfg = replace(MANUAL_DRIVE_113, fw_minor=firmware, boot_hold_ms=0)
        self.fw = FirmwareModel(cfg)
        self.port = FirmwareSerialLoopback(self.fw, self.clock, inputs=self._tick)
        transport = transport_factory(self.port) if transport_factory else self.port
        self.io = SerialVehicleIO(transport, clock=self.clock, telemetry_period_ms=20)
        self.io.connect()
        conf = load_lidar_pose_config()
        conf = replace(conf, sim=replace(conf.sim, noise_m=0.003, dropout=0.03, map_placements=1, seed=scan_seed))
        self.start = conf.mount.vehicle_pose(Pose(0, 0, 0))
        self.truth = self.start
        goal = Pose(*self.start.to_world(distance, 0), self.start.yaw)
        sc = scene or Scenario("C1 · mô phỏng", Bounds(-1.2, -1, 1.8, 1.2), self.start, ParkingGoal(goal))
        lm, _ = build_sim_map(sc, conf, np.random.default_rng(13 + scan_seed), Pose(0, 0, 0))
        real = RealLidarMap(lm.states, lm.grid, self.start, ["synthetic"])
        self.scanner = SyntheticScanner(sc, conf.sim, conf.mount)
        self.source = build_fsd_source(real, CFG, conf, mirror=False, threaded=False, perf=self.clock)
        self.source.set_lidar_mirror(False)
        self.source.set_feed_kind("other")
        self.link = FsdVehicleLink(DriveMode.VEHICLE_IO, self.io, pose_source=self.source,
                                   params=LinkParams.for_pi(0.15), virtual_board=True)
        planning_scene = sc
        if scene is not None:
            # Bộ lập đường chỉ thấy bản đồ quét. Bài chấm giữ hình học gốc của hai hộp.
            planning_scene = replace(scenario_from_map(real, CFG), goal=sc.goal)
        self.session = Session(planning_scene, CFG)
        self.session.set_vehicle_link(self.link)
        self.plan_result = self.session.plan_sync()
        if scene is None:
            assert self.plan_result.ok
        for _ in range(14):
            self.port.advance(100)
            self.io.poll(block=False)
            self.scan()

    def _tick(self, ms):
        # Động học giả có trễ, không phải hệ số đã đo của ESC.
        effort = self.fw.effort_permille
        self.peak = max(self.peak, abs(effort))
        # Giả lập ma sát lúc xuất phát. Khi đã lăn thì vẫn dùng mô hình cũ.
        direction = (effort > 0) - (effort < 0)
        if direction != self.rolling_direction:
            if abs(effort) >= self.breakaway:
                self.rolling_direction = direction
                if direction and self.first_motion_effort is None:
                    self.first_motion_effort = effort
            elif abs(self.velocity) < .01:
                self.rolling_direction = 0
        demand = effort * .001 if direction == self.rolling_direction else 0.
        if self.turn_drag_mps:
            # Lực cản giả định giảm tốc độ cân bằng theo góc lái, không đổi dấu.
            angle = abs(self.fw.steer_ref_mrad) / 1000
            weight = min(1., max(0., (angle - math.radians(15)) / math.radians(7)))
            demand = math.copysign(max(0., abs(demand) - weight * self.turn_drag_mps), demand)
        self.velocity += 0.12 * (demand - self.velocity)
        self.efforts.append(effort)
        gyro_mrad_s = 0
        if not self.frozen and self.truth is not None:
            yaw_before = self.truth.yaw
            self.truth = integrate_bicycle(self.truth, self.velocity, self.fw.steer_ref_mrad / 1000,
                                           0.01, CFG.wheelbase)
            gyro_mrad_s = round(math.remainder(self.truth.yaw - yaw_before, math.tau) / .01 * 1000)
            self.x += self.velocity * 0.01
        return FirmwareInputs(steer_valid=True, steer_mrad=self.fw.steer_ref_mrad,
                              speed_valid=False, imu_valid=True, gyro_z_mrad_s=gyro_mrad_s)

    def scan(self, *, process=True):
        pose = self.truth
        angles, ranges = self.scanner.scan(pose)
        self.source.on_scan(LidarScan(SourceStamp("synthetic", self.clock()), tuple(angles), tuple(ranges)))
        if process:
            self.source.pump()

    def run(self, issue=None):
        self.session.start_run()
        for i in range(600):
            self.port.advance(20)
            if i == 26:
                if issue == "obstacle":
                    self.scanner.extra_segments = np.array([[*self.start.to_world(-.205,-.09), *self.start.to_world(-.205,.09)]])
                if issue == "lidar":
                    self.scanner.extra_segments = np.array([[0.21, -0.05, 0.21, 0.05]])
                self.frozen = issue == "stall"
            if i % 5 == 0 and not (issue == "silent" and i >= 26):
                self.scan()
            self.session.advance(0.02)
            if not self.session.simulating:
                break
        self.port.advance(200)
        print(self.session.state, self.session.stop_reason, self.x, self.peak, self.session.world.time)
        assert self.fw.state == State.DISARMED
        assert self.fw.effort_permille == 0
        assert self.io.latest().speed_mps is None
        # Kiểm giới hạn trực tiếp trên các gói giả, kể cả lệnh giữa hai mẫu báo về.
        packets = FrameParser().feed(b"".join(self.port.written))
        sent = {m.sequence: m for m in packets if isinstance(m, Command) and m.enable}
        limit = round(250*self.link.throttle.launch_cap)
        assert 0 < self.peak <= limit
        for row in self.link.command_rows:
            if row["kind"] != "TRACK" or not row["sent"]:
                continue
            msg = sent[row["seq"]]
            assert msg.speed_mm_s % 25 == 0
            if abs(msg.speed_mm_s) > 130:
                assert 130 < abs(msg.speed_mm_s) <= limit and msg.validity_ms <= 100
                if abs(msg.speed_mm_s) > 200:
                    assert self.link.throttle.adaptive_parking and "khởi hành" in row["note"]
                assert abs(msg.speed_mm_s) <= 225
                check_assisted_command(row, msg)

    def close(self):
        self.session.close()
        self.source.close()


@pytest.mark.parametrize("speed", [.1, -.1])
def test_between_scans_gyro_turn_keeps_c1_speed_sign_and_falls_back_after_gap(speed):
    rig = Rig()
    try:
        link = rig.link
        link._wheelbase = CFG.wheelbase
        origin = Pose(0, 0, 0)
        sample = PoseSample(origin, 2., "c1", False)
        for i in range(5):
            link.gyro_motion.add(2. + i * .02, i * 20, .5)
        actual, _ = link._project_pose(sample, speed, 0., .10, rig.io.latest())
        assert actual.yaw == pytest.approx(.05)
        assert actual.x * speed > 0 and actual.y * speed > 0
        assert actual.distance_to(origin) == pytest.approx(.01, abs=2e-6)

        pose, _ = link._project_pose(sample, speed, 0., .15, rig.io.latest())
        assert pose == Pose(speed * .15, 0., 0.)
    finally:
        rig.close()


@pytest.mark.parametrize("distance", [0.50, -0.50])
def test_straight(distance):
    rig = Rig(distance)
    try:
        rig.run()
        assert rig.session.state == SessionState.COMPLETED
        assert abs(rig.x - distance) < 0.05
        assert rig.truth.distance_to(rig.session.scenario.goal.pose) < 0.05
    finally:
        rig.close()


@pytest.mark.parametrize("issue", ["silent", "obstacle", "stall", "lidar"])
def test_stops(issue):
    rig = Rig(-.5 if issue == "obstacle" else .5)
    try:
        rig.run(issue)
        assert rig.session.state != SessionState.COMPLETED
        assert rig.session.stop_reason and abs(rig.x) < 0.2
        reason = {"silent": "cũ", "obstacle": "vật cản", "stall": "không tiến gần", "lidar": "vật cản"}
        assert reason[issue] in rig.session.stop_reason
    finally:
        rig.close()


@pytest.mark.parametrize("direction,steer", [(1,.25),(1,-.25),(-1,.25),(-1,-.25)])
def test_turn_with_live_scan_feedback(direction, steer):
    from autopark.planning.trajectory import build_trajectory
    rig = Rig(breakaway=145)
    try:
        path = [(integrate_bicycle(rig.start, direction * 0.1, steer, i / 10, CFG.wheelbase), direction, steer)
                for i in range(51)]
        goal = path[-1][0]
        rig.session.scenario.goal = ParkingGoal(goal)
        rig.session.trajectory = build_trajectory(path, goal, CFG, 0.12, 0.08)
        rig.run()
        assert rig.session.state == SessionState.COMPLETED
        assert rig.truth.distance_to(goal) <= 0.05
        assert abs(rig.truth.heading_error_to(goal)) <= math.radians(5)
    finally:
        rig.close()


@pytest.mark.parametrize("distance,threshold", [(.2, 0), (.05, 145)])
def test_forward_then_back(distance, threshold):
    from autopark.planning.trajectory import build_trajectory
    rig = Rig(distance, breakaway=threshold)
    try:
        path = [(Pose(*rig.start.to_world(i/100, 0), rig.start.yaw), direction, 0)
                for direction, steps in ((1, range(41)), (-1, range(40, round(distance*100)-1, -1))) for i in steps]
        goal = rig.session.scenario.goal.pose
        rig.session.trajectory = build_trajectory(path, goal, CFG, 0.12, 0.08)
        rig.run()
        assert rig.session.state == SessionState.COMPLETED
        assert rig.truth.distance_to(goal) <= 0.05
        assert max(rig.efforts) >= threshold and min(rig.efforts) <= -threshold
        reverse = next(i for i, v in enumerate(rig.efforts) if v < 0)
        assert all(v == 0 for v in rig.efforts[reverse-20:reverse])
        assert any(v > 0 for v in rig.efforts[:reverse])
    finally:
        rig.close()


def test_real_gate_rejects_unverified_mount_before_arm():
    rig = Rig()
    try:
        # Dùng USB giả và cấu hình thiếu bằng chứng, bất kể trạng thái của xe thật.
        rig.source.config = replace(rig.source.config, mount=replace(
            rig.source.config.mount, measured=False, evidence=None))
        link = FsdVehicleLink.shared(DriveMode.VEHICLE_IO, rig.io, lambda: None,
                                     pose_source=rig.source, params=LinkParams.for_pi(0.15))
        session = Session(rig.session.scenario, CFG)
        session.set_vehicle_link(link)
        assert session.plan_sync().ok
        try:
            with pytest.raises(SessionError, match="gá LiDAR"):
                session.start_run()
            assert rig.peak == 0 and rig.fw.state == State.DISARMED
            assert "START_POSE_UNVERIFIED" in {r["code"] for r in link.start_refusals}
        finally:
            session.close()
    finally:
        rig.close()


@pytest.mark.parametrize("firmware", [9, 11, 14])
def test_wrong_profile_cannot_be_used_as_continuous_drive(firmware):
    rig = Rig(firmware=firmware)
    try:
        with pytest.raises(SessionError, match="1.13"):
            rig.session.start_run()
        assert rig.fw.state == State.DISARMED and rig.peak == 0
    finally:
        rig.close()


def test_start_rejects_missing_gyro_even_when_motion_is_from_c1():
    rig = Rig()
    try:
        tel = replace(rig.io.latest(), imu=None)
        problems, _ = rig.link._start_problems([tel], rig.session.scenario, CFG)
        assert any("BNO085" in p for p in problems)
        assert rig.fw.state == State.DISARMED and rig.peak == 0
    finally:
        rig.close()


@pytest.mark.parametrize("threshold", [126, 131, 145, 150, 151])
@pytest.mark.parametrize("direction", [1, -1])
def test_forward_50_with_static_friction(threshold, direction):
    rig = Rig(direction * .5, breakaway=threshold)
    try:
        rig.run()
        assert any("khởi hành" in row["note"] for row in rig.link.command_rows)
        if threshold <= 150:
            assert threshold <= direction * rig.first_motion_effort <= 150
            assert rig.session.state == SessionState.COMPLETED
            assert abs(rig.x - direction * .5) < .05
        else:
            assert rig.first_motion_effort is None and rig.x == 0.
            assert rig.session.state == SessionState.STOPPED
            assert rig.session.world.time <= 1.05
            codes = {e.code for e in rig.session.safety_events}
            assert "C1_NO_PROGRESS" in codes and "SEND_FAILED" not in codes
            assert rig.peak == 150
        sent = rig.io.stats.commands_sent
        rig.session.close()
        assert rig.fw.rejects == 0 and rig.io.stats.commands_sent == sent
        assert rig.fw.state == State.DISARMED
    finally:
        rig.close()


@pytest.mark.parametrize("issue", ["silent", "lidar"])
def test_launch_cannot_override_lost_lidar_or_obstacle(issue):
    rig = Rig(breakaway=151)
    try:
        rig.run(issue)
        assert rig.session.state != SessionState.COMPLETED
        # Mất C1: phải phát STOP ngay khi mẫu hết hạn. Phiên chờ thêm
        # phản hồi đứng yên rồi báo lỗi nếu C1 vẫn mất, không báo đã đỗ.
        rows = rig.link.command_rows
        stop = next(i for i, r in enumerate(rows) if r["kind"] == "STOP" and r["sent"])
        assert rows[stop]["t_session"] <= (.78 if issue == "silent" else .62)
        assert not any(r["kind"] == "TRACK" and r["sent"] for r in rows[stop:])
        if issue == "silent":
            assert rig.session.state == SessionState.FAULT
            assert "STOP_NOT_CONFIRMED" in {ev.code for ev in rig.session.safety_events}
        else:
            assert rig.session.state == SessionState.STOPPED
        assert rig.x == 0.
        assert ("vật cản" if issue == "lidar" else "cũ") in rig.session.stop_reason
    finally:
        rig.close()


def test_close_retries_stop_if_end_disarm_was_not_acknowledged(monkeypatch):
    from autopark.transport.vehicle_io import VehicleIOError
    rig = Rig()
    try:
        rig.session.start_run()
        disarm = rig.io.disarm
        def lost_ack(**_):
            raise VehicleIOError("Mất phản hồi khi kết thúc")
        monkeypatch.setattr(rig.io, "disarm", lost_ack)
        rig.link.end_run(0., "STOPPED", "dừng")
        assert rig.fw.state == State.ARMED
        count = rig.io.stats.commands_sent
        monkeypatch.setattr(rig.io, "disarm", disarm)
        rig.session.close()
        assert rig.fw.state == State.DISARMED
        assert rig.io.stats.commands_sent == count + 1
        assert not rig.fw.rejects
    finally:
        rig.close()


@pytest.mark.parametrize("direction", [1, -1])
def test_stronger_launch_expires_if_control_stream_freezes(direction):
    rig = Rig(direction * .50, breakaway=151)
    try:
        rig.session.start_run()
        for i in range(46):
            rig.port.advance(20)
            if i % 5 == 0:
                rig.scan()
            rig.session.advance(.02)
            if direction * rig.fw.effort_permille > 130:
                break
        assert direction * rig.fw.effort_permille > 130 and 0 < rig.fw.cmd_validity_ms <= 100
        # Ngừng cả bộ bám lẫn nguồn C1. Bo tự hết hạn lệnh, rồi hạ ga về 0.
        rig.port.advance(110)
        assert rig.fw.state != State.RUNNING
        rig.port.advance(120)
        assert rig.fw.effort_permille == 0
        rig.port.advance(310)
        assert rig.fw.state == State.DISARMED
        assert rig.x == 0.
    finally:
        rig.close()
