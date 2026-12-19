"""Đối chiếu ga khi bánh trước chịu tải, chỉ dùng C1 tổng hợp và bo giả."""
from collections import deque
from dataclasses import replace
import math
from types import SimpleNamespace

import pytest

from autopark.application.fsd_vehicle_link import POSE_OK
from autopark.application.session import SessionState
from autopark.domain.types import ParkingGoal, Pose
from autopark.planning import portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.firmware_model import FirmwareInputs
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG, Rig
from tests.test_reverse_curve_control import tick
from tests.test_reverse_load_1039 import EarlyLoadRig


class SteeringDragRig(EarlyLoadRig):
    """Ma sát tĩnh và cản lăn phụ thuộc góc bánh trễ, không phụ thuộc lệnh của bộ bám."""

    def __init__(self, drag, delay=10):
        self.wheel_delay = deque([0.] * delay)
        self.drag = drag
        super().__init__(0.)

    def _tick(self, ms):
        effort = self.fw.effort_permille
        self.efforts.append(effort)
        self.wheel_delay.append(self.fw.steer_ref_mrad / 1000)
        command = self.wheel_delay.popleft()
        load = min(1., abs(math.sin(command)) / .38)
        # Đơn vị lực kéo giả lập theo phần nghìn của bo. Lúc đứng yên
        # cần lực lớn hơn lúc đã lăn. Không đọc trạng thái bộ điều khiển.
        direction = (effort > 0) - (effort < 0)
        static = (141. + 20.*load) if direction > 0 else (155. + 15.*load)
        moving = self.velocity * direction > .004
        if not direction:
            self.velocity *= .88
        elif not moving and abs(effort) < static:
            self.velocity = 0.
        else:
            friction = (62. + self.drag * load) if direction > 0 else (73. + 29.*load)
            terminal = (abs(effort) - friction) * .002
            self.velocity = direction * max(0., .91*abs(self.velocity) + .09*terminal)
        gyro = 0
        if self.truth is not None:
            yaw = self.truth.yaw
            wheel = math.atan(.68 * math.tan(command))
            self.truth = integrate_bicycle(self.truth, self.velocity, wheel, .01, CFG.wheelbase)
            gyro = round(math.remainder(self.truth.yaw - yaw, math.tau)*100000)
            self.x += self.velocity*.01
        return FirmwareInputs(steer_valid=True, steer_mrad=self.fw.steer_ref_mrad,
                              speed_valid=False, imu_valid=True, gyro_z_mrad_s=gyro)


@pytest.fixture
def forward():
    rig = Rig(.5)
    try:
        link = rig.link
        link.parking_demo = True
        link._segment_launch = False
        path = rig.session.trajectory
        link.prepare_trajectory(replace(path, points=[replace(p, steer=-.28) for p in path.points]))
        link.on_trial_end = lambda *_: None
        yield rig
    finally:
        rig.close()


def _observe(rig, stamp, pose, speed, *, left=.85, angle=-23., actual=-22.976):
    rig.link._raw_observation = SimpleNamespace(
        t=stamp, pose=pose, status=POSE_OK, longitudinal_mps=speed)
    return tick(rig, stamp, speed=speed, target=.10, remaining=left, angle=angle, actual=actual)


def _rolling(rig):
    # Mẫu tại giây 4,56 của lần chạy 22:34:52, đã vào pha bám.
    tick(rig, rig.clock()-.04, speed=.1, target=.10, remaining=1.06, angle=-16.)
    rig.port.advance(80)
    first = rig.clock()-.05
    prev = Pose(.018071, -.057510, math.radians(-9.846834))
    row = _observe(rig, first, prev, .08412, left=.853337)
    assert row["curve"] == "off"
    rig.port.advance(80)
    return first+.100401, prev


def test_real_loss_at_223452_and_no_repeat_or_relaunch(forward):
    stamp, _ = _rolling(forward)
    pose = Pose(.024570, -.059349, math.radians(-10.285828))
    for i in range(7):
        row = _observe(forward, stamp, pose, .077294, left=.848753)
        assert row["curve_direction"] == 1 and row["validity_ms"] <= 100
        assert .58 < row["fraction"] <= .60 and row["tracking"] <= .52
        if i == 0:
            level = row["fraction"]
        assert row["fraction"] <= level
        if i == 4:
            expiry = forward.link._command_expires_at
        if i >= 5:
            assert row["curve"] == "hold" and forward.link._command_expires_at <= expiry + 1e-8
        forward.port.advance(20)
    expired = _observe(forward, stamp, pose, .077294, left=.848753)
    assert expired["curve_direction"] == 0 and expired["fraction"] <= .52
    forward.port.advance(20)
    stopped = _observe(forward, stamp+.1, pose, 0.)
    assert stopped["fraction"] <= .52 and not forward.link.throttle.launch_available


