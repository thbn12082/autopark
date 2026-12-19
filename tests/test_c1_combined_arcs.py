"""Closed-loop alternating arcs with synthetic C1 and firmware 1.13."""

import math

import pytest

from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import ParkingGoal
from autopark.planning.trajectory import build_trajectory
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import CFG, Rig, check_assisted_command


LAUNCH = {1: round(250 * LidarThrottle.FORWARD_START), -1: -round(250 * LidarThrottle.REVERSE_START)}


def _arcs(rig, directions, side, angle=math.radians(18)):
    pose = rig.start
    points = []
    for leg, direction in enumerate(directions):
        steer = side * (-1) ** leg * angle
        points.append((pose, direction, steer))
        for _ in range((40, 35, 37)[leg]):
            pose = integrate_bicycle(pose, direction * .1, steer, .1, CFG.wheelbase)
            points.append((pose, direction, steer))
    rig.session.scenario.goal = ParkingGoal(pose)
    return build_trajectory(points, pose, CFG, .12, .08)


def _check_efforts(rig, directions):
    signs = []
    zeros = 0
    for tick, effort in enumerate(rig.efforts):
        assert LAUNCH[-1] <= effort <= LAUNCH[1], (tick, effort)
        if not effort:
            zeros += 1
            continue
        if not signs or signs[-1] * effort < 0:
            if signs:
                assert zeros >= 20, (tick, zeros, signs, effort)
            signs.append(1 if effort > 0 else -1)
        zeros = 0
    assert tuple(signs) == directions


def _check_commands(rig, directions, side):
    packets = FrameParser().feed(b"".join(rig.port.written))
    sent = {p.sequence: p for p in packets if isinstance(p, Command) and p.enable}
    assert sent
    for msg in sent.values():
        assert LAUNCH[-1] <= msg.speed_mm_s <= LAUNCH[1] and msg.speed_mm_s % 25 == 0
        if abs(msg.speed_mm_s) > 125:
            assert 0 < msg.validity_ms <= 100

    rows = {r["seq"]: r for r in rig.link.command_rows
            if r["kind"] == "TRACK" and r["sent"]}
    starts, rolling, braked = {}, set(), set()
    for trace in rig.link._control_trace:
        seq, leg = trace["seq"], trace["segment"]
        msg = sent[seq]
        speed = msg.speed_mm_s
        assert speed == round(trace["fraction"] * 250), trace
        mode = trace.get("curve_mode")
        if mode in ("brake", "coast", "wait_fresh"):
            assert speed == 0, (trace, msg)
        if mode == "brake" and leg in rolling:
            if directions[leg] * rows[seq]["obs_speed_mps"] > .01:
                braked.add(leg)
        if not speed:
            continue
        row = rows[seq]
        direction = directions[leg]
        assert row["phase"] == "TRACK" and row["segment"] == leg, row
        assert direction * speed > 0 and direction * row["target_speed_mps"] > 0, row
        if abs(speed) > 130:
            check_assisted_command(row, msg)
        if leg not in starts or abs(speed) > round(LidarThrottle.TRACKING_CAP * 250):
            assert trace["throttle_mode"] == "launch" and not trace["confirmed_rolling"], trace
            starts.setdefault(leg, speed)
        if trace["confirmed_rolling"] and abs(row["obs_speed_mps"]) > .01:
            assert direction * row["obs_speed_mps"] > 0, row
            turn = side * (-1) ** leg
            if min(turn * row[k] for k in ("obs_steer_deg", "target_steer_deg")) >= 10:
                rolling.add(leg)
    assert starts == {i: LAUNCH[d] for i, d in enumerate(directions)}
    assert rolling == set(range(len(directions))), rolling
    assert braked, "No zero-effort brake packet while C1 still measured signed motion"


