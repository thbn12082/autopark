"""Branch telemetry must preserve planner results, budgets and worker isolation."""
import copy
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace

import pytest

from autopark.application import session as session_module
from autopark.application.session import Session, SessionState
from autopark.domain.computation import (
    ComputationCancelled, ComputationControl, ComputationTimedOut, current_control,
)
from autopark.domain.plan_trace import PlanTrace, PlanTraceEvent
from autopark.domain.types import Obstacle, Pose, VehicleState
from autopark.planning import portfolio
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult
from autopark.simulation.rollout import RolloutResult, RunReport


@pytest.fixture
def path(scenario, cfg):
    return build_trajectory([(scenario.start, 1, 0.0), (scenario.goal.pose, 1, 0.0)],
                            scenario.goal.pose, cfg, .15, .08)


def report(scenario, *, completed=True, collided=False, xy=.01, yaw=1.0, path_finished=False):
    return RolloutResult(report=RunReport(
        completed, collided, 1.0, 0.3, VehicleState(scenario.goal.pose, 0, 0, 1),
        xy, math.radians(yaw), path_finished=path_finished))


def rung(name, planner, budget=1.0):
    return portfolio.Rung(name, planner, portfolio.ref.RefParams(), budget)


def run_plan(scenario, cfg, ladder=None, *, trace=None, control=None, **settings):
    return portfolio.plan(scenario.start, scenario.goal.pose, cfg, scenario.obstacles,
                          scenario.bounds, params=portfolio.PortfolioParams(ladder=ladder, **settings),
                          control=control or ComputationControl(trace=trace))


def test_trace_is_immutable_bounded_and_thread_safe():
    trace = PlanTrace()
    first = PlanTraceEvent("first", "queued")
    trace.emit(first)
    snapshot = trace.snapshot()
    with pytest.raises(FrozenInstanceError):
        first.phase = "accepted"

    def write(writer):
        for i in range(40):
            trace.emit(PlanTraceEvent(str(writer), "searching", str(i)))
            assert isinstance(trace.snapshot(), tuple)

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(write, range(4)))
    events = trace.snapshot()
    for writer in range(4):
        assert [int(e.detail) for e in events if e.rung == str(writer)] == list(range(40))
    assert snapshot == (first,)
    for i in range(PlanTrace.MAX_EVENTS + 5):
        trace.emit(PlanTraceEvent("bounded", "queued", str(i)))
    assert len(trace.snapshot()) == PlanTrace.MAX_EVENTS
    assert trace.snapshot()[0].detail == "5"


def test_nested_controls_share_trace_and_cancel_event():
    trace = PlanTrace()
    control = ComputationControl(trace=trace).with_timeout(10)
    nested = control.with_timeout(20).with_timeout(1)
    assert nested.trace is trace
    assert nested.deadline <= control.deadline
    assert nested.cancel_event is control.cancel_event
    nested.trace.emit(PlanTraceEvent("test", "searching"))
    assert control.trace.snapshot()[-1].phase == "searching"


def test_trace_preserves_exact_results_budgets_attempts_and_rollout_count(monkeypatch, scenario, cfg, path):
    # A frozen clock isolates instrumentation from scheduler jitter and checks
    # the *existing* budget allocation, including the PlanResult elapsed field.
    monkeypatch.setattr(time, "perf_counter", lambda: 100.0)
    calls, verifications = [], []

    def missing(*args, params):
        calls.append(("first", params.time_limit))
        return PlanResult("NO_PATH", "arbitrary text", expanded=11)

    def candidate(*args, params):
        calls.append(("second", params.time_limit))
        return PlanResult("OK", "candidate", path, expanded=37, popped=41, rs_tries=4, margin_used=.01)

    def verify(*args, **kwargs):
        verifications.append((args[2], kwargs))
        return report(scenario)

    monkeypatch.setattr(portfolio, "rollout", verify)
    params = portfolio.PortfolioParams(ladder=[rung("first", missing), rung("second", candidate, 2)])
    results, logs, runs = [], [], []
    trace = PlanTrace()
    for telemetry in (None, trace):
        attempts = []
        calls.clear()
        verifications.clear()
        results.append(portfolio.plan(scenario.start, scenario.goal.pose, cfg, scenario.obstacles,
                                      scenario.bounds, params=params, attempts=attempts,
                                      control=ComputationControl(trace=telemetry)))
        logs.append(attempts)
        runs.append((list(calls), list(verifications)))
    assert results[0] == results[1]
    assert logs[0] == logs[1]
    assert runs[0] == runs[1]
    assert runs[0][0] == [("first", 8 / 3), ("second", 16 / 3)]
    assert len(runs[0][1]) == 1
    assert [(e.rung, e.phase) for e in trace.snapshot()] == [
        ("first", "queued"), ("second", "queued"), ("first", "searching"),
        ("first", "rejected"), ("second", "searching"), ("second", "verifying"),
        ("second", "accepted"), ("", "finished")]
    final = trace.snapshot()[-1]
    assert (final.expanded, final.length_m, final.cusps) == (37, path.length, path.n_cusps)
    assert all(e.expanded is None for e in trace.snapshot() if e.phase in ("searching", "queued"))


