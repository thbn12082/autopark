"""Offline regressions found by the core cleanup audit."""
from threading import Event
from types import SimpleNamespace

import pytest

from autopark.application import lidar_mapping


@pytest.mark.parametrize('outcome', ['pose', 'error', 'read_timeout'])
def test_stopped_preview_cannot_be_revived_by_late_worker(monkeypatch, outcome):
    entered, release = Event(), Event()

    class Source:
        mirror = None
        closed = False

        def start(self):
            pass

        def read(self):
            if outcome == 'read_timeout':
                entered.set()
                assert release.wait(3)
                raise TimeoutError('delayed read')
            return SimpleNamespace(stamp=SimpleNamespace(t=1.0))

        def now(self):
            return 1.0

        def close(self):
            self.closed = True

    class SlowTracker:
        def update(self, scan, now):
            entered.set()
            assert release.wait(3)
            if outcome == 'error':
                raise RuntimeError('delayed localization failure')
            return lidar_mapping.TrackingSnapshot('Đã khớp', (0.0, 0.0, 0.0), 1.0, 0.0)

        def mark_gap(self):
            pass

    source = Source()
    monkeypatch.setattr(lidar_mapping, 'PreviewTracker', lambda preview: SlowTracker())
    preview = SimpleNamespace(map_result=SimpleNamespace(meta={'mirror': False}))
    live = lidar_mapping.LivePreviewTracker(preview, source_factory=lambda: source).start()
    join_worker = live._thread.join
    # Model the existing bounded shutdown wait expiring while work is in flight.
    monkeypatch.setattr(live._thread, 'join', lambda timeout=None: join_worker(0.01))
    try:
        assert entered.wait(2)
        live.stop()
        assert live.snapshot().status == 'Đã dừng'
        release.set()
        join_worker(2)
        assert not live._thread.is_alive()
        assert source.closed
        assert live.snapshot().status == 'Đã dừng'
        assert live.snapshot().pose is None
    finally:
        release.set()
        live._stop.set()
        join_worker(3)

@pytest.mark.parametrize('invalid_steps', [-1, False])
def test_sim_replay_rejects_invalid_step_count(tmp_path, scenario, cfg, monkeypatch, invalid_steps):
    import json
    from autopark.application.session import Session
    from autopark.planning.types import PlanResult
    from autopark.planning.trajectory import build_trajectory
    from autopark.storage import run_store

    monkeypatch.setattr(run_store, 'environment', lambda: {'test': True})
    session = Session(scenario, cfg)
    replay = None
    try:
        trajectory = build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                                      scenario.goal.pose, cfg, 0.1, 0.08)
        session._apply_plan(PlanResult('OK', 'test', trajectory), session.plan_version)
        session.start_run()
        folder = run_store.export_run(session, tmp_path / 'recorded')
        path = folder / 'result.json'
        result = json.loads(path.read_text(encoding='utf-8'))
        result['steps'] = invalid_steps
        path.write_text(json.dumps(result), encoding='utf-8')
        with pytest.raises(ValueError, match='steps'):
            replay = run_store.replay_run(folder)
    finally:
        if replay is not None:
            replay.close()
        session.close()

@pytest.mark.parametrize('failure', ['replay_exception', 'result_mismatch', 'invalid_steps'])
def test_sim_replay_does_not_leak_a_session_on_failure(tmp_path, scenario, cfg, monkeypatch, failure):
    import json
    from autopark.application.session import Session
    from autopark.planning.types import PlanResult
    from autopark.planning.trajectory import build_trajectory
    from autopark.storage import run_store

    monkeypatch.setattr(run_store, 'environment', lambda: {'test': True})
    original = Session(scenario, cfg)
    created = []
    build = run_store._session_from_snapshot

    def track_build(snapshot):
        session = build(snapshot)
        created.append(session)
        return session

    try:
        trajectory = build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                                      scenario.goal.pose, cfg, 0.1, 0.08)
        original._apply_plan(PlanResult('OK', 'test', trajectory), original.plan_version)
        original.start_run()
        folder = run_store.export_run(original, tmp_path / 'run')
        monkeypatch.setattr(run_store, '_session_from_snapshot', track_build)
        path = folder / 'result.json'
        result = json.loads(path.read_text(encoding='utf-8'))
        if failure == 'replay_exception':
            def fail_steps(*args):
                raise ValueError('injected replay failure')
            monkeypatch.setattr(run_store, '_replay_steps', fail_steps)
        elif failure == 'invalid_steps':
            result['steps'] = -1
        else:
            result['distance'] += 1
        path.write_text(json.dumps(result), encoding='utf-8')
        with pytest.raises(ValueError):
            run_store.replay_run(folder)
        if failure == 'invalid_steps':
            assert not created, 'Invalid package must fail before constructing a session'
        else:
            assert len(created) == 1 and created[0]._closed
    finally:
        for session in created:
            session.close()
        original.close()


