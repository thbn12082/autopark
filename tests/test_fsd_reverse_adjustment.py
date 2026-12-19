"""Đích C1 ngày 17/12, bo giả 1.13 và cảm biến tổng hợp, không dùng thiết bị."""
import math

import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.tracker import TrajectoryTracker
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, ParkingSlot, Pose, Scenario, VehicleState
from autopark.planning import cand_maneuver_arcs as arcs, portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import CFG, Rig


def goal_from(start, side=1):
    # Tâm trục sau của xe đích, tọa độ tương đối trên bản đồ lúc 05:29.
    return Pose(*start.to_world(-.681634, side * .498668), start.yaw - side * math.radians(93.23975))


def proposed(start, obstacles=()):
    return arcs.plan_reverse_adjustment(
        start, goal_from(start), CFG, list(obstacles), Bounds(-2., -2., 2., 2.),
        arcs.ArcParams("reverse_entry", min_leg_m=LidarThrottle().launch_stop_reserve_m))


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("angle", [85., 90., 95.])
def test_short_turn_respects_launch_and_swept_body(side, angle):
    start = Pose(.1, -.05, -.4)
    goal = Pose(*start.to_world(.36, side*.36), start.yaw + side*math.radians(angle))
    bounds = Bounds(-2., -2., 2., 2.)
    cfg = CFG
    reserve = LidarThrottle().launch_stop_reserve_m
    params = arcs.ArcParams("compact_corner", min_leg_m=reserve)
    path = arcs.plan_compact_corner(start, goal, cfg, [], bounds, params).trajectory
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5
    assert [path.points[a].direction for a, _ in path.segments] == [-1, 1, -1]
    assert all(path.points[b].s - path.points[a].s > reserve for a, b in path.segments)
    wall = Obstacle("chắn đường lùi", *start.to_world(-.17, 0.), .04, 1., start.yaw)
    assert not arcs.plan_compact_corner(start, goal, cfg, [wall], bounds, params).ok
    assert not arcs.plan_compact_corner(start, goal, cfg, [], bounds,
                                        arcs.ArcParams("reverse", min_leg_m=reserve)).ok


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("entry", [-1, 1])
def test_perpendicular_slot_reserves_each_leg_and_ends_in_selected_gear(side, entry):
    start = Pose(.1, -.1, .17)
    goal = Pose(*start.to_world(.34, side*.64), start.yaw + entry*side*math.pi/2)
    reserve = LidarThrottle().launch_stop_reserve_m + .01
    params = arcs.ParkingArcParams(reserve, entry_direction=entry)
    result = arcs.plan_parking_arcs(start, goal, CFG, [], Bounds(-2., -2., 2., 2.), params)
    assert result.ok, result.message
    path = result.trajectory
    assert path.points[-1].direction == entry
    assert all(path.points[b].s - path.points[a].s > reserve for a, b in path.segments)
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("entry", [-1, 1])
@pytest.mark.parametrize("angle", [86., 90., 94.])
def test_perpendicular_alignment_keeps_dragged_target_and_clear_straight_tail(side, entry, angle):
    start = Pose(.03, .04, 2.36)
    goal = Pose(*start.to_world(.34, side*(.71 - entry*.10)), start.yaw + side*entry*math.radians(angle))
    reserve = LidarThrottle().launch_stop_reserve_m + .01
    params = arcs.ParkingArcParams(reserve, entry_direction=entry)
    bounds = Bounds(-2., -2., 2., 2.)
    result = arcs.plan_perpendicular(start, goal, CFG, [], bounds, params)
    assert result.ok, result.message
    path = result.trajectory
    assert path.end_pose.distance_to(goal) < 1e-5 and abs(path.end_pose.heading_error_to(goal)) < 1e-5
    assert all(path.points[b].s - path.points[a].s > reserve for a, b in path.segments)
    assert all(abs(p.steer) <= CFG.max_steer for p in path.points)
    assert path.points[-1].direction == entry
    assert all(abs(p.steer) < 1e-6 for p in path.points if path.length - p.s < CFG.length - 1e-5)
    if entry > 0:
        assert [path.points[a].direction for a, _ in path.segments] == [1, -1, 1]
        assert path.segment_points(0)[-1].steer == 0.
    # Tường giữa đường cách xa cả hai tư thế. Không được ghép đoạn
    # trả lái vào sau bước kiểm va chạm.
    wall = Obstacle("tường chắn", *start.to_world(0., side*.38), 3., .04, start.yaw)
    blocked = arcs.plan_perpendicular(start, goal, CFG, [wall], bounds, params)
    assert not blocked.ok


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("delta", [-.02, 0., .02])
def test_parallel_with_reduced_response_has_clear_approach_and_one_correction(side, delta):
    start = Pose(.1, -.1, 2.85)
    goal = Pose(*start.to_world(-.80, side*.32), start.yaw+delta)
    reserve = LidarThrottle().launch_stop_reserve_m
    params = arcs.ParallelParams(reserve, .67, LidarThrottle.CURVE_MIN_STEER)
    bounds = Bounds(-2., -2., 2., 2.)
    result = arcs.plan_parallel_correction(start, goal, CFG, [], bounds, params)
    assert result.ok
    path = result.trajectory
    assert [path.points[a].direction for a, _ in path.segments] == [-1, 1]
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5
    assert all(path.points[b].s - path.points[a].s > reserve+.01 for a,b in path.segments)
    assert all(abs(math.tan(p.steer)) <= .67*math.tan(CFG.max_steer) for p in path.points)
    first = path.segment_points(0)
    assert first[-1].s - max(p.s for p in first if abs(p.steer)>1e-6) > reserve
    wall = Obstacle("chắn ngang", *start.to_world(-.4, 0.), .05, 2., start.yaw)
    assert not arcs.plan_parallel_correction(start, goal, CFG, [wall], bounds, params).ok


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("gain", [.65, .68, .74, .80, 1.])
def test_parallel_near_full_lock_avoids_short_first_leg(side, gain):
    # Khe do C1 tổng hợp tìm được. Với hệ số 0,68, hai cung dùng gần hết
    # lái, phương án lưới trước đây đòi tiến 3,94 cm rồi mới lùi vào ô.
    start = Pose(0., 0., 0.)
    goal = Pose(-.794453, side*.275902, -side*.003375)
    slot = ParkingSlot(*goal.to_world(.1, 0.), goal.yaw, .414, .24)
    boxes = [Obstacle(str(x), x, side*.32, .2, .15, 0.) for x in (-1.29, -.11)]
    bounds = Bounds(-2., -2., 2., 2.)
    scene = Scenario("Ô C1", bounds, start, ParkingGoal(goal), boxes, maneuver=wide_limits(bounds))
    params = portfolio.PortfolioParams(verify_scenario=scene, prefer_aligned=True, goal_slot=slot,
                                       prefer_reverse_corner=True, steering_gain=gain)
    result = portfolio.plan(start, goal, CFG, boxes, bounds, params)
    assert result.ok, result.message
    path = result.trajectory
    assert path.end_pose.distance_to(goal) < 1e-5 and abs(path.end_pose.heading_error_to(goal)) < 1e-5
    reserve = LidarThrottle().launch_stop_reserve_m
    assert all(path.points[b].s - path.points[a].s > reserve + .01 for a, b in path.segments)
    assert [path.points[a].direction for a, _ in path.segments] == ([-1, 1] if gain <= .74 else [-1])