def test_default_algorithm_names_and_near_direct_skip(monkeypatch, scenario, cfg):
    ladder = portfolio.default_ladder()
    assert [portfolio._algorithm(r) for r in ladder] == [
        "Reeds–Shepp nối trực tiếp", "Lưới trạng thái + nhịp gộp", "Lưới trạng thái + nhịp gộp",
        "RRT-Connect + Reeds–Shepp", "Hybrid A* mịn + nhịp gộp"]
    calls = []

    def missing(*args, **kwargs):
        calls.append(1)
        return PlanResult("NO_PATH", "misleading GOAL_INVALID RRT text")

    for r in ladder[1:]:
        r.planner = missing
    monkeypatch.setattr(portfolio, "default_ladder", lambda: ladder)
    trace = PlanTrace()
    result = run_plan(scenario, cfg, trace=trace)
    assert result.status == "NO_PATH"
    assert len(calls) == 4
    direct_events = [e for e in trace.snapshot() if e.rung == "nối trực tiếp"]
    assert [e.phase for e in direct_events] == ["queued", "skipped"]
    assert "đích gần" in direct_events[-1].detail
    assert all("misleading" not in e.detail and "GOAL_INVALID" not in e.detail for e in trace.snapshot())


@pytest.mark.parametrize("status,label", [("GOAL_INVALID", "Đích"), ("START_INVALID", "Xuất phát")])
def test_invalid_problem_stops_ladder_without_second_call(scenario, cfg, status, label):
    trace = PlanTrace()
    original = PlanResult(status, "do not parse this message")

    def invalid(*args, **kwargs):
        return original

    def never(*args, **kwargs):
        pytest.fail("Invalid problems must not try a second rung")

    assert run_plan(scenario, cfg, [rung("bad", invalid), rung("untried", never)], trace=trace) is original
    rejected = next(e for e in trace.snapshot() if e.phase == "rejected")
    assert label in rejected.detail
    assert [e.phase for e in trace.snapshot() if e.rung == "untried"] == ["queued", "skipped"]
    assert not any(e.phase == "verifying" for e in trace.snapshot())
    assert trace.snapshot()[-1].detail.startswith(status + ":")


@pytest.mark.parametrize("settings,reason", [({"max_path_length": .01}, "đường dài hơn"),
                                           ({"max_cusps": -1}, "quá số lần đổi chiều")])
def test_maneuver_limits_reject_before_any_rollout(monkeypatch, scenario, cfg, path, settings, reason):
    trace = PlanTrace()
    monkeypatch.setattr(portfolio, "rollout", lambda *a, **k: pytest.fail("No rollout for rejected geometry"))
    result = run_plan(scenario, cfg, [rung("limit", lambda *a, **k: PlanResult("OK", "", path))],
                      trace=trace, **settings)
    assert result.status == "MANEUVER_LIMIT"
    assert reason in next(e.detail for e in trace.snapshot() if e.phase == "rejected")
    assert not any(e.phase == "verifying" for e in trace.snapshot())


@pytest.mark.parametrize("settings,reason", [
    ({"completed": False, "collided": True}, "va chạm"),
    ({"completed": False}, "chưa đi hết đường"),
    ({"xy": .06}, "vị trí vượt"),
    ({"yaw": 6}, "hướng vượt"),
])
def test_verification_reports_only_observed_rejection_branch(monkeypatch, scenario, cfg, path, settings, reason):
    trace = PlanTrace()
    monkeypatch.setattr(portfolio, "rollout", lambda *a, **k: report(scenario, **settings))
    result = run_plan(scenario, cfg, [rung("candidate", lambda *a, **k: PlanResult("OK", "", path))], trace=trace)
    assert result.status == "TRACKING_FAILED"
    assert reason in next(e.detail for e in trace.snapshot() if e.phase == "rejected")
    assert not any(e.phase == "accepted" for e in trace.snapshot())