@pytest.mark.parametrize('failure', ['invalid_trajectory', 'apply_plan_exception'])
def test_sim_replay_snapshot_failure_does_not_leave_an_open_session(tmp_path, scenario, cfg,
                                                                  monkeypatch, failure):
    import json
    from autopark.application import session as session_module
    from autopark.planning.types import PlanResult
    from autopark.planning.trajectory import build_trajectory
    from autopark.storage import run_store

    Session = session_module.Session
    original = Session(scenario, cfg)
    created = []
    monkeypatch.setattr(run_store, 'environment', lambda: {'test': True})

    def track_build(*args, **kwargs):
        session = Session(*args, **kwargs)
        created.append(session)
        return session

    try:
        trajectory = build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                                      scenario.goal.pose, cfg, 0.1, 0.08)
        original._apply_plan(PlanResult('OK', 'test', trajectory), original.plan_version)
        original.start_run()
        folder = run_store.export_run(original, tmp_path / 'run')
        monkeypatch.setattr(session_module, 'Session', track_build)
        if failure == 'invalid_trajectory':
            path = folder / 'config_snapshot' / 'run.json'
            snapshot = json.loads(path.read_text(encoding='utf-8'))
            del snapshot['trajectory']['goal']['yaw']
            path.write_text(json.dumps(snapshot), encoding='utf-8')
        else:
            def fail_plan(*args):
                raise ValueError('injected plan initialization failure')
            monkeypatch.setattr(Session, '_apply_plan', fail_plan)
        with pytest.raises((TypeError, ValueError)):
            run_store.replay_run(folder)
        if failure == 'invalid_trajectory':
            assert not created, 'Malformed trajectory must fail before creating a session'
        else:
            assert len(created) == 1 and created[0]._closed
    finally:
        for session in created:
            session.close()
        original.close()


def test_decision_bench_does_not_report_timeout_as_driven(cfg, scenario):
    from autopark.decision.bench import _drive_trajectory
    from autopark.planning.trajectory import build_trajectory
    from autopark.simulation.world import SimWorld

    scenario.obstacles = []
    trajectory = build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                                  scenario.goal.pose, cfg, 0.1, 0.08)
    world = SimWorld(scenario, cfg)
    assert not _drive_trajectory(world, cfg, trajectory, max_time=world.dt)
    assert not world.collided
    assert world.state.pose.distance_to(scenario.goal.pose) > scenario.goal.tolerance_xy


@pytest.mark.parametrize('mixed_option', [False, True])
def test_decision_bench_tracking_failure_is_not_collision_or_success(monkeypatch, cfg, scenario, mixed_option):
    from dataclasses import replace
    from autopark.decision import bench, maneuvers
    from autopark.planning.trajectory import build_trajectory

    trajectory = build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                                  scenario.goal.pose, cfg, 0.1, 0.08)
    segments = (maneuvers.Segment(1, 'straight', 0.1),) if mixed_option else ()
    candidate = maneuvers.Candidate(segments, [scenario.start, scenario.goal.pose], scenario.goal.pose,
                                    trajectory=trajectory)
    monkeypatch.setattr(maneuvers, 'options', lambda *args, **kwargs: [candidate])

    def unfinished(world, *args):
        # Being at the goal is insufficient when execution has failed.
        world.vehicle.state = replace(world.state, pose=scenario.goal.pose, speed=0.03)
        return False

    monkeypatch.setattr(bench, '_drive_trajectory', unfinished)
    monkeypatch.setattr(bench, '_drive_segment', lambda *args: pytest.fail('Motion after failed trajectory'))
    result = bench.run_maneuver_brain(maneuvers.LocalManeuverBrain(), 'failure', scenario, cfg,
                                     max_decisions=1)
    assert not result.success
    assert not result.collided
    assert 'hoàn tất' in result.reason


