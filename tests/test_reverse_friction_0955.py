"""Đối chứng tải lùi 09:55 bằng chính bộ điều khiển, không mở thiết bị."""
from types import SimpleNamespace
from dataclasses import replace

import pytest

from autopark.application.fsd_vehicle_link import POSE_OK
from autopark.transport.protocol import Command, FrameParser
from tests.test_reverse_curve_control import turn, tick, launch

import math
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose
from autopark.control import ControlStop
from autopark.control.lidar_motion import LidarMotion


def drive_bend(wide, load=9.5, *, jam=False, angle=17.8, feedback=False):
    # Tải mô phỏng quy ra điểm % dải bo, không phải dòng điện motor đo được.
    # Khởi tạo ở đoạn lùi đã có đà, cùng vị trí tăng tải ở hai bản.
    ctl = LidarThrottle.parking((-1, 1, -1))
    motion = LidarMotion()
    weight = math.radians(angle)
    x, v, torque = 132., 46., 53.7
    hist = [x - 1.84, x - .92, x]
    for i in range(8):
        motion.update(Pose(-(x - 1.84 - 4.6*(8-i))/1000, 0., 0.), -.84+i/10)
    ctl.update(-.03, 0., .588, -.2, stationary=True, launch_sample_t=-.24, speed_sample_t=-.24)
    previous = None
    peak = 0.
    for i in range(501):
        now = i*.02
        if i % 5 == 0:
            stamp = now - .04
            raw = Pose(-hist[-3]/1000, 0., 0.)
            speed = motion.update(raw, stamp)
            previous = None
        left = .588 + raw.x
        try:
            base = ctl.update(-.10, speed, left, now, stationary=speed == 0.,
                              speed_sample_t=stamp, launch_sample_t=stamp,
                              turn_steer=weight if feedback else 0., raw_pose=raw if feedback else None)
        except ControlStop as stop:
            return stop.code, x, now, peak
        u = ctl.reverse_curve_fraction(base, -.10, speed, weight, left, now, stamp,
                                       previous=previous, raw_pose=raw, wide=wide)
        assert -.66 <= u <= 0.
        peak = max(peak, -u)
        previous = u if u != base else None
        for _ in range(2):
            torque += .22 * (-u*100 - torque)
            drag = 50. + (load if x >= 230. else 0.)
            if jam or v == 0.:
                v = 0.
            else:
                v = max(0., v + .1*(8*(torque-drag) - v))
            x += .01*v
        hist.append(x)
        if x >= 330.:
            return "pass", x, now, peak
    # Ghi riêng hết 10 giây mô phỏng để phân biệt với lệnh dừng do kẹt.
    return "time_limit", x, now, peak


def test_load_step_at_23_cm():
    # Cùng tham số mô hình, chỉ đổi chế độ bù cua.
    code, mm, _, peak = drive_bend(False)
    assert code == "C1_NO_PROGRESS" and 230 < mm < 245 and peak < .59
    code, mm, _, peak = drive_bend(True)
    assert code == 'pass' and mm >= 330. and .60 < peak <= .66


@pytest.mark.parametrize('wide', [False, True])
def test_light_load_and_stall(wide):
    assert drive_bend(wide, load=0.)[0] == 'pass'
    assert drive_bend(wide, load=20.)[0] == 'C1_NO_PROGRESS'
    assert drive_bend(wide, jam=True)[:3] == ('C1_NO_PROGRESS', 132., 1.)