def test_verification_disabled_is_explicit_and_never_rolls_out(monkeypatch, scenario, cfg, path):
    trace = PlanTrace()
    monkeypatch.setattr(portfolio, "rollout", lambda *a, **k: pytest.fail("Verification disabled"))
    result = run_plan(scenario, cfg, [rung("raw", lambda *a, **k: PlanResult("OK", "", path))],
                      trace=trace, verify=False)
    assert result.ok
    assert not any(e.phase == "verifying" for e in trace.snapshot())
    assert "tắt kiểm chứng" in next(e.detail for e in trace.snapshot() if e.phase == "accepted")


def test_malformed_ok_without_trajectory_does_not_invent_a_selection(scenario, cfg):
    trace = PlanTrace()
    result = run_plan(scenario, cfg, [rung("missing", lambda *a, **k: PlanResult("OK", ""))], trace=trace)
    assert result.ok and result.trajectory is None  # Preserve the existing return, including its status.
    assert not any(e.phase == "accepted" for e in trace.snapshot())
    assert "không có quỹ đạo" in next(e.detail for e in trace.snapshot() if e.phase == "rejected")
    assert "chưa có đường được chọn" in trace.snapshot()[-1].detail


@pytest.mark.parametrize("last_status", ["OK", "NO_PATH", "TIMEOUT"])
def test_final_selection_identifies_earlier_acceptable_fallback(monkeypatch, scenario, cfg, path, last_status):
    trace = PlanTrace()
    longer = build_trajectory([(scenario.start, 1, 0), (Pose(.65, 1.1, 0), 1, 0),
                              (scenario.goal.pose, 1, 0)], scenario.goal.pose, cfg, .15, .08)
    outcomes = iter([report(scenario, yaw=4.5), report(scenario)])
    verifications = []

    def verify(*args, **kwargs):
        verifications.append(args[2])
        return next(outcomes)

    monkeypatch.setattr(portfolio, "rollout", verify)
    result = run_plan(scenario, cfg, [
        rung("earlier", lambda *a, **k: PlanResult("OK", "", path, expanded=17)),
        rung("last", lambda *a, **k: PlanResult(last_status, "", longer if last_status == "OK" else None)),
        rung("unused", lambda *a, **k: PlanResult("NO_PATH", ""))], trace=trace)
    assert result.ok and result.trajectory is path
    assert result.expanded == 17
    assert len(verifications) == (2 if last_status == "OK" else 1)
    accepted = [e for e in trace.snapshot() if e.phase == "accepted"]
    assert len(accepted) == 1 and accepted[0].rung == "earlier"
    assert "dự phòng" in accepted[0].detail
    assert "chưa đạt kiểm chứng chặt" in next(e.detail for e in trace.snapshot()
                                               if e.rung == "earlier" and e.phase == "rejected")
    assert trace.snapshot()[-1].phase == "finished" and trace.snapshot()[-1].rung == ""


@pytest.mark.parametrize("failure", [ComputationTimedOut, RuntimeError, ComputationCancelled])
def test_verification_interruptions_never_accept_unverified_path(monkeypatch, scenario, cfg, path, failure):
    trace = PlanTrace()

    def interrupted(*args, **kwargs):
        raise failure("injected")

    def never(*args, **kwargs):
        pytest.fail("Verification interruption must stop the ladder")

    monkeypatch.setattr(portfolio, "rollout", interrupted)
    ladder = [rung("candidate", lambda *a, **k: PlanResult("OK", "", path)), rung("untried", never)]
    if failure is RuntimeError:
        with pytest.raises(RuntimeError, match="injected"):
            run_plan(scenario, cfg, ladder, trace=trace)
    else:
        result = run_plan(scenario, cfg, ladder, trace=trace)
        assert result.status == ("TIMEOUT" if failure is ComputationTimedOut else "CANCELLED")
    assert not any(e.phase == "accepted" for e in trace.snapshot())
    assert trace.snapshot()[-1].detail.startswith({ComputationTimedOut: "TIMEOUT", RuntimeError: "ERROR",
                                                  ComputationCancelled: "CANCELLED"}[failure] + ":")