@pytest.mark.parametrize("issue", ["brake", "gap", "straight", "servo", "opposite", "stale",
                                   "stall", "noise", "side", "back", "recovered", "raw_fast"])
def test_forward_requires_observed_rolling_in_the_planned_bend(forward, issue):
    stamp, prev = _rolling(forward)
    dx = {"back": -.005, "noise": .0012, "stall": 0., "raw_fast": .014}.get(issue, .005)
    pose = Pose(*prev.to_world(dx, .006 if issue == "side" else 0.), prev.yaw)
    if issue == "gap":
        forward.port.advance(60)
        stamp += .06
    if issue == "stale":
        forward.port.advance(60)
        _observe(forward, stamp-.100401, prev, .08412, left=.853337)
        forward.port.advance(40)
    if issue == "straight":
        p = forward.link._parking_path.points
        p[1] = replace(p[1], steer=0.)
    row = _observe(forward, stamp, pose, .111 if issue == "recovered" else .057,
                   left=.19 if issue == "brake" else .844,
                   angle=23. if issue == "opposite" else -23.,
                   actual={"servo": -18., "opposite": 23.}.get(issue, -23.))
    assert row["curve"] == "off" and row["fraction"] <= .52


def test_guard_reserves_braking_room_before_forward_assist(forward, monkeypatch):
    from autopark.application import fsd_vehicle_link
    from autopark.application.vehicle_link import VehicleLink
    from autopark.control.tracker import TrackerOutput

    _rolling(forward)
    link = forward.link
    link._boost_guard_until = -math.inf
    speeds = []
    monkeypatch.setattr(fsd_vehicle_link, "check_c1_corridor",
                        lambda scan, mount, body, sweep, obs, **kw: speeds.append(sweep.target_speed))
    monkeypatch.setattr(VehicleLink, "command", lambda *_: None)
    obs = SimpleNamespace(speed=.07, steer=-.35)
    out = TrackerOutput(.1, -.35, 0, 1, .6, 0., 0., None, False, "TRACK")
    for sample in (out, replace(out, target_steer=.35), replace(out, distance_to_end=.16),
                   replace(out, target_speed=.07)):
        assert link.command(forward.clock(), sample, obs) is None
    assert speeds == [link.throttle.overspeed] + [link.throttle.speed_cap]*3


@pytest.mark.parametrize("side,drag,delay", [(-1, 48., 10), (1, 43., 8), (1, 48., 12), (-1, 38., 12)])
def test_dragged_goal_under_forward_and_reverse_steering_load(side, drag, delay):
    # Đích tương đối ghi lúc 22:37:51 và ảnh gương. C1 cấp mẫu 10 Hz,
    # điều khiển 50 Hz, bo mô phỏng cập nhật động học 100 Hz.
    rig = SteeringDragRig(drag, delay)
    try:
        s = rig.session
        g = Pose(*rig.start.to_world(.504185, side*.046693),
                 rig.start.yaw-side*math.radians(13.08886))
        scene = s.scenario
        scene.goal = ParkingGoal(g)
        scene.maneuver = wide_limits(scene.bounds)
        s.planner_params = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
        result = s.plan_sync()
        assert result.ok, result.message
        tr = s.trajectory
        assert tr.end_pose.distance_to(g) < 1e-5 and abs(tr.end_pose.heading_error_to(g)) < 1e-5
        assert all(abs(p.steer) < 1e-8 for p in tr.segment_points(0) if p.s < .06)
        rig.link.parking_demo = True
        rig.link._segment_launch = False
        reports = []
        rig.link.on_trial_end = lambda report, *_: reports.append(report)
        s.start_run()
        for i in range(1800):
            rig.port.advance(20)
            if i % 5 == 0:
                rig.scan(process=False)
            if i % 5 == 2:
                rig.source.pump()
            s.advance(.02)
            if not s.simulating:
                break
        rig.port.advance(200)
        assert s.state == SessionState.COMPLETED, s.stop_reason
        assert rig.truth.distance_to(g) <= scene.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(g)) <= scene.goal.tolerance_yaw
        assert reports[0]["disarm_ack"] and rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        boosts = [z for z in reports[0]["control_trace"] if z["curve_direction"] == 1]
        assert boosts and all(0. < z["fraction"] <= .60 and z["validity_ms"] <= 100 for z in boosts)
        assert max(z["fraction"] for z in boosts) > .52
    finally:
        rig.close()
