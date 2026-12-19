"""Delay-aware stopping without loosening cusp pose or freshness interlocks."""
from dataclasses import replace
import math
from types import SimpleNamespace
import pytest

from autopark.application.session import Session
from autopark.application.vehicle_link import LinkParams
from autopark.control.tracker import TrackerParams,TrajectoryTracker
from autopark.domain.types import Pose,VehicleState
from autopark.planning.trajectory import build_trajectory
from tests.test_pre_drive_safety import reversing_trajectory


@pytest.mark.parametrize('latency',[.15,.25,.30])
@pytest.mark.parametrize('direction',[1,-1])
def test_speed_leaves_room_for_latency_and_physical_braking(cfg,latency,direction):
    points=[(Pose(direction*i*.01,0,0),direction,0) for i in range(41)]
    trajectory=build_trajectory(points,points[-1][0],cfg,.3,.3)
    state=VehicleState(Pose(direction*.30,0,0),direction*.1,0,1)
    tracker=TrajectoryTracker(trajectory,cfg,TrackerParams(preset_steer=False,braking_latency_s=latency))
    out=tracker.update(state);v=abs(out.target_speed)
    assert out.phase=='TRACK' and out.target_speed*direction>0
    assert v*latency+v*v/(2*cfg.max_decel) <= out.distance_to_end-tracker.p.stop_distance+1e-10
    immediate=TrajectoryTracker(trajectory,cfg,TrackerParams(preset_steer=False)).update(state)
    assert v < abs(immediate.target_speed)


@pytest.mark.parametrize('bad',[-.01,float('nan'),float('inf'),True])
@pytest.mark.parametrize('kind',[TrackerParams,LinkParams])
def test_bad_latency_rejected(kind,bad):
    with pytest.raises(ValueError):kind(braking_latency_s=bad)


def test_pi_delay_allowance_is_separate_from_existing_safety_limits():
    p=LinkParams.for_pi()
    assert p.braking_latency_s==.25
    assert p.max_state_age_s==.30 and p.command_validity_s==.25
    assert TrackerParams().cusp_xy_tolerance==.03
    assert TrackerParams().cusp_yaw_tolerance==pytest.approx(math.radians(5))
    assert LinkParams().braking_latency_s==0


@pytest.mark.parametrize('pose',[Pose(.2,.04,0),Pose(.2,0,.12)])
def test_latency_compensation_does_not_allow_wrong_cusp_pose(cfg,pose):
    tracker=TrajectoryTracker(reversing_trajectory(cfg),cfg,TrackerParams(preset_steer=False,braking_latency_s=.25))
    result=tracker.update(VehicleState(pose,0,0,1))
    assert result.phase=='CUSP_POSE_ERROR' and result.target_speed==0
    assert tracker.segment==0 and tracker.failed


@pytest.mark.parametrize("direction", [1, -1])
def test_steering_deadband_only_filters_feedback(cfg, direction):
    points = [(Pose(direction * i / 50, 0, 0), direction, 0) for i in range(20)]
    trajectory = build_trajectory(points, points[-1][0], cfg, .12, .08)
    params = TrackerParams(preset_steer=False, lateral_deadband_m=.003,
                           heading_deadband_rad=math.radians(.7))
    tracker = TrajectoryTracker(trajectory, cfg, params)
    state = VehicleState(Pose(0, .002, math.radians(.4)), 0, 0, 1)
    out = tracker.update(state)
    assert out.target_steer == 0 and out.target_speed * direction > 0
    assert out.lateral_error == pytest.approx(.002)
    assert out.heading_error == pytest.approx(-math.radians(.4))
    out = tracker.update(replace(state, pose=Pose(0, .02, 0)))
    assert out.target_steer < 0 and out.lateral_error == pytest.approx(.02)


def test_stationary_cusp_steering_slew_does_not_change_measurements(cfg):
    # Tái hiện chặng cuối lùi thẳng sau cua hẹp. Hai vòng đứng yên cho
    # sai số ngang -0,78 và -4,34 mm khiến góc đặt nhảy qua tâm hơn 3°.
    path = reversing_trajectory(cfg)
    tracker = TrajectoryTracker(path, cfg, TrackerParams(reverse_load_reserve_m=.2))
    state = VehicleState(Pose(.2, 0., 0.), 0., 0., 1.)
    assert tracker.update(state).phase == "STOP_AT_CUSP" and tracker.segment == 1
    first = tracker.update(replace(state, t=1.02, pose=Pose(.2, -.00078, -math.radians(1.636))))
    second = tracker.update(replace(state, t=1.04, steer=first.target_steer,
                                    pose=Pose(.2, -.00434, -math.radians(1.644))))
    assert first.phase == second.phase == "TRACK"
    assert first.target_speed == second.target_speed < 0.
    assert second.lateral_error == pytest.approx(-.00434)
    assert second.heading_error == pytest.approx(math.radians(1.644))
    assert 0 < second.target_steer-first.target_steer <= cfg.max_steer_rate*.02 + 1e-9
    # Sai lệch lớn phải được phản ánh ngay cho bước kiểm góc trước khi bù ga.
    large = tracker.update(replace(state, t=1.06, pose=Pose(.2, .02, 0.)))
    assert abs(large.target_steer) > tracker.p.preset_tolerance


def test_effective_profile_does_not_mutate_user_settings_and_invalidates_preview(scenario,cfg):
    session=Session(scenario,cfg,tracker_params=TrackerParams(braking_latency_s=.1))
    try:
        old=session._preview_settings()
        session.vehicle_link=SimpleNamespace(params=LinkParams.for_pi(),close=lambda:None)
        profile=session.effective_tracker_params()
        assert profile.braking_latency_s==.25 and session.tracker_params.braking_latency_s==.1
        assert old!=session._preview_settings()
        session.tracker_params=replace(session.tracker_params,braking_latency_s=.4)
        assert session.effective_tracker_params().braking_latency_s==.4
    finally:
        session.vehicle_link=None
        session.close()


def test_wifi_run_snapshot_and_replay_keep_the_effective_braking_profile(tmp_path):
    from autopark.application.session import SessionState
    from autopark.storage.run_store import export_run, replay_vehicle_run
    from tests.test_drive_over_wifi import WIFI, parking, run

    session, _, _ = parking(WIFI, LinkParams.for_pi())
    replay = None
    try:
        assert session.tracker_params.braking_latency_s == 0
        assert session.tracker.p.braking_latency_s == .25
        assert session.run_snapshot['tracker']['braking_latency_s'] == .25
        run(session)
        assert session.state == SessionState.COMPLETED
        export_run(session, tmp_path/'wifi')
        replay, comparison = replay_vehicle_run(tmp_path/'wifi')
        assert comparison.ok, [m.describe() for m in comparison.mismatches]
        assert replay.tracker.p.braking_latency_s == .25
        assert replay.state == session.state
    finally:
        if replay is not None:
            replay.close()
        session.close()
