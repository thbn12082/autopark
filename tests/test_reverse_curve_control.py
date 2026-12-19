"""Hồi quy lùi trên cung ở 50 Hz với C1 chậm hơn vòng điều khiển."""
from dataclasses import replace
import math
from types import SimpleNamespace

import pytest

from autopark.control import ControlStop
from autopark.domain.types import ParkingGoal
from autopark.application.session import SessionState
from autopark.planning import cand_maneuver_arcs as arcs, portfolio
from autopark.control.lidar_throttle import LidarThrottle
from autopark.planning.slot_finder import wide_limits
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import Rig, CFG


@pytest.fixture
def turn():
    rig = Rig(-.5)
    try:
        link = rig.link
        link.parking_demo = True
        link._segment_launch = False
        path = rig.session.trajectory
        link.prepare_trajectory(replace(path, points=[replace(p, steer=.38) for p in path.points]))
        link.on_trial_end = lambda *_: None
        yield rig
    finally:
        rig.close()


def tick(rig, stamp, *, speed=-.04, remaining=.47, target=-.10, angle=22., actual=None, phase="TRACK"):
    link = rig.link
    link._speed_sample_t = stamp
    out = SimpleNamespace(phase=phase, target_speed=target, target_steer=math.radians(angle),
                          done=False, segment=0, index=1, lateral_error=0., heading_error=0., distance_to_end=remaining)
    obs = SimpleNamespace(speed=speed, steer=math.radians(angle if actual is None else actual))
    link._send_target(rig.clock(), out, obs)
    row = link._control_trace[-1]
    packet = next(m for m in FrameParser().feed(rig.port.written[-1]) if isinstance(m, Command))
    assert packet.sequence == row["seq"] and packet.validity_ms == row["validity_ms"]
    assert packet.speed_mm_s == pytest.approx(250*row["fraction"], abs=.501)
    return row


def launch(rig, angle=22.):
    tick(rig, rig.clock()-.10, speed=0., target=-.03, remaining=.5, angle=angle)
    rig.port.advance(60)


@pytest.mark.parametrize("side", [-1, 1])
def test_five_ticks_per_scan_without_renewing_old_assist(turn, side):
    launch(turn, 22.*side)
    for _ in range(4):
        stamp = turn.clock()-.065
        for i in range(5):
            row = tick(turn, stamp, angle=22.*side)
            assert row["fraction"] == pytest.approx(-.66)
            assert row["curve"] == ("hold" if i >= 3 else "apply")
            if i == 2:
                expiry = turn.link._command_expires_at
            if i >= 3:
                assert turn.link._command_expires_at <= expiry + 1e-9
                assert row["validity_ms"] <= (80 if i == 3 else 60)
            turn.port.advance(20)
    assert tick(turn, stamp)["curve"] == "off"  # 165 ms


def test_load_compensation_before_turn_stalls(turn):
    # Lượt 05:29. Bám ở trần tốc độ 12 cm/s, xe chậm dần khi bẻ lái.
    launch(turn)
    for speed, expected in ((-.12, -.48), (-.0885, -.63025), (-.0751, -.66),
                            (-.0332, -.66), (-.0094, -.52), (0., -.52)):
        row = tick(turn, turn.clock()-.05, speed=speed, target=-.15, angle=25.)
        if speed == -.12 or speed >= -.01:
            assert row["curve"] == "off" and abs(row["fraction"]) <= .52
        else:
            assert row["fraction"] == pytest.approx(expected)
            assert row["validity_ms"] <= 100
        turn.port.advance(80)
    with pytest.raises(ControlStop) as err:
        for _ in range(15):
            row = tick(turn, turn.clock()-.05, speed=0., target=-.15, angle=25.)
            assert row["curve"] == "off" and abs(row["fraction"]) <= .52
            turn.port.advance(80)
    assert err.value.code == "C1_NO_PROGRESS"


def test_curve_hold_counts_control_time(turn, monkeypatch):
    launch(turn)
    stamp = turn.clock()-.109
    tick(turn, stamp)
    deadline = turn.link._command_expires_at
    turn.port.advance(20)
    throttle = turn.link.throttle
    original = throttle.reverse_curve_fraction

    def delayed(*args, **kwargs):
        u = original(*args, **kwargs)
        turn.port.advance(7)
        return u

    monkeypatch.setattr(throttle, "reverse_curve_fraction", delayed)
    row = tick(turn, stamp)
    assert row["curve"] == "hold"
    assert turn.clock() + row["validity_ms"]/1000 <= deadline + 1e-9