def test_reverse_only_does_not_use_parallel_correction(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Không được thêm chặng tiến khi người dùng yêu cầu chỉ lùi")
    monkeypatch.setattr(arcs, "plan_parallel_correction", forbidden)
    start = Pose(0., 0., 0.)
    params = portfolio.PortfolioParams(steering_gain=.67, prefer_aligned=True, route_intent="reverse",
                                       time_limit=.5)
    result = portfolio.plan(start, Pose(-.8, .32, 0.), CFG, [], Bounds(-2., -2., 2., 2.), params)
    assert not result.ok or all(pt.direction == -1 for pt in result.trajectory.points)


@pytest.mark.parametrize("intent,limit", [(None, 1), ("forward", 2), ("reverse", 2)])
def test_near_heading_change_does_not_override_gear_limits(monkeypatch, intent, limit):
    def forbidden(*args, **kwargs):
        pytest.fail("Không được thêm hai lần đổi chiều khi bài đã giới hạn")
    monkeypatch.setattr(arcs, "plan_balanced", forbidden)
    original = arcs.plan

    def checked(*args, **kwargs):
        assert kwargs["params"].intent != "two_changes"
        return original(*args, **kwargs)
    monkeypatch.setattr(arcs, "plan", checked)
    start = Pose(0., 0., 0.)
    goal = Pose(.11, .026, math.radians(41))
    params = portfolio.PortfolioParams(steering_gain=.68, prefer_aligned=True, max_cusps=limit,
                                       route_intent=intent, time_limit=.5)
    result = portfolio.plan(start, goal, CFG, [], Bounds(-2., -2., 2., 2.), params)
    if result.ok:
        assert result.trajectory.n_cusps <= limit
        if intent:
            assert all(p.direction == (1 if intent == "forward" else -1) for p in result.trajectory.points)


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("offset,angle", [(-.0064, -.03385), (.028, 2.), (-.01, 1.), (.08185, -3.975)])
def test_nearly_aligned_bay_does_not_snap_to_full_lock_at_stop(direction, offset, angle):
    start = Pose(.04, -.1, 3.14)
    goal = Pose(*start.to_world(direction*.665, offset), start.yaw - direction*math.radians(angle))
    intent = "forward_entry" if direction == 1 else "reverse_entry"
    result = arcs.plan(start, goal, CFG, [], Bounds(-2., -2., 2., 2.), arcs.ArcParams(intent))
    assert result.ok
    path = result.trajectory
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5
    assert all(pt.direction == direction and abs(pt.steer) <= math.radians(10) for pt in path.points)
    opposite = "reverse_entry" if direction == 1 else "forward_entry"
    assert not arcs.plan(start, goal, CFG, [], Bounds(-2., -2., 2., 2.), arcs.ArcParams(opposite)).ok


@pytest.mark.parametrize("side", [-1, 1])
def test_measured_corner_reserves_steering_and_does_not_change_cfg(side):
    start = Pose(0., 0., .2)
    bounds = Bounds(-2., -2., 2., 2.)
    goal = Pose(*start.to_world(.36, side*.36), start.yaw + side*math.pi/2)
    gain = .66
    before = CFG.to_dict()
    scene = Scenario("C1", bounds, start, ParkingGoal(goal), maneuver=wide_limits(bounds))
    params = portfolio.PortfolioParams(steering_gain=gain, prefer_reverse_corner=True, verify_scenario=scene)
    result = portfolio.plan(start, goal, CFG, [], bounds, params)
    assert result.ok, result.message
    tr = result.trajectory
    assert [tr.points[a].direction for a, _ in tr.segments] == [-1, 1, -1]
    assert max(abs(math.tan(p.steer)) for p in tr.points) < gain * math.tan(CFG.max_steer)
    assert CFG.to_dict() == before
    assert tr.end_pose.distance_to(goal) < 1e-5 and abs(tr.end_pose.heading_error_to(goal)) < 1e-5


def test_adjustment_keeps_exact_goal_and_checks_obstacles():
    start = Pose(0., 0., .32)
    tr = proposed(start).trajectory
    assert tr.n_cusps == 2
    assert tr.end_pose.distance_to(goal_from(start)) < 1e-5
    assert abs(tr.end_pose.heading_error_to(goal_from(start))) < 1e-5
    assert [tr.points[a].direction for a, b in tr.segments] == [-1, 1, -1]
    assert max(abs(pt.steer) for pt in tr.points) <= math.radians(16.)
    assert min(tr.points[b].s - tr.points[a].s for a, b in tr.segments) > .26
    assert all(pt.steer == 0 for pt in tr.segment_points(2))
    wall = Obstacle("vách", *start.to_world(-.34, 0.), .08, 2., start.yaw)
    assert not proposed(start, [wall]).ok


@pytest.mark.parametrize("side", [-1, 1])
def test_lateral_replan_after_stall(side):
    start = Pose(.1, -.1, .17)
    goal = Pose(*start.to_world(.035079, side*.334452), start.yaw - side*math.radians(61.7458))
    bounds = Bounds(-2., -2., 2., 2.)
    reserve = LidarThrottle().launch_stop_reserve_m
    params = arcs.ArcParams("reverse_entry", min_leg_m=reserve)
    result = arcs.plan_reverse_adjustment(start, goal, CFG, [], bounds, params)
    assert result.ok
    tr = result.trajectory
    assert tr.end_pose.distance_to(goal) < 1e-5 and abs(tr.end_pose.heading_error_to(goal)) < 1e-5
    assert [tr.points[a].direction for a, _ in tr.segments] == [-1, 1, -1]
    assert tr.reverse_corner_reserve_m == reserve
    first = tr.segment_points(0)
    assert first[-1].s == pytest.approx(.344, abs=.003)
    assert max(abs(pt.steer) for pt in first) <= math.radians(10.75) + 1e-9
    assert max(abs(pt.steer) for pt in tr.points) <= math.radians(11.5) + 1e-9
    last_curve = max(pt.s for pt in first if abs(pt.steer) > 1e-6)
    assert first[-1].s - last_curve >= reserve - 1e-6
    assert max(pt.v for pt in first) == pytest.approx(.12)
    assert all(pt.v <= .10 for pt in tr.points if pt.segment or abs(pt.steer) < 1e-6)
    for a, b in zip(first, first[1:]):
        assert -CFG.max_decel - 1e-6 <= (b.v**2 - a.v**2)/(2*(b.s-a.s)) <= CFG.max_accel + 1e-6
    wall = Obstacle("vách", *start.to_world(-.28, 0.), .06, .8, start.yaw)
    assert not arcs.plan_reverse_adjustment(start, goal, CFG, [wall], bounds, params).ok
    only_back = arcs.ArcParams("reverse", min_leg_m=reserve)
    assert not arcs.plan_reverse_adjustment(start, goal, CFG, [], bounds, only_back).ok


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("angle", [89., 90., 90.01, 91.])
def test_free_perpendicular_drag_keeps_exact_heading(side, angle):
    start = Pose(0., 0., .22)
    goal = Pose(*start.to_world(.45, side*.65), start.yaw - side*math.radians(angle))
    # Giống scenario_from_map của FSD, dùng giới hạn của toàn bản đồ C1.
    bounds = Bounds(-2., -2., 2., 2.)
    scene = Scenario("C1", bounds, start, ParkingGoal(goal), maneuver=wide_limits(bounds))
    params = portfolio.PortfolioParams(prefer_reverse_corner=True, verify_scenario=scene)
    result = portfolio.plan(start, goal, CFG, [], bounds, params)
    assert result.ok, result.message
    path = result.trajectory
    assert [path.points[a].direction for a, _ in path.segments] == [1, -1]
    assert path.reverse_corner_reserve_m == LidarThrottle().launch_stop_reserve_m
    assert path.end_pose.distance_to(goal) < 1e-5
    assert abs(path.end_pose.heading_error_to(goal)) < 1e-5


@pytest.mark.parametrize("ahead", [True, False])
def test_explicit_reverse_only_never_requests_adjustment(monkeypatch, ahead):
    def forbidden(*args, **kwargs):
        pytest.fail("Bài chỉ lùi không được chèn chặng tiến")
    monkeypatch.setattr(arcs, "plan_reverse_adjustment", forbidden)
    monkeypatch.setattr(arcs, "plan_forward_setup", forbidden)
    start = Pose(0., 0., 0.)
    params = portfolio.PortfolioParams(prefer_reverse_corner=True, route_intent="reverse", time_limit=.5)
    goal = Pose(.45, .65, -math.pi/2) if ahead else goal_from(start)
    result = portfolio.plan(start, goal, CFG, [], Bounds(-2., -2., 2., 2.), params)
    assert not result.ok or all(pt.direction == -1 for pt in result.trajectory.points)


@pytest.mark.parametrize("drift,accepted", [(.027, True), (.035, False)])
def test_wait_for_standstill_at_cusp_even_when_c1_projection_changes(drift, accepted):
    r = Rig()
    try:
        tr = proposed(r.start).trajectory
        tracker = TrajectoryTracker(tr, CFG, r.session.effective_tracker_params())
        a, b = tr.segments[0]
        for pt in tr.points[a:b-3]:
            tracker.update(VehicleState(pt.pose, -.06, pt.steer, pt.s * 10))
        end = tr.points[b]
        def near(gap, speed, t):
            pose = Pose(*end.pose.to_world(gap, 0.), end.pose.yaw)
            return tracker.update(VehicleState(pose, speed, end.steer, t))
        assert near(.024, -.04, 11.).phase == "STOP_AT_CUSP"
        assert near(drift, -.01, 11.1).target_speed == 0.
        out = near(drift, 0., 11.2)
        assert out.target_speed == 0.
        if accepted:
            assert tracker.segment == 1 and not tracker.failed
            pt = tr.points[tr.segments[1][0]]
            assert tracker.update(VehicleState(pt.pose, 0., pt.steer, 12.)).target_speed > 0
        else:
            assert tracker.failed and out.phase == "CUSP_POSE_ERROR"
    finally:
        r.close()


class SteeringLoadRig(Rig):
    def _tick(self, ms):
        self.breakaway = 165 if self.fw.effort_permille < 0 else 135
        return super()._tick(ms)


@pytest.mark.parametrize("side,drag", [(1, .12), (-1, .16)])
def test_tight_reverse_with_load_and_60ms_c1_delay(side, drag):
    r = SteeringLoadRig(-.50)
    try:
        session = r.session
        goal = goal_from(r.start, side)
        session.scenario.goal = ParkingGoal(goal)
        session.scenario.maneuver = wide_limits(session.scenario.bounds)
        session.planner_params = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
        assert session.plan_sync().ok
        tr = session.trajectory
        assert [tr.points[a].direction for a, _ in tr.segments] == [-1, 1, -1]
        assert min(tr.points[b].s - tr.points[a].s for a, b in tr.segments) > .26
        r.link._segment_launch = False
        r.link.parking_demo = True
        r.turn_drag_mps = drag
        result = []
        r.link.on_trial_end = lambda report, *_: result.append(report)
        session.start_run()
        for n in range(1600):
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
        assert r.truth.distance_to(goal) < .05 and abs(r.truth.heading_error_to(goal)) < math.radians(5)
        assert r.fw.state == State.DISARMED and r.fw.effort_permille == 0 and result[0]["disarm_ack"]
        sent = [p for p in FrameParser().feed(b"".join(r.port.written)) if isinstance(p, Command) and p.enable]
        assert all(-175 <= p.speed_mm_s <= 150 for p in sent)
        assert all(p.validity_ms <= 100 for p in sent if abs(p.speed_mm_s) > 130)
        assert [row["segment"] for row in r.link.command_rows if row.get("phase") == "TRACK"
                and row["target_speed_mps"]][-1] == 2
    finally:
        r.close()