@pytest.mark.parametrize("cancelled", [False, True])
def test_preentry_interruptions_are_terminal_without_search(scenario, cfg, cancelled):
    trace = PlanTrace()
    control = ComputationControl(deadline=time.perf_counter() - 1, trace=trace)
    if cancelled:
        control.cancel()
    result = run_plan(scenario, cfg, trace=trace, control=control)
    assert result.status == ("CANCELLED" if cancelled else "TIMEOUT")
    assert len(trace.snapshot()) == 1
    assert trace.snapshot()[0].phase == ("cancelled" if cancelled else "finished")


def test_remaining_budget_skips_untouched_rungs_without_calling_them(monkeypatch, scenario, cfg):
    clock = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: clock[0])
    trace = PlanTrace()

    def first(*args, **kwargs):
        clock[0] += .97
        return PlanResult("NO_PATH", "")

    def never(*args, **kwargs):
        pytest.fail("No budget for another rung")

    result = run_plan(scenario, cfg, [rung("first", first), rung("untouched", never)],
                      time_limit=1.0, trace=trace)
    assert result.status == "NO_PATH"  # Existing last_failure semantics, not forced to TIMEOUT.
    skipped = next(e for e in trace.snapshot() if e.phase == "skipped")
    assert skipped.rung == "untouched" and "0,05 s" in skipped.detail


@pytest.mark.parametrize("edit", [
    lambda s: s.set_start(s.scenario.start),
    lambda s: s.set_goal_pose(s.scenario.goal.pose),
    lambda s: s.set_vehicle(replace(s.cfg, name="changed")),
    lambda s: s.replace_scenario(copy.deepcopy(s.scenario), s.cfg),
    lambda s: s.set_maneuver_limits(replace(s.scenario.maneuver, max_cusps=2)),
    lambda s: s.add_obstacle(Obstacle("new", 2, 1, .1, .1, 0)),
    lambda s: s.update_obstacle(replace(s.scenario.obstacles[0], cx=1.3)),
    lambda s: s.remove_obstacle(s.scenario.obstacles[0].id),
])
def test_scene_goal_and_config_edits_clear_trace(monkeypatch, scenario, cfg, edit):
    monkeypatch.setattr(session_module, "plan_maneuver", lambda *a, **k: PlanResult("NO_PATH", ""))
    with_session = Session(scenario, cfg)
    try:
        with_session.plan_sync()
        prior = with_session.planning_trace
        assert prior and isinstance(prior, tuple)
        with pytest.raises(AttributeError):
            with_session.planning_trace = ()
        edit(with_session)
        assert with_session.planning_trace == ()
        assert prior[-1].phase == "finished"
    finally:
        with_session.close()


@pytest.mark.parametrize("asynchronous", [False, True])
def test_invalid_budget_does_not_invalidate_previous_trace_or_result(monkeypatch, scenario, cfg, asynchronous):
    monkeypatch.setattr(session_module, "plan_maneuver", lambda *a, **k: PlanResult("NO_PATH", "old"))
    session = Session(scenario, cfg)
    try:
        original = session.plan_sync()
        events, version = session.planning_trace, session.plan_version
        session.planner_params.time_limit = -1
        with pytest.raises(ValueError):
            (session.plan_async if asynchronous else session.plan_sync)()
        assert session.plan_result is original
        assert session.plan_version == version
        assert session.planning_trace == events
        assert session.state == SessionState.EDITING
    finally:
        session.close()


def test_session_reports_early_request_validation_without_running_portfolio(monkeypatch, scenario, cfg):
    monkeypatch.setattr(portfolio, "plan", lambda *a, **k: pytest.fail("Request invalid before portfolio"))
    session = Session(scenario, cfg)
    try:
        session.set_goal_pose(Pose(2, 1, 0))
        assert session.plan_sync().status == "MANEUVER_LIMIT"
        assert [e.phase for e in session.planning_trace] == ["queued", "finished"]
        assert session.planning_trace[-1].detail.startswith("MANEUVER_LIMIT:")
    finally:
        session.close()


def test_post_portfolio_validation_supersedes_selected_path(monkeypatch, scenario, cfg, path):
    from autopark.planning import maneuver_planner

    monkeypatch.setattr(maneuver_planner, "trajectory_problem", lambda *a: "injected invalid geometry")
    params = portfolio.PortfolioParams(verify=False, ladder=[rung("raw", lambda *a, **k: PlanResult("OK", "", path))])
    session = Session(scenario, cfg, params)
    try:
        assert session.plan_sync().status == "MANEUVER_LIMIT"
        assert session.trajectory is None
        assert [(e.rung, e.phase) for e in session.planning_trace[-2:]] == [("raw", "rejected"), ("", "finished")]
        assert session.planning_trace[-1].detail.startswith("MANEUVER_LIMIT:")
    finally:
        session.close()