def plan_wide(turn, side=1, angle=10.75):
    first = turn.session.trajectory.points[0]
    pieces = [(-1, 0.), (-1, angle), (1, -10.), (1, -10.), (-1, 0.), (-1, 0.)]
    points = [replace(first, segment=i//2, direction=direction, steer=math.radians(deg*side))
              for i, (direction, deg) in enumerate(pieces)]
    turn.link.prepare_trajectory(SimpleNamespace(
        points=points, segments=((0, 1), (2, 3), (4, 5)), n_cusps=2, length=1.5,
        reverse_corner_reserve_m=LidarThrottle().launch_stop_reserve_m))
    launch(turn, 0.)


def scan(turn, stamp, pose, speed, angle, remaining=.44):
    turn.link._raw_observation = SimpleNamespace(
        t=stamp, status=POSE_OK, longitudinal_mps=speed, pose=pose)
    return tick(turn, stamp, speed=speed, angle=angle, remaining=remaining)


@pytest.mark.parametrize('side', [-1, 1])
def test_0955_replay_and_repeated_scans(turn, side):
    # Tư thế gốc trong đoạn giảm tốc của log, tốc độ lấy tại lần công bố.
    plan_wide(turn, side)
    samples = [
        (3.45707, -400.12208, -36.02122, -6.01884, .06095479, 17.85),
        (3.55720, -405.90102, -35.63751, -6.38219, .05731246, 17.77),
        (3.65779, -410.56278, -35.58578, -6.63134, .05490661, 17.72),
        (3.75803, -413.70492, -35.16885, -6.75012, .04849186, 17.58),
        (3.86102, -414.69285, -35.00733, -6.83116, .02051533, 15.03),
    ]
    t0 = turn.clock() - .046
    for i, (stamp, x, y, h, v, a) in enumerate(samples):
        t = t0 + stamp - samples[0][0]
        pose = Pose(x/1000, side*y/1000, math.radians(side*h))
        for j in range(5):
            row = scan(turn, t, pose, -v, a*side)
            if j == 0:
                first = row['fraction']
                if i == 3:
                    assert .009 < row['curve_drop_mps'] < .011
                    assert -.66 <= first < -.62
                if i == 4:
                    assert row['wide_extra'] == 0.
                    assert abs(first) < .521
            assert row['fraction'] >= first - 1e-9
            assert row['validity_ms'] <= 100
            packet, = FrameParser().feed(turn.port.written[-1])
            assert isinstance(packet, Command) and -165 <= packet.speed_mm_s < 0
            if j == 3:
                expiry = turn.link._command_expires_at
            if j == 4:
                assert turn.link._command_expires_at <= expiry + 1e-9
            turn.port.advance(20)


@pytest.mark.parametrize('issue', ['wrong', 'stuck', 'side', 'too_fast', 'mismatch',
                                   'late', 'same', 'missing', 'slow', 'brake', 'angle', 'target'])
def test_no_extra_without_fresh_rolling_evidence(turn, issue):
    plan_wide(turn)
    stamp = turn.clock() - .04
    scan(turn, stamp, Pose(0.,0.,0.), -.05, 18.)
    turn.port.advance(60)
    scan(turn, stamp, Pose(0.,0.,0.), -.05, 18.)
    turn.port.advance(40)
    t = stamp + .10
    pose = {'wrong': Pose(.008,0.,0.), 'stuck': Pose(0.,0.,0.), 'side': Pose(-.005,.004,0.),
            'too_fast': Pose(-.029,0.,0.), 'missing': None}.get(issue, Pose(-.005,0.,0.))
    speed = {'slow': -.009, 'target': -.10}.get(issue, -.05)
    if issue == 'late':
        t = turn.clock() - .13
    if issue == 'same':
        t = stamp
    turn.link._raw_observation = SimpleNamespace(
        t=t if issue != 'mismatch' else stamp, pose=pose, status=POSE_OK, longitudinal_mps=speed)
    row = tick(turn, t, speed=speed, angle=14.99 if issue == 'angle' else 18.,
               remaining=.19 if issue == 'brake' else .44)
    assert row['wide_extra'] == 0.
    assert abs(row['fraction']) <= .59 + 1e-9


def test_wide_gate_scoped_to_correct_path(turn):
    plan_wide(turn, angle=13.)
    for i in range(4):
        row = scan(turn, turn.clock() - .04, Pose(-.005*i, 0., 0.), -.05, 18.)
        assert row['wide_extra'] == 0.
        assert row['fraction'] == pytest.approx(-.59)
        turn.port.advance(60)
        scan(turn, turn.clock() - .10, Pose(-.005*i, 0., 0.), -.05, 18.)
        turn.port.advance(40)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('dx,dy,deg', [(-.28248,.347154,71.495), (-.092657,.333243,63.498)])
def test_reverse_curve_finishes_before_reserve(side, dx, dy, deg):
    from autopark.domain.types import Bounds, Obstacle
    from autopark.planning import cand_maneuver_arcs as arcs
    from tests.test_fsd_c1_drive import CFG

    start = Pose(.2, -.12, .23)
    goal = Pose(*start.to_world(dx, side*dy), start.yaw - side*math.radians(deg))
    reserve = LidarThrottle().launch_stop_reserve_m
    params = arcs.ArcParams('reverse_entry', min_leg_m=reserve)
    bounds = Bounds(-3., -3., 3., 3.)
    result = arcs.plan_reverse_adjustment(start, goal, CFG, [], bounds, params)
    assert result.ok
    tr = result.trajectory
    assert tr.n_cusps == 2
    assert [tr.points[i].direction for i, _ in tr.segments] == [-1, 1, -1]
    assert tr.end_pose.distance_to(goal) < 1e-5
    assert abs(tr.end_pose.heading_error_to(goal)) < 1e-5
    a,b = tr.segments[0]
    last_turn = max(i for i in range(a,b) if abs(tr.points[i].steer) > 1e-6)
    assert tr.points[b].s - tr.points[last_turn].s >= reserve - 1e-6
    assert all(abs(p.steer) < 1e-6 for p in tr.points[last_turn+1:b+1])
    legs, active = LidarThrottle.reverse_curve_support(tr)
    assert legs == {0} and active and max(active) <= last_turn
    wall = Obstacle('vách', *start.to_world(-.19,0.), .06, 1.5, start.yaw)
    assert not arcs.plan_reverse_adjustment(start, goal, CFG, [wall], bounds, params).ok
