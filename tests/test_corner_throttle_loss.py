"""Hụt lực ở lượt tối 17/12. Dùng C1 ghi lại và bo giả, không mở kết nối xe."""
from dataclasses import replace
import math
from types import SimpleNamespace

import pytest

from autopark.application.fsd_vehicle_link import POSE_OK
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose
from tests.test_reverse_curve_control import tick, turn
from tests.test_reverse_friction_0955 import drive_bend


ANGLES = (15.2, 16., 17., 17.8, 18., 19., 20., 21., 22., 24., 25.)


def _start_turn(rig, angle=21.):
    tick(rig, rig.clock()-.10, speed=0., target=-.03, remaining=.71, angle=angle)
    rig.port.advance(60)
    tick(rig, rig.clock()-.05, speed=-.08, remaining=.69, angle=angle)
    rig.port.advance(60)
    tick(rig, rig.clock()-.11, speed=-.08, remaining=.69, angle=angle)
    rig.port.advance(40)


def _scan(rig, t, pose, velocity, request, board, remaining=.57):
    rig.link._raw_observation = SimpleNamespace(
        t=t, status=POSE_OK, longitudinal_mps=velocity, pose=pose)
    return tick(rig, t, speed=velocity, remaining=remaining, angle=request, actual=board)


@pytest.mark.parametrize("side", [-1, 1])
def test_sudden_load_before_stall_at_205150(turn, side):
    # Lượt 20:51:50. Góc và tốc độ làm tròn theo log, phản chiếu thêm phía đối diện.
    if side < 0:
        path = turn.link._parking_path
        turn.link.prepare_trajectory(replace(path, points=[replace(p, steer=-p.steer) for p in path.points]))
    _start_turn(turn, side * 18.)
    a = Pose(-.302797, side * -.037722, math.radians(side * -.8603))
    b = Pose(-.306563, side * -.037556, math.radians(side * -1.0250))
    stamp = turn.clock() - .052
    for _ in range(5):
        row = _scan(turn, stamp, a, -.112, side * 18.5, side * 18.3)
        assert row["turn_extra"] == 0. and abs(row["fraction"]) <= .52
        turn.port.advance(20)
    for k in range(5):
        row = _scan(turn, stamp + .100437, b, -.057, side * 17.8, side * 18.5)
        assert row["fraction"] == pytest.approx(-.66)
        assert row["turn_extra"] > .07 and row["validity_ms"] <= 100
        if k == 3:
            deadline = turn.link._command_expires_at
        if k == 4:
            assert row["curve"] == "hold" and turn.link._command_expires_at <= deadline + 1e-9
        turn.port.advance(20)
    row = _scan(turn, stamp + .200827, Pose(-.306396, side * -.036649, 0.), -.048,
                side * 17.6, side * 17.8)
    assert row["turn_extra"] == 0.
    turn.port.advance(20)
    row = _scan(turn, stamp + .200827, b, 0., side * 17.6, side * 17.8)
    assert row["curve"] == "off" and abs(row["fraction"]) <= .52


def test_s_curve_unwinding_at_205119(turn):
    _start_turn(turn)
    stamp = turn.clock() - .046
    a = Pose(-.742952, -.035156, math.radians(-9.5926))
    b = Pose(-.746926, -.034526, math.radians(-9.9037))
    for _ in range(5):
        _scan(turn, stamp, a, -.087, 21., 21., .535)
        turn.port.advance(20)
    for request, board in [(19.2, 21.), (17.5, 19.3), (15.7, 17.5)]:
        row = _scan(turn, stamp + .100415, b, -.076, request, board, .531)
        assert -.66 <= row["fraction"] <= -.62 and row["turn_extra"] > 0.
        turn.port.advance(20)