@pytest.mark.parametrize("directions", [(1, -1), (-1, 1, -1)], ids=["FR", "RFR"])
@pytest.mark.parametrize("side", [1, -1], ids=["left", "right"])
def test_c1_combined_arcs(directions, side):
    rig = Rig(breakaway=145)
    try:
        link, session = rig.link, rig.session
        link.local_pi = link.parking_demo = True
        link.start_permitted = lambda: True
        link.on_trial_end = lambda *_: None
        approved = session.trajectory = _arcs(rig, directions, side)
        original = tuple(approved.points)
        fixed = rig.source.estimator.lmap
        assert not fixed.states.flags.writeable
        assert rig.source.estimator.landmarks is None
        session.start_run()
        for tick in range(1100):
            rig.port.advance(20)
            if tick % 5 == 0:
                rig.scan()
            session.advance(.02)
            assert rig.source.estimator.lmap is fixed and session.trajectory is approved
            if not session.simulating:
                break
        assert session.state == SessionState.COMPLETED, (
            session.state, session.stop_reason, session.world.time, link._active_leg,
            [e.code for e in session.safety_events], rig.truth,
            list(link._control_trace)[-3:],
        )
        assert tuple(approved.points) == original
        assert rig.fw.state == State.DISARMED and rig.fw.rejects == 0
        for _ in range(20):
            previous = rig.fw.effort_permille
            rig.port.advance(10)
            assert previous * rig.fw.effort_permille >= 0
            assert abs(rig.fw.effort_permille) <= abs(previous)
        assert rig.fw.effort_permille == 0 and rig.io.latest().speed_mps is None
        goal = session.scenario.goal
        assert rig.truth.distance_to(goal.pose) <= goal.tolerance_xy, (rig.truth, goal)
        assert abs(rig.truth.heading_error_to(goal.pose)) <= math.radians(5), (rig.truth, goal)
        _check_efforts(rig, directions)
        _check_commands(rig, directions, side)
    finally:
        rig.close()

@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("angle", [.18, -.18, .12, -.12])
def test_three_arcs_with_delayed_scan_and_measured_gains(monkeypatch, sign, angle):
    """C1 10 Hz, chậm 60 ms, đáp ứng trái/phải như bản ghi 13:48:04."""
    import json
    from autopark.storage import drive_profile
    from autopark.storage.scenario_store import CONFIGS_DIR
    from tests import test_fsd_c1_drive as model

    key = json.loads((CONFIGS_DIR / "rolling_measured.json").read_text("utf8"))["vehicle_key"]
    forward = drive_profile.forward_gains(key)
    reverse = drive_profile.reverse_gains(key)
    assert forward and reverse

    def measured_motion(pose, speed, steer, dt, wheelbase):
        gains = forward if speed >= 0. else reverse
        wheel = math.atan(math.tan(steer) * gains[0 if steer >= 0. else 1])
        return integrate_bicycle(pose, speed, wheel, dt, wheelbase)

    # Chỉ thay động học bánh xe của mô hình. Điều khiển nhận C1 và bo giả.
    monkeypatch.setattr(model, "integrate_bicycle", measured_motion)
    rig = Rig(.05 * sign, breakaway=145)
    try:
        link, session = rig.link, rig.session
        link.local_pi = link.parking_demo = True
        link.start_permitted = lambda: True
        link.forward_gains, link.reverse_gains = forward, reverse
        link.rolling_map = drive_profile.load_rolling(key)
        assert link.rolling_map is not None
        directions = (sign, -sign, sign)
        path = session.trajectory = _arcs(rig, directions, 1, angle)
        session.start_run()
        for tick in range(1100):
            rig.port.advance(20)
            if tick % 5 == 0:
                rig.scan(process=False)
            if tick % 5 == 3:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert session.trajectory is path and link._active_leg == 2
        rig.port.advance(200)
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        goal = session.scenario.goal
        assert rig.truth.distance_to(goal.pose) <= goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(goal.pose)) <= goal.tolerance_yaw
        _check_efforts(rig, directions)
    finally:
        rig.close()
