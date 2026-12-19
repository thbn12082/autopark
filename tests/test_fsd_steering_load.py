"""Kiểm độ trễ lái, lực cản khi bẻ lái và sai số C1 của lượt 06:16."""
from collections import deque
import math

import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.tracker import TrackerParams, TrajectoryTracker
from autopark.domain.types import Bounds, ParkingGoal, Pose, VehicleState
from autopark.planning import cand_maneuver_arcs as arcs
from autopark.planning.slot_finder import wide_limits
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.protocol import State
from tests import test_fsd_c1_drive
from tests.test_fsd_c1_drive import CFG
from tests.test_fsd_reverse_adjustment import SteeringLoadRig


@pytest.mark.parametrize("side", [-1, 1])
def test_bu_goc_chi_khi_lan_tren_chang_lui_ngan_o_giua(side):
    from autopark.planning.trajectory import build_trajectory

    nominal = side * math.radians(22.)
    reserve = LidarThrottle().launch_stop_reserve_m

    def command(length, speed, middle=True):
        start = Pose(0., 0., 0.)
        raw = [(start, 1, 0.), (Pose(.30, 0., 0.), 1, 0.),
               (Pose(.30-length, 0., 0.), -1, nominal)]
        if middle:
            raw.append((Pose(.50, 0., 0.), 1, 0.))
        path = build_trajectory(raw, raw[-1][0], CFG, .15, .08)
        tracker = TrajectoryTracker(path, CFG, TrackerParams(reverse_load_reserve_m=reserve))
        tracker.segment = 1
        tracker.presetting = False
        state = VehicleState(raw[1][0], speed, nominal, .1)
        return side * tracker._adjustment_steer(state, nominal, side*CFG.max_steer, length, -1)

    assert command(.115, 0.) == pytest.approx(abs(nominal))
    assert command(.115, -.02) == pytest.approx(abs(nominal))
    assert command(.115, .10) == pytest.approx(abs(nominal))
    assert command(.115, -.10, middle=False) == pytest.approx(abs(nominal))
    assert command(reserve+.1, 0., middle=False) == pytest.approx(abs(nominal))
    assert command(reserve+.1, .10, middle=False) == pytest.approx(abs(nominal))
    correction = command(reserve+.1, -.10, middle=False) - abs(nominal)
    assert 0 < correction <= min(CFG.max_steer - abs(nominal), CFG.max_steer_rate*.02) + 1e-9
    assert command(reserve+.1, -.10) == pytest.approx(abs(nominal))
    extra = command(.115, -.10) - abs(nominal)
    assert 0. < extra <= min(math.radians(2.5), CFG.max_steer_rate*.02) + 1e-9


def _goal(start, sign):
    return Pose(*start.to_world(-.669869415, sign * .486134069),
                start.yaw - sign * math.radians(91.71837187))


def _old_path(start, sign):
    # Hai cung và hai đoạn thẳng của bài 1,78 m cũ, giữ đúng các góc đã ghi.
    yaw = math.radians(91.71837187)
    rf = CFG.wheelbase / math.tan(math.radians(12.))
    rr = CFG.wheelbase / math.tan(math.radians(16.))
    adjust = LidarThrottle().launch_stop_reserve_m + .07 + .14
    split = yaw - adjust/rf
    tail = (.486134069 - rr*(1-math.cos(split)) + rf*(math.cos(split)-math.cos(yaw))) / math.sin(yaw)
    lead = .669869415 - rr*math.sin(split) + rf*(math.sin(yaw)-math.sin(split)) - tail*math.cos(yaw)
    return arcs._connect(start, _goal(start, sign), CFG, [], Bounds(-3., -3., 3., 3.),
                         [(-lead, 0.), (-rr*split, sign/rr), (adjust, -sign/rf), (-tail, 0.)])


