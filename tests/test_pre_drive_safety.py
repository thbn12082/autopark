"""Regression evidence for mapped-obstacle braking and cusp pose interlocks.

All motion is mathematical SIM or injected feedback. No device is opened.
"""
from dataclasses import replace
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from autopark.application.session import Session, SessionState
from autopark.application.vehicle_link import DriveMode, VehicleLink
from autopark.control.tracker import TrackerParams, TrajectoryTracker
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, VehicleState
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult
from autopark.safety.tof_guard import Body, TofGuardConfig, load_layout, tof_danger
from autopark.simulation.rollout import rollout
from autopark.storage.scenario_store import load_vehicle_config


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("distance,speed", [(.02, .1), (.07, .3), (.14, .3)])
@pytest.mark.parametrize("with_layout", [False, True])
def test_map_never_suppresses_an_obstacle_in_braking_corridor(direction, distance, speed, with_layout):
    vehicle = load_vehicle_config(Path(__file__).resolve().parents[1] / "configs/vehicle_measured.json")
    readings = [None] * 4
    readings[0 if direction == 1 else 1] = distance
    geometry = dict(layout=load_layout(), body=Body.from_vehicle(vehicle)) if with_layout else {}
    danger = tof_danger(readings, direction*speed, direction*speed, .5,
                        expected=readings, **geometry)
    assert danger is not None and danger.sensor == (0 if direction == 1 else 1)


@pytest.mark.parametrize("direction", [1, -1])
def test_map_cannot_hide_obstacle_while_rolling_against_new_command(direction):
    readings = [None] * 4
    readings[0 if direction == 1 else 1] = .14
    danger = tof_danger(readings, -direction*.05, direction*.3, .1, expected=readings)
    assert danger is not None and danger.sensor == (0 if direction == 1 else 1)


def test_known_wall_outside_braking_corridor_still_allows_a_turn():
    readings = (None, .2, None, None)
    assert tof_danger(readings, -.1, -.1, .5) is not None
    assert tof_danger(readings, -.1, -.1, .5, expected=readings) is None


@pytest.mark.parametrize("sensor,steer", [(2, .45), (3, -.45)])
def test_known_corner_obstacle_keeps_its_swept_braking_check(sensor, steer):
    vehicle = load_vehicle_config(Path(__file__).resolve().parents[1] / "configs/vehicle_measured.json")
    geometry = dict(layout=load_layout(), body=Body.from_vehicle(vehicle), steers=(steer, steer))
    hits = 0
    for distance in (.04, .05, .06, .08, .10, .12):
        readings = [None] * 4
        readings[sensor] = distance
        baseline = tof_danger(readings, -.3, -.3, 0., **geometry)
        if baseline is not None:
            hits += 1
            assert tof_danger(readings, -.3, -.3, 0., expected=readings, **geometry) is not None
    assert hits > 0


def reversing_trajectory(cfg):
    raw = [(Pose(0, 0, 0), 1, 0), (Pose(.2, 0, 0), 1, 0),
           (Pose(.2, 0, 0), -1, 0), (Pose(.1, 0, 0), -1, 0)]
    return build_trajectory(raw, raw[-1][0], cfg, .1, .05)


@pytest.mark.parametrize("pose", [Pose(.2, .08, 0), Pose(.2, 0, .2), Pose(.27, 0, 0)])
def test_bad_cusp_pose_latches_zero_without_advancing_or_auto_resuming(cfg, pose):
    tracker = TrajectoryTracker(reversing_trajectory(cfg), cfg, TrackerParams(preset_steer=False))
    out = tracker.update(VehicleState(pose, 0., 0., 1.))
    assert out.phase == "CUSP_POSE_ERROR" and not out.done
    assert out.target_speed == 0 and tracker.segment == 0
    # Recovering localization alone cannot authorize an automatic direction change.
    out = tracker.update(VehicleState(Pose(.2, 0, 0), 0., 0., 1.1))
    assert out.phase == "CUSP_POSE_ERROR" and out.target_speed == 0 and tracker.segment == 0


def test_cusp_brakes_then_checks_pose_before_switching(cfg):
    tracker = TrajectoryTracker(reversing_trajectory(cfg), cfg, TrackerParams(preset_steer=False))
    state = VehicleState(Pose(.2, .08, 0), .03, 0., 1.)
    out = tracker.update(state)
    assert out.target_speed == 0 and out.phase == "STOP_AT_CUSP" and tracker.segment == 0
    out = tracker.update(replace(state, speed=0.))
    assert out.phase == "CUSP_POSE_ERROR" and tracker.segment == 0


def test_valid_cusp_still_stops_then_reverses(cfg):
    tracker = TrajectoryTracker(reversing_trajectory(cfg), cfg, TrackerParams(preset_steer=False))
    state = VehicleState(Pose(.195, .005, .02), 0., 0., 1.)
    out = tracker.update(state)
    assert out.phase == "STOP_AT_CUSP" and out.target_speed == 0 and tracker.segment == 1
    assert tracker.update(state).target_speed < 0


@pytest.mark.parametrize("field", ["cusp_xy_tolerance", "cusp_yaw_tolerance"])
@pytest.mark.parametrize("value", [0, -1, math.inf, math.nan])
def test_invalid_cusp_tolerances_are_rejected(field, value):
    with pytest.raises(ValueError):
        TrackerParams(**{field: value})


def test_session_stops_and_invalidates_path_before_sending_next_segment(cfg):
    sc = Scenario("cusp feedback", Bounds(-3, -3, 3, 3), Pose(0, 0, 0), ParkingGoal(Pose(.1, 0, 0)))
    session = Session(sc, cfg, tracker_params=TrackerParams(preset_steer=False))
    session._apply_plan(PlanResult("OK", "fixture", reversing_trajectory(cfg)), session.plan_version)
    session.start_run()
    link = SimpleNamespace(observe=lambda t: (VehicleState(Pose(.2, .08, 0), 0., 0., t), None), command=Mock())
    try:
        session._control_through_link(link)
        link.command.assert_not_called()
        assert session.state == SessionState.STOPPING and session.path_invalidated
        assert not session.trajectory.valid
        session.advance(.1)
        assert session.state == SessionState.STOPPED and session.world.state.speed == 0
        assert not session.report.completed
        assert any(e.code == "CUSP_POSE_ERROR" for e in session.safety_events)
    finally:
        session.close()


def test_link_defensively_refuses_a_failed_cusp_output(cfg):
    tracker = TrajectoryTracker(reversing_trajectory(cfg), cfg, TrackerParams(preset_steer=False))
    state = VehicleState(Pose(.2, .08, 0), 0., 0., 1.)
    out = replace(tracker.update(state), target_speed=-.1)
    io = SimpleNamespace(latest=lambda: None, now=lambda: 1., send=Mock())
    link = VehicleLink(DriveMode.VEHICLE_IO, io, pose_source=SimpleNamespace(source_id="test", simulated=True))
    event = link.command(1., out, state)
    assert event.code == "CUSP_POSE_ERROR"
    io.send.assert_not_called()


def test_rollout_cannot_accept_a_path_that_switches_at_wrong_pose(cfg):
    sc = Scenario("offset", Bounds(-3, -3, 3, 3), Pose(0, .08, 0), ParkingGoal(Pose(.1, 0, 0)))
    result = rollout(sc, cfg, reversing_trajectory(cfg), TrackerParams(k_lateral=0, k_heading=0))
    assert not result.report.completed and not result.report.path_finished
    assert not result.report.collided and result.report.final_state.speed == 0
    assert "đổi chiều" in result.report.reason
    assert max(o.segment for o in result.outputs) == 0
