"""Tái hiện lượt 10:39 trên bo giả, không cần LiDAR hoặc cổng USB."""

import math
from collections import deque
from types import SimpleNamespace

import pytest

from autopark.application.fsd_vehicle_link import POSE_OK
from autopark.control import ControlStop
from autopark.control.lidar_motion import LidarMotion
from autopark.control.lidar_throttle import LidarThrottle
from autopark.application.session import SessionState
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario
from autopark.planning import cand_maneuver_arcs as arcs
from autopark.planning.slot_finder import wide_limits
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.firmware_model import FirmwareInputs
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import CFG, Rig
from tests.test_reverse_curve_control import tick, turn
from tests.test_reverse_friction_0955 import plan_wide


@pytest.mark.parametrize("side", [-1, 1])
def test_wide_curve_before_fifteen_degrees(turn, side):
    # Các vòng C1 gốc trong lượt 20261217_103930_9ef387a1, chuẩn hóa thời gian.
    # Thời gian, x, y, hướng, tốc độ, lệnh lái, góc đặt phản hồi từ bo.
    samples = [
        (0., -.280366, -.036829, .009504, -.129590, 13.832, 13.006),
        (.1004, -.287884, -.036892, .006068, -.094213, 13.704, 13.694),
        (.2008, -.294739, -.036375, .003132, -.085152, 13.437, 13.636),
        (.3013, -.300213, -.036289, -.000176, -.075632, 14.119, 14.267),
        (.4017, -.303932, -.035376, -.001990, -.045746, 13.686, 14.037),
        (.5019, -.307408, -.037053, -.004435, -.041791, 13.962, 13.579),
        (.6024, -.309500, -.036040, -.005681, -.036171, 13.643, 13.866),
        (.7004, -.313019, -.036302, -.007663, -.033443, 14.508, 14.439),
        (.8009, -.315336, -.036638, -.009782, -.031030, 14.519, 14.439),
        (.9014, -.316431, -.036586, -.012246, -.023090, 14.449, 14.553),
        (1.0015, -.316766, -.036535, -.011784, -.007137, 14.347, 14.439),
    ]
    plan_wide(turn, side)
    start = turn.clock() - .05
    for i, (t, x, y, yaw, speed, request, board) in enumerate(samples):
        stamp = start + t
        turn.link._raw_observation = SimpleNamespace(
            t=stamp, status=POSE_OK, longitudinal_mps=speed, pose=Pose(x, side*y, side*yaw))
        for k in range(5):
            row = tick(turn, stamp, speed=speed, angle=side*request, actual=side*board,
                       remaining=.482 + x + .180)
            if k == 0:
                first = row["fraction"]
            assert row["fraction"] >= first - 1e-9
            if i in (3, 4, 7, 8, 9):
                assert -.66 <= row["fraction"] < -.52
                assert 0 < row["validity_ms"] <= 100
                assert row["wide_extra"] <= .0202 * {3: 1, 4: 2, 7: 1, 8: 2, 9: 3}[i]
            else:
                # Quá ít mẫu, nhảy ngang ở hai vòng giữa, hoặc đã gần dừng.
                assert row["wide_extra"] == 0.
                assert abs(row["fraction"]) <= .52
            turn.port.advance(20)


@pytest.mark.parametrize("index,command,board,remaining,expected", [
    (1, 13., 13., .4, True), (0, 13., 13., .4, False), (1, -13., -13., .4, False),
    (1, 13., 10., .4, False), (1, 10., 11., .4, False), (1, 13., 17., .4, False),
    (1, 13., 13., .2, False),
])
def test_same_curve_window_for_guard_and_throttle(turn, index, command, board, remaining, expected):
    plan_wide(turn)
    out = SimpleNamespace(segment=0, index=index, target_steer=math.radians(command),
                          distance_to_end=remaining, target_speed=-.1)
    assert turn.link._curve_window(out, SimpleNamespace(steer=math.radians(board))) is expected


def run_loaded_arc(angle, drag, *, wide):
    """So sánh hai bộ ga với cùng mô hình tải, độc lập với ngưỡng góc của bộ điều khiển."""
    # Tốc độ và ga đầu cung theo log. Lực cản tăng từ 9 tới 13 cm
    # là giả định kiểm thử, không phải mô-men đã đo.
    motion = LidarMotion()
    ctl = LidarThrottle.parking((-1, 1, -1))
    ctl.update(-.03, 0., .482, -.2, stationary=True, launch_sample_t=-.24, speed_sample_t=-.24)
    steer = math.radians(angle)
    x, v, torque = .08, .132, .45
    hist = [x - v*.04, x - v*.02, x]
    for i in range(8):
        motion.update(Pose(-(x - v*(.84 - i/10)), 0., 0.), -.84 + i/10)
    previous = None
    peak = 0.
    for i in range(250):
        now = i*.02
        if i % 5 == 0:
            stamp = now - .04
            pose = Pose(-hist[-3], 0., 0.)
            speed = motion.update(pose, stamp)
            previous = None
        remaining = .482 + pose.x
        try:
            base = ctl.update(-.10, speed, remaining, now, stationary=speed == 0.,
                              launch_sample_t=stamp, speed_sample_t=stamp)
        except ControlStop as exc:
            return exc.code, x, peak
        cmd = ctl.reverse_curve_fraction(base, -.10, speed, steer, remaining, now, stamp,
                                         previous=previous, raw_pose=pose, wide=wide)
        assert -.66 <= cmd <= 0.
        previous = cmd if cmd != base else None
        peak = max(peak, -cmd)
        for _ in range(2):
            torque += .15 * (-cmd - torque)
            resistance = .29 + (drag - .29) * min(1., max(0., (x - .09)/.04))
            if v > 0.:
                v = max(0., v + .07*(.85*(torque - resistance) - v))
            x += .01*v
        hist.append(x)
        if x >= .26:
            return "passed", x, peak
    raise AssertionError("Chưa đến mốc so sánh")