def test_measured_age_pattern_from_t5(turn):
    # Dấu giờ gần đúng khôi phục từ lúc hoàn tất định vị của log 05:03:27.
    # Mỗi hàng là một vòng C1. Bảy nhịp cuối vòng trước đây bị tụt từ 66 về 52.
    groups = [
        (-.02163, [40, 90, 94, 106, 126, 138]),
        (-.03266, [68, 84, 100, 121, 136]),
        (-.02477, [63, 80, 97, 127]),
        (-.02086, [46, 68, 78, 109, 134]),
        (-.01151, [50, 58, 88, 105, 122]),
    ]
    launch(turn)
    first = turn.clock.t_ms - 40
    received = []
    for index, (speed, ages) in enumerate(groups):
        stamp = first + 100*index
        for age in ages:
            turn.port.advance(stamp + age - turn.clock.t_ms)
            received.append(tick(turn, stamp/1000., speed=speed))
    assert len(received) == 25
    assert sum(row["curve"] == "hold" for row in received) == 7
    assert all(row["fraction"] == pytest.approx(-.66) for row in received)
    turn.port.advance(15)
    assert tick(turn, (first+500)/1000., speed=-.0071)["curve"] == "off"


@pytest.mark.parametrize("change", [
    dict(speed=0.), dict(target=0.), dict(speed=-.11), dict(remaining=.20),
    dict(phase="DONE", target=0.), dict(actual=17.), dict(angle=14.9),
])
def test_same_scan_cannot_mask_a_stop_or_alignment_change(turn, change):
    launch(turn)
    stamp = turn.clock()-.109
    assert tick(turn, stamp)["curve"] == "apply"
    turn.port.advance(20)
    row = tick(turn, stamp, **change)
    assert row["curve"] == "off" and abs(row["fraction"]) <= .52
    if not change.get("target", -.1):
        assert row["fraction"] == 0


def test_new_delayed_sample_never_inherits_prior_fraction(turn):
    launch(turn)
    first = turn.clock()-.110
    assert tick(turn, first)["curve"] == "apply"
    turn.port.advance(20)
    assert tick(turn, first+.003)["curve"] == "off"
    turn.port.advance(20)
    with pytest.raises(ControlStop) as error:
        tick(turn, first)
    assert error.value.code == "STALE_POSE"


def test_same_scan_cannot_raise_or_revive_assist(turn):
    launch(turn)
    stamp = turn.clock()-.105
    high = tick(turn, stamp, angle=18.)
    turn.port.advance(20)
    held = tick(turn, stamp, angle=22.)
    assert -.66 < held["fraction"] == high["fraction"] < -.52
    turn.port.advance(10)
    assert tick(turn, stamp, angle=14.)["curve"] == "off"
    turn.port.advance(10)
    assert tick(turn, stamp, angle=22.)["curve"] == "off"


def test_missing_scan_suspends_extra_effort_until_two_consecutive_scans(turn):
    launch(turn)
    assert tick(turn, turn.clock()-.06)["curve"] == "apply"
    for _ in range(5):
        turn.port.advance(20)
        tick(turn, turn.link._speed_sample_t)
    turn.port.advance(20)
    stamp = turn.clock()-.01
    assert tick(turn, stamp)["curve"] == "off"
    for _ in range(4):
        turn.port.advance(20)
        assert tick(turn, stamp)["curve"] == "off"
    turn.port.advance(20)
    assert tick(turn, stamp+.1)["curve"] == "apply"


def test_curve_support_cannot_cross_direction_or_full_stop(turn):
    first = turn.session.trajectory.points[0]
    mixed = SimpleNamespace(points=[replace(first, segment=0, direction=1, steer=.38),
                                    replace(first, segment=1, direction=-1, steer=-.38),
                                    replace(first, segment=2, direction=-1, steer=0.)])
    assert LidarThrottle.reverse_curve_legs(mixed) == {1}
    launch(turn)
    row = tick(turn, turn.clock()-.05, remaining=.499)
    assert row["curve"] == "off"
    turn.port.advance(20)
    tick(turn, turn.clock()-.04, speed=0, target=0)
    turn.port.advance(20)
    assert tick(turn, turn.clock()-.04, speed=0)["curve"] == "off"


def test_stale_pose_stops_before_sending(turn):
    launch(turn)
    count = turn.io.stats.commands_sent
    with pytest.raises(ControlStop) as error:
        tick(turn, turn.clock() - turn.link.params.pose_age_limit_s - .001)
    assert error.value.code == "STALE_POSE"
    assert turn.io.stats.commands_sent == count