@pytest.mark.parametrize("side", [-1, 1])
def test_reverse_recovery_does_not_keep_boost_until_filter_catches_up(turn, side):
    if side < 0:
        path = turn.link._parking_path
        turn.link.prepare_trajectory(replace(path, points=[replace(p, steer=-p.steer) for p in path.points]))
    _start_turn(turn, side*21.)
    stamp = turn.clock() - .045
    for _ in range(5):
        _scan(turn, stamp, Pose(0., 0., 0.), -.046, side*21., side*21.)
        turn.port.advance(20)
    for _ in range(5):
        row = _scan(turn, stamp+.1, Pose(-.007, 0., 0.), -.048, side*21., side*21.)
        assert row["turn_relief"] == 0.
        turn.port.advance(20)
    for _ in range(5):
        row = _scan(turn, stamp+.2, Pose(-.018, 0., 0.), -.050, side*21., side*21.)
        assert row["turn_relief"] == pytest.approx(.05)
        assert row["turn_extra"] == 0. and -.66 < row["fraction"] < row["tracking"]
        assert row["validity_ms"] <= 100
        turn.port.advance(20)


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("angle", ANGLES)
def test_load_step_with_recovery_feedback(angle, side):
    # Cùng mô hình tải cho hai chiều cua. Xe kẹt vẫn phải dừng.
    angle *= side
    for load in (0., 5., 10.):
        assert drive_bend(True, load=load, angle=angle, feedback=True)[0] == "pass"
    assert drive_bend(True, load=20., angle=angle, feedback=True)[0] == "C1_NO_PROGRESS"
    assert drive_bend(True, angle=angle, jam=True, feedback=True)[:3] == ("C1_NO_PROGRESS", 132., 1.)


@pytest.mark.parametrize("wide", [False, True])
@pytest.mark.parametrize("angle", ANGLES)
def test_load_sweep_preserves_existing_successes(angle, wide, request):
    # Một bước tăng lực cản ở 23 cm. So sánh cùng đầu vào, không học lại
    # hệ số theo góc. Tải quá lớn phải được ghi đúng là dừng, không tính đạt.
    loads = (0., 2., 4., 5., 6., 7., 8., 9., 9.5, 10., 11., 12., 13., 14., 16., 20.)
    for load in loads:
        old = drive_bend(wide, load, angle=angle)
        new = drive_bend(wide, load, angle=angle, feedback=True)
        request.node.user_properties.append((f"load_{load:g}", f"{old[0]}->{new[0]}"))
        if old[0] == "pass":
            assert new[0] == "pass", (load, old, new)
        if new[0] == "pass":
            assert new[1] >= 330.
        else:
            assert new[0] == "C1_NO_PROGRESS" or new[0] == old[0] == "time_limit"
        assert new[3] <= .66


@pytest.mark.parametrize("change", ["wrong", "side", "still", "gap", "late", "neutral", "overshoot",
                                    "no_pose", "steer", "sign", "brake", "lower", "stopped", "faster",
                                    "small_error", "gentle"])
@pytest.mark.parametrize("direction", [-1, 1])
def test_no_extra_on_invalid_pair_or_no_loss(change, direction):
    ctl = LidarThrottle.parking((direction,))
    ctl.update(.10*direction, .08*direction, .72, 0., stationary=False, speed_sample_t=0.)
    prev_angle = .23 if change == "gentle" else .32
    ctl.update(.10*direction, .11*direction, .68, .14, stationary=False, speed_sample_t=.10,
               launch_sample_t=.10, turn_steer=prev_angle, raw_pose=Pose(0., 0., 0.))
    stamp = .27 if change == "gap" else .20
    now = stamp + (.13 if change == "late" else .04)
    pose = {"wrong": Pose(-.004*direction, 0., 0.), "side": Pose(.004*direction, .01, 0.),
            "still": Pose(0., 0., 0.), "no_pose": None}.get(change, Pose(.004*direction, 0., 0.))
    speed = direction * {"stopped": 0., "overshoot": .105, "small_error": .094}.get(change, .06)
    if change == "faster":
        pose = Pose(.008*direction, 0., 0.)
    angle = {"steer": .08, "sign": -.32}.get(change, prev_angle)
    left = .19 if change == "brake" else .67
    target = direction * (.09 if change == "lower" else .10)
    u = ctl.update(target, speed, left, now, stationary=not speed, speed_sample_t=stamp,
                   launch_sample_t=stamp, turn_steer=angle, raw_pose=pose, neutral_feedback=change == "neutral")
    if direction < 0:
        ctl.reverse_curve_fraction(u, target, speed, angle, left, now, stamp, raw_pose=pose)
    assert ctl.turn_extra == 0.