@pytest.mark.parametrize("side", [-1, 1])
def test_load_appears_before_15_degrees(side):
    old, x, peak = run_loaded_arc(side * 13.6, .52, wide=False)
    assert old == "C1_NO_PROGRESS" and .12 < x < .15 and peak <= .52
    for drag in (.51, .52, .55):
        result, x, peak = run_loaded_arc(side * 13.6, drag, wide=True)
        assert result == "passed" and x >= .26 and .52 < peak <= .66
    assert run_loaded_arc(side * 13.6, .68, wide=True)[0] == "C1_NO_PROGRESS"


class EarlyLoadRig(Rig):
    """Lực cản khi lùi tăng từ 6° đến 13°, độc lập ngưỡng của bộ ga."""

    def __init__(self, drag, *, transport_factory=None):
        room = Scenario("Sàn trống", Bounds(-1.8, -1.5, 2.2, 1.5),
                        Pose(0., 0., 0.), ParkingGoal(Pose(0., 0., 0.)))
        self.lag = deque([0.] * 10)
        super().__init__(-.5, scan_seed=2, scene=room, transport_factory=transport_factory)
        self.turn_drag_mps = drag

    def _tick(self, ms):
        effort = self.fw.effort_permille
        angle = self.fw.steer_ref_mrad / 1000
        self.efforts.append(effort)
        direction = (effort > 0) - (effort < 0)
        if direction != self.rolling_direction:
            if abs(effort) >= (165 if effort < 0 else 135):
                self.rolling_direction = direction
            elif abs(self.velocity) < .01:
                self.rolling_direction = 0
        demand = abs(effort)/1000 if direction == self.rolling_direction else 0.
        if effort < 0 and demand:
            demand -= self.turn_drag_mps * min(1., max(0., (abs(math.degrees(angle)) - 6)/7))
        if effort:
            self.velocity = direction * max(0., abs(self.velocity)*.90 + .10*demand)
        else:
            self.velocity *= .88
        gyro = 0
        if self.truth is not None:
            yaw = self.truth.yaw
            self.lag.append(angle)
            wheel = math.atan(.68 * math.tan(self.lag.popleft()))
            self.truth = integrate_bicycle(self.truth, self.velocity, wheel, .01, CFG.wheelbase)
            gyro = round(math.remainder(self.truth.yaw - yaw, math.tau)*100000)
            self.x += self.velocity*.01
        return FirmwareInputs(steer_valid=True, steer_mrad=self.fw.steer_ref_mrad,
                              speed_valid=False, imu_valid=True, gyro_z_mrad_s=gyro)


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("drag", [.08, .10, .12])
def test_reverse_ninety_degrees_with_early_drag(side, drag):
    rig = EarlyLoadRig(drag)
    try:
        session = rig.session
        start = rig.start
        goal = Pose(*start.to_world(-.669869415, side*.486134069), start.yaw - side*math.pi/2)
        reserve = LidarThrottle().launch_stop_reserve_m
        params = arcs.ArcParams("reverse_entry", min_leg_m=reserve)
        scene = session.scenario
        scene.maneuver = wide_limits(scene.bounds)
        scene.goal = ParkingGoal(goal)
        result = arcs.plan_reverse_adjustment(start, goal, CFG, scene.obstacles, scene.bounds, params)
        assert result.ok
        session.trajectory = path = result.trajectory
        assert [path.points[i].direction for i, _ in path.segments] == [-1, 1, -1]
        first = path.segment_points(0)
        assert first[-1].s - max(p.s for p in first if abs(p.steer) > 1e-6) >= reserve + .06 - 1e-6
        rig.link._segment_launch = False
        rig.link.parking_demo = True
        reports = []
        rig.link.on_trial_end = lambda report, *_: reports.append(report)
        session.start_run()
        for n in range(3300):
            rig.port.advance(20)
            if n % 5 == 0:
                rig.scan(process=False)
            if n % 5 == 2:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        rig.port.advance(200)
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert rig.truth.distance_to(goal) <= scene.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(goal)) <= scene.goal.tolerance_yaw
        assert reports[0]["disarm_ack"] and rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        for row in reports[0]["control_trace"]:
            assert -.70 <= row["fraction"] <= .60
            if row["curve"] != "off":
                assert -.66 <= row["fraction"] < 0 and row["validity_ms"] <= 100
    finally:
        rig.close()