def test_parking_suite_goal_cannot_be_replaced_by_planner_output(monkeypatch, cfg, scenario):
    from dataclasses import replace
    from autopark.domain.types import ParkingMode, ParkingSlot
    from autopark.evaluation import parking_suite
    from autopark.planning.slot_finder import SlotCandidate, PERPENDICULAR

    scenario.obstacles = []
    candidate = SlotCandidate(PERPENDICULAR, ParkingSlot(1.5, 1.0, 0.0, 0.6, 0.4),
                              (ParkingMode.HEAD_IN,), 0.0, 0.0, False)
    stationary = SimpleNamespace(pose=scenario.start, speed=0.0)
    fake = SimpleNamespace(ok=True, candidates=[candidate], chosen=0, mode=ParkingMode.HEAD_IN,
                           plan=SimpleNamespace(trajectory=SimpleNamespace(points=[stationary])),
                           run_scenario=replace(scenario, goal=replace(scenario.goal, pose=scenario.start)),
                           rollout=SimpleNamespace(states=[stationary],
                               report=SimpleNamespace(final_state=stationary, collided=False)))
    monkeypatch.setattr(parking_suite.slot_run, 'park_in_found_slot', lambda *a, **k: fake)
    monkeypatch.setattr(parking_suite.slot_run, 'to_dict', lambda r: {'ok': True})
    _, result = parking_suite.evaluate(parking_suite.Case('wrong-goal', scenario, 0, PERPENDICULAR), cfg)
    assert result['verdict'] == 'FAIL'
    assert result['oracle_goal_translation_m'] > 0.8


@pytest.mark.parametrize('mode_name,start_yaw,goal_yaw', [
    ('head_in', 0.0, 0.0),
    ('reverse_in', 0.0, 3.141592653589793),
    ('parallel', 0.0, 0.0),
    ('parallel', 3.141592653589793, 3.141592653589793),
])
def test_parking_suite_accepts_the_independent_selected_slot_goal(monkeypatch, cfg, scenario,
                                                                  mode_name, start_yaw, goal_yaw):
    from dataclasses import replace
    import math
    from autopark.domain.types import ParkingMode, ParkingSlot, Pose
    from autopark.evaluation import parking_suite
    from autopark.planning.slot_finder import SlotCandidate, PERPENDICULAR, PARALLEL

    scenario.obstacles = []
    scenario.start = replace(scenario.start, yaw=start_yaw)
    mode = ParkingMode(mode_name)
    kind = PARALLEL if mode == ParkingMode.PARALLEL else PERPENDICULAR
    slot = ParkingSlot(1.5, 1.0, 0.0, 0.6, 0.4)
    candidate = SlotCandidate(kind, slot, (mode,), 0.0, 0.0, False)
    offset = (cfg.wheelbase + cfg.front_overhang - cfg.rear_overhang) / 2
    pose = Pose(slot.cx - offset * math.cos(goal_yaw), slot.cy - offset * math.sin(goal_yaw), goal_yaw)
    final = SimpleNamespace(pose=pose, speed=0.0)
    fake = SimpleNamespace(ok=True, candidates=[candidate], chosen=0, mode=mode,
                           plan=SimpleNamespace(trajectory=SimpleNamespace(points=[final])),
                           run_scenario=None,
                           rollout=SimpleNamespace(states=[final],
                               report=SimpleNamespace(final_state=final, collided=False)))
    monkeypatch.setattr(parking_suite.slot_run, 'park_in_found_slot', lambda *a, **k: fake)
    monkeypatch.setattr(parking_suite.slot_run, 'to_dict', lambda r: {'ok': True})
    _, result = parking_suite.evaluate(parking_suite.Case('chosen-goal', scenario, 0, kind), cfg)
    assert result['verdict'] == 'PASS'
    assert result['oracle_goal_translation_m'] == pytest.approx(0.0)
    assert result['oracle_goal_heading_deg'] == pytest.approx(0.0)