def test_session_exposes_live_search_and_verification_without_polling_result(monkeypatch, scenario, cfg, path):
    searching, search_release = threading.Event(), threading.Event()
    verifying, verify_release = threading.Event(), threading.Event()

    def candidate(*args, **kwargs):
        assert current_control().trace is not None
        searching.set()
        assert search_release.wait(3)
        return PlanResult("OK", "", path, expanded=23)

    def verify(*args, **kwargs):
        verifying.set()
        assert verify_release.wait(3)
        return report(scenario)

    monkeypatch.setattr(portfolio, "rollout", verify)
    session = Session(scenario, cfg, portfolio.PortfolioParams(ladder=[rung("live", candidate)]))
    try:
        session.plan_async()
        assert searching.wait(2)
        assert session.plan_result is None and session.planning_trace[-1].phase == "searching"
        assert session.planning_trace[-1].expanded is None
        search_release.set()
        assert verifying.wait(2)
        assert session.plan_result is None and session.planning_trace[-1].phase == "verifying"
        assert session.planning_trace[-1].expanded == 23
        verify_release.set()
        session._plan_future.result(timeout=2)
        assert session.poll_plan().ok
        assert session.planning_trace[-1].phase == "finished"
    finally:
        search_release.set()
        verify_release.set()
        session.close()


@pytest.mark.parametrize("replan_before_release", [False, True])
def test_cancel_freezes_visible_events_and_stale_worker_cannot_pollute_new_trace(
        monkeypatch, scenario, cfg, replan_before_release):
    entered, release = threading.Event(), threading.Event()
    controls = []

    def plan(*args, control, **kwargs):
        controls.append(control)
        if len(controls) == 1:
            control.trace.emit(PlanTraceEvent("old", "searching"))
            entered.set()
            assert release.wait(3)
            # Deliberately ignore cancellation to model a misbehaving old worker.
            control.trace.emit(PlanTraceEvent("old", "accepted", "late"))
            return PlanResult("OK", "late result")
        control.trace.emit(PlanTraceEvent("new", "searching"))
        return PlanResult("NO_PATH", "new result")

    monkeypatch.setattr(session_module, "plan_maneuver", plan)
    session = Session(scenario, cfg)
    try:
        session.plan_async()
        old_future = session._plan_future
        assert entered.wait(2)
        session.cancel_plan()
        cancelled = session.planning_trace
        assert cancelled[-1].phase == "cancelled"
        assert controls[0].cancel_event.is_set()
        if replan_before_release:
            session.set_start(session.scenario.start)
            assert session.planning_trace == ()
            session.plan_async()
            assert all(e.rung != "old" for e in session.planning_trace)
        release.set()
        old_future.result(timeout=2)
        if not replan_before_release:
            assert session.planning_trace == cancelled
            session.plan_async()
        session._plan_future.result(timeout=2)
        assert session.poll_plan().message == "new result"
        assert controls[0].trace is not controls[1].trace
        assert not any(e.rung == "old" for e in session.planning_trace)
        assert session.planning_trace[-1].detail.startswith("NO_PATH:")
    finally:
        release.set()
        session.close()


@pytest.mark.parametrize("asynchronous", [False, True])
def test_session_maps_planner_exception_to_terminal_trace(monkeypatch, scenario, cfg, asynchronous):
    def broken(*args, **kwargs):
        raise RuntimeError("injected algorithm error")

    session = Session(scenario, cfg, portfolio.PortfolioParams(ladder=[rung("broken", broken)]))
    try:
        if asynchronous:
            session.plan_async()
            session._plan_future.result(timeout=2)
            result = session.poll_plan()
        else:
            result = session.plan_sync()
        assert result.status == "ERROR" and session.trajectory is None
        assert "injected algorithm error" in result.message
        assert session.planning_trace[-1].detail.startswith("ERROR:")
        assert sum(e.phase == "finished" for e in session.planning_trace) == 1
        assert next(e for e in session.planning_trace if e.phase == "rejected").rung == "broken"
    finally:
        session.close()