@pytest.mark.parametrize("side", [-1, 1])
def test_old_curve_does_not_tighten_as_speed_falls(side):
    path = _old_path(Pose(0., 0., .3), side)
    params = TrackerParams(reverse_load_reserve_m=LidarThrottle().launch_stop_reserve_m)
    tr = TrajectoryTracker(path, CFG, params)
    # Sai số tại 2,82 s. Lệnh cũ bằng 16 + 3,76 + 6,05 độ, bị kẹp ở 25,783 độ.
    pt = path.points[17]
    assert math.degrees(pt.steer) == pytest.approx(side * 16.)
    pose = Pose(*pt.pose.to_world(0., -side*.00801), pt.pose.yaw + side*math.radians(2.50371))
    levels = []
    for i, v in enumerate((-.1, -.077, -.06, -.036, -.0107, 0.)):
        out = tr.update(VehicleState(pose, v, side*math.radians(20.), i*.02))
        assert out.phase == "TRACK"
        assert out.lateral_error == pytest.approx(-side*.00801)
        assert math.degrees(out.heading_error) == pytest.approx(-side*2.50371)
        levels.append(side*math.degrees(out.target_steer))
    assert levels == sorted(levels, reverse=True)
    assert 16. <= levels[-1] <= levels[0] <= 20.
    # Lệch về phía đối diện phải cho phép trả lái, giữ số đo lỗi gốc.
    pose = Pose(*pt.pose.to_world(0., side*.009), pt.pose.yaw)
    assert side*tr.update(VehicleState(pose, -.04, pt.steer, .2)).target_steer < abs(pt.steer)


@pytest.mark.parametrize("side", [-1, 1])
def test_curve_entry_slew_and_cusp_reset(side):
    path = _old_path(Pose(0., 0., 0.), side)
    path.reverse_corner_reserve_m = LidarThrottle().launch_stop_reserve_m
    tracker = TrajectoryTracker(path, CFG, TrackerParams(hold_final_stop=True))
    steer = 0.
    t = 0.
    a, b = path.segments[0]
    for point in path.points[a:b]:
        out = tracker.update(VehicleState(point.pose, -.10, steer, t))
        assert abs(out.target_steer)-abs(steer) <= CFG.max_steer_rate*.02 + 1e-10
        steer = out.target_steer
        t += .02
    end = path.points[b].pose
    assert tracker.update(VehicleState(end, 0., steer, t)).phase == "STOP_AT_CUSP"
    assert tracker.segment == 1
    forward = tracker.update(VehicleState(end, 0., steer, t+.02))
    assert forward.phase == "PRESET_STEER" and forward.target_speed == 0.
    assert math.degrees(forward.target_steer) == pytest.approx(-12.*side)


@pytest.mark.parametrize("side,gain", [(1, .72), (-1, .85)])
def test_reverse_with_delayed_steering_and_drag(monkeypatch, side, gain):
    # Góc đặt trả về từ bo có thể khác góc thực của bánh xe.
    # Chỉ thay động học của xe giả. C1 vẫn nhận tia từ vị trí mô phỏng.
    lag = deque([0.] * 10)

    def delayed_steer(pose, speed, command, dt, wheelbase):
        lag.append(command)
        steer = math.atan(gain * math.tan(lag.popleft()))
        return integrate_bicycle(pose, speed, steer, dt, wheelbase)

    monkeypatch.setattr(test_fsd_c1_drive, "integrate_bicycle", delayed_steer)
    r = SteeringLoadRig(-.50, scan_seed=2)
    try:
        session = r.session
        goal = _goal(r.start, side)
        session.scenario.goal = ParkingGoal(goal)
        session.scenario.maneuver = wide_limits(session.scenario.bounds)
        result = arcs.plan_reverse_adjustment(r.start, goal, CFG, session.scenario.obstacles,
            session.scenario.bounds, arcs.ArcParams("reverse_entry", min_leg_m=LidarThrottle().launch_stop_reserve_m))
        assert result.ok
        session.trajectory = tr = result.trajectory
        assert tr.n_cusps == 2 and tr.end_pose.distance_to(goal) < 1e-5
        assert max(abs(p.steer) for p in tr.points) <= math.radians(13.) + 1e-9
        r.link._segment_launch = False
        r.link.parking_demo = True
        r.turn_drag_mps = .16
        results = []
        r.link.on_trial_end = lambda result, *_: results.append(result)
        session.start_run()
        for n in range(2500):
            r.port.advance(20)
            if n % 5 == 0:
                r.scan(process=False)
            if n % 5 == 3:
                r.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        r.port.advance(200)
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert results[0]["disarm_ack"] and r.fw.state == State.DISARMED and r.fw.effort_permille == 0
        assert r.truth.distance_to(goal) <= .05 and abs(r.truth.heading_error_to(goal)) <= math.radians(5.)
        for row in results[0]["control_trace"]:
            assert -.70 <= row["fraction"] <= .60
            if abs(row["fraction"]) > .52:
                assert row["validity_ms"] <= 100
    finally:
        r.close()