def test_smooth_angle_and_expired_command(turn):
    launch(turn)
    levels = []
    for angle in (14.8, 15., 15.2, 17., 18., 19., 21., 22.):
        turn.port.advance(20)
        levels.append(tick(turn, turn.clock()-.06, angle=angle)["fraction"])
    assert levels == sorted(levels, reverse=True)
    assert levels[0] == levels[1] == -.52 and levels[2] > -.521
    assert levels[-2:] == pytest.approx([-.66, -.66])
    turn.port.advance(101)
    with pytest.raises(ControlStop) as error:
        tick(turn, turn.clock()-.03)
    assert error.value.code == "C1_COMMAND_GAP"


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("profile", ["constant", "open", "auto", "heavy", "heavy_lead", "blocked"])
def test_quarter_turn_in_normal_parking(sign, profile):
    r = Rig(-.5, breakaway=0 if profile == "constant" else 155)
    try:
        radius = .52
        g = r.start
        parts = [(-.20, 0.), (-math.pi/2*radius, sign/radius), (-.045, 0.)]
        for dist, k in parts:
            g = integrate_bicycle(g, dist, math.atan(CFG.wheelbase*k), 1., CFG.wheelbase)
        session = r.session
        session.scenario.maneuver = wide_limits(session.scenario.bounds)
        session.scenario.goal = ParkingGoal(g)
        args = r.start, g, CFG, session.scenario.obstacles, session.scenario.bounds
        if profile == "constant":
            session.trajectory = arcs._connect(*args, parts)
        elif profile in ("open", "heavy_lead"):
            params = arcs.ArcParams("reverse", approach_m=.20, min_leg_m=LidarThrottle().launch_stop_reserve_m)
            session.trajectory = arcs.plan_reverse_corner(*args, params).trajectory
            points = session.trajectory.points
            straight = next(i for i, p in enumerate(points) if p.steer)
            assert points[straight-1].s == pytest.approx(.20)
        else:
            session.planner_params = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
            assert session.plan_sync().ok
        assert session.trajectory is not None and session.trajectory.n_cusps == 0
        if profile != "constant":
            r.turn_drag_mps = .16 if profile in ("blocked", "heavy", "heavy_lead") else .12
            assert session.trajectory.reverse_corner_reserve_m == pytest.approx(LidarThrottle().launch_stop_reserve_m)
            angles = [sign * p.steer for p in session.trajectory.points if abs(p.steer) > 1e-6]
            assert min(angles) > 0 and angles[-1] < angles[0]
            assert all(0 <= a-b <= math.radians(1.5) for a, b in zip(angles, angles[1:]))
        r.link._segment_launch = False
        r.link.parking_demo = True
        result = []
        r.link.on_trial_end = lambda report, *_: result.append(report)
        session.start_run()
        for n in range(2100):
            if profile == "blocked" and abs(r.truth.yaw - r.start.yaw) > math.radians(15):
                # Cản lớn vẫn phải đi được. Kẹt cứng giữa cung mới là ca kiểm tự dừng.
                r.frozen = True
            r.port.advance(20)
            if n % 5 == 0:
                r.scan(process=profile == "constant")
            if n % 5 == 3 and profile != "constant":
                # C1 10 Hz, công bố kết quả sau 60 ms, bộ bám vẫn chạy 50 Hz.
                r.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        r.port.advance(200)
        assert r.fw.state == State.DISARMED and r.fw.effort_permille == 0
        if profile == "blocked":
            assert r.frozen and session.state == SessionState.STOPPED and "không tiến gần" in session.stop_reason
            assert r.truth.distance_to(g) > .05
        else:
            assert session.state == SessionState.COMPLETED, session.stop_reason
            assert r.truth.distance_to(g) < .05 and abs(r.truth.heading_error_to(g)) < math.radians(5)
        if profile != "constant":
            assert result[0]["reverse_corner_reserve_m"] == pytest.approx(LidarThrottle().launch_stop_reserve_m)
            assert any(z["curve"] == "hold" for z in result[0]["control_trace"])
            for row in r.link.command_rows:
                if row["kind"] == "TRACK" and row["target_speed_mps"] < 0:
                    # Trong lúc lăn, lệnh tăng lái tối đa 1,8° so với phản hồi.
                    delta = abs(row["target_steer_deg"]) - abs(row["obs_steer_deg"])
                    assert delta <= math.degrees(CFG.max_steer_rate) * .02 + 1e-6
        assert result[0]["curve_cap"] == .66 and result[0]["curve_legs"] == [0]
        assert result[0]["disarm_ack"]
        for z in result[0]["control_trace"]:
            if z["curve"] != "off":
                assert -.66 <= z["fraction"] < 0 and z["validity_ms"] <= 100
    finally:
        r.close()