def test_forward_turn_stays_inside_normal_tracking_cap():
    ctl = LidarThrottle.parking((1, -1))
    ctl.update(.15, .08, .72, 0., stationary=False, speed_sample_t=0.)
    for t, x, speed in [(.1, 0., .102), (.2, .006, .088)]:
        u = ctl.update(.15, speed, .68-x, t+.04, stationary=False, speed_sample_t=t,
                       launch_sample_t=t, turn_steer=.43, raw_pose=Pose(x, 0., 0.))
    assert ctl.turn_extra > 0. and .50 < u <= .52


@pytest.mark.parametrize("direction", [-1, 1])
def test_slow_processing_keeps_only_the_reference_pose(direction):
    # Lúc 20:54:54, lần đọc cuối cùng của cùng vòng C1 đã trễ 169 ms.
    ctl = LidarThrottle.parking((direction,))
    ctl.update(.12*direction, .08*direction, .80, 0., stationary=False, speed_sample_t=0.)

    def advance(t, age, x, speed):
        pose = Pose(direction*x, 0., 0.)
        u = ctl.update(.12*direction, direction*speed, .75-x, t+age, stationary=False,
                       speed_sample_t=t, turn_steer=.40, raw_pose=pose)
        if direction < 0:
            u = ctl.reverse_curve_fraction(u, -.12, -speed, .40, .75-x, t+age, t, raw_pose=pose)
        return abs(u)

    advance(.1, .105, .01, .103)
    assert advance(.1, .182, .01, .103) <= .52
    assert advance(.2, .094, .017, .099) > (.52 if direction < 0 else .49)
    assert ctl.turn_extra > 0.
    assert advance(.2, .169, .017, .099) <= .52 and ctl.turn_extra == 0.
    assert advance(.4, .07, .028, .088) <= (.66 if direction < 0 else .52)
    assert ctl.turn_extra == 0.


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("nominal", [10.75, 13.5])
def test_turn_position_in_custom_path_does_not_change_load_window(turn, side, nominal):
    # Cùng cung lùi ở đầu, giữa hoặc cuối, kèm một cung gắt ở chặng khác.
    base = turn.link._parking_path.points[0]
    points = []
    segments = []
    for i, angle in enumerate((nominal, 18., 22., -18., nominal, 18., nominal)):
        a = len(points)
        for ds, steer in ((0., 0.), (.1, angle), (.2, angle), (.5, 0.)):
            points.append(replace(base, segment=i, s=.5*i+ds, direction=1 if i%2 else -1,
                                  steer=math.radians(side*steer)))
        segments.append((a, len(points)-1))
    path = SimpleNamespace(points=points, segments=segments, n_cusps=6, length=3.5,
                           reverse_corner_reserve_m=LidarThrottle().launch_stop_reserve_m)
    turn.link.prepare_trajectory(path)
    assert turn.link._curve_legs == {0, 2, 4, 6}
    obs = SimpleNamespace(steer=math.radians(side*18))
    for leg in (0, 4, 6):
        out = SimpleNamespace(segment=leg, index=segments[leg][0]+1, target_speed=-.10,
                              target_steer=obs.steer, distance_to_end=.4)
        assert turn.link._curve_window(out, obs)
        out.index -= 1
        assert not turn.link._curve_window(out, obs)
        out.index += 1
        out.target_steer = -obs.steer
        assert not turn.link._curve_window(out, obs)
        out.target_steer = obs.steer
        out.distance_to_end = .19
        assert not turn.link._curve_window(out, obs)