@pytest.mark.parametrize("angle", [65, 84.08, 90, 108])
@pytest.mark.parametrize("side", [-1, 1])
def test_corner_keeps_endpoint_and_respects_obstacles(angle, side):
    from autopark.domain.types import Bounds, Obstacle, Pose
    start = Pose(.3, .1, .37)
    yaw = side * math.radians(angle)
    goal = Pose(*start.to_world(-.15 - .54*math.sin(abs(yaw)), -side*.54*(1-math.cos(yaw))),
                start.yaw + yaw)
    bounds = Bounds(-2., -2., 2., 2.)
    params = arcs.ArcParams("reverse", min_leg_m=LidarThrottle().launch_stop_reserve_m)
    trajectory = arcs.plan_reverse_corner(start, goal, CFG, [], bounds, params).trajectory
    assert trajectory is not None
    assert all(p.direction == -1 and abs(p.steer) <= CFG.max_steer for p in trajectory.points)
    assert trajectory.end_pose.distance_to(goal) < 1e-5
    assert abs(trajectory.end_pose.heading_error_to(goal)) < 1e-5
    mid = trajectory.points[len(trajectory.points)//2].pose
    block = Obstacle("hộp", mid.x, mid.y, .1, .1, 0.)
    assert not arcs.plan_reverse_corner(start, goal, CFG, [block], bounds, params).ok


def test_fsd_snapshot_replays_same_corner_without_device():
    from autopark.domain.types import Pose
    from autopark.storage.run_store import _session_from_snapshot
    r = Rig(-.5)
    try:
        session = r.session
        session.scenario.maneuver = wide_limits(session.scenario.bounds)
        session.scenario.goal = ParkingGoal(Pose(*r.start.to_world(-.5266, .5302),
                                                 r.start.yaw - math.radians(84.07)))
        session.planner_params = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
        assert session.plan_sync().ok
        session.set_vehicle_link(None)
        session.start_run()
        replay = _session_from_snapshot(session.run_snapshot)
        try:
            assert replay.vehicle_link is None and replay.planner_params.prefer_reverse_corner
            assert replay.trajectory.reverse_corner_reserve_m > 0.
            assert replay.trajectory == session.trajectory
        finally:
            replay.close()
    finally:
        r.close()


def adjustment(rig, side):
    p = rig.session.trajectory.points[0]
    points = [replace(p, segment=i // 2, direction=d, steer=math.radians(a * side))
              for i, (d, a) in enumerate(((-1, 0), (-1, 13), (1, -12),
                                         (1, -12), (-1, 0), (-1, 0)))]
    rig.link.prepare_trajectory(SimpleNamespace(
        points=points, segments=((0, 1), (2, 3), (4, 5)), n_cusps=2, length=1.5))
    assert rig.link._curve_legs == {0}
    assert LidarThrottle.reverse_curve_legs(rig.link._parking_path) == {0}


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('requested,board,active', [
    (13, 13, False), (15, 16, False), (16, 15, False),
    (18, -18, False), (-18, -18, False), (19, 15.5, False),
    (18, 18, True), (19, 16.5, True), (21, 21, True),
])
def test_adjustment_curve_gate(turn, side, requested, board, active):
    adjustment(turn, side)
    launch(turn, 13 * side)
    stamp = turn.clock() - .105
    row = tick(turn, stamp, angle=requested * side, actual=board * side)
    assert row['curve'] == ('apply' if active else 'off')
    if active:
        assert -.66 <= row['fraction'] < row['tracking']
        assert row['validity_ms'] <= 100
        deadline = turn.link._command_expires_at
        turn.port.advance(20)
        held = tick(turn, stamp, angle=requested * side, actual=board * side)
        assert held['curve'] == 'hold'
        assert held['fraction'] >= row['fraction']
        assert turn.link._command_expires_at <= deadline + 1e-9
    else:
        assert abs(row['fraction']) <= .52


@pytest.mark.parametrize('index,reserve', [(0, .12), (1, .24)])
def test_adjustment_obstacle_before_update(turn, monkeypatch, index, reserve):
    from autopark.application import fsd_vehicle_link as fsd
    from autopark.control.tracker import TrackerOutput

    adjustment(turn, 1)
    link = turn.link
    # Vào trạng thái bám mà không tạo dư hạn dự phòng khởi hành.
    tick(turn, turn.clock() - .06, speed=-.04, remaining=.5, angle=13)
    turn.port.advance(20)
    out = TrackerOutput(-.1, math.radians(18), 0, index, .47,
                        0., 0., None, False, 'TRACK')
    obs = SimpleNamespace(speed=-.04, steer=out.target_steer)
    before = turn.io.stats.commands_sent

    def blocked(scan, mount, body, sweep, observed, **kwargs):
        assert sweep.target_speed == pytest.approx(-reserve)
        return SimpleNamespace(code='C1_BLOCKED', message='Có vật cản')

    monkeypatch.setattr(fsd, 'check_c1_corridor', blocked)
    monkeypatch.setattr(link.throttle, 'update',
                        lambda *a, **k: pytest.fail('Tính ga trước kiểm vật cản'))
    assert link.command(turn.clock(), out, obs).code == 'C1_BLOCKED'
    assert turn.io.stats.commands_sent == before
