"""Independent integration checks for the standalone parking teaching panel.

Real search/rollout is exercised alongside deterministic branch fixtures. No
hardware is opened; Qt is offscreen and UI tests suppress serial enumeration.
"""
from __future__ import annotations

import copy
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from autopark.application import session as session_module
from autopark.application.session import Session, SessionState
from autopark.domain.computation import ComputationControl, ComputationTimedOut, current_control
from autopark.domain.plan_trace import PlanTrace, PlanTraceEvent
from autopark.domain.types import Obstacle, Pose, VehicleState
from autopark.planning import portfolio
from autopark.planning.trajectory import build_trajectory
from autopark.planning.types import PlanResult, PlannerParams
from autopark.simulation.rollout import RolloutResult, RunReport


PHASES = {"queued", "searching", "verifying", "rejected", "accepted", "skipped", "finished", "cancelled"}


def _path(scenario, cfg, directions=(1, 1, 1)):
    raw = [(Pose(.5 + i * .03, 1, 0), direction, 0.0)
           for i, direction in enumerate(directions)]
    return build_trajectory(raw, scenario.goal.pose, cfg, .15, .08)


def _report(scenario, *, xy=.01, yaw=1.0, completed=True, collided=False, path_finished=True):
    return RolloutResult(report=RunReport(
        completed, collided, 1.0, .3, VehicleState(scenario.goal.pose, 0, 0, 1),
        xy, math.radians(yaw), path_finished=path_finished))


def _run(scenario, cfg, params, *, control=None):
    trace = PlanTrace()
    control = control or ComputationControl(trace=trace)
    result = portfolio.plan(scenario.start, scenario.goal.pose, cfg, scenario.obstacles,
                            scenario.bounds, params=params, control=control)
    return result, control.trace.snapshot()


def _poll(session, timeout=6.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = session.poll_plan()
        if result is not None:
            return result
        time.sleep(.005)
    pytest.fail("Background planning did not finish within the integration-test deadline")


def _assert_terminal(events, *, accepted):
    assert events and all(e.phase in PHASES for e in events)
    assert events[-1].phase in {"finished", "cancelled"}
    assert bool([e for e in events if e.phase == "accepted"]) is accepted


@pytest.fixture
def qapp(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from autopark.ui import main_window

    monkeypatch.setattr(main_window, "list_serial_ports", lambda: [])
    return QApplication.instance() or QApplication([])


def _panel_text(panel):
    from PySide6.QtWidgets import QLabel

    return "\n".join(label.text() for label in panel.findChildren(QLabel))


def test_trace_snapshots_are_immutable_ordered_and_thread_safe():
    trace = PlanTrace()
    first = PlanTraceEvent("first", "queued")
    trace.emit(first)
    old = trace.snapshot()
    with pytest.raises(FrozenInstanceError):
        first.phase = "accepted"
    barrier = threading.Barrier(4)

    def emit(worker):
        barrier.wait(timeout=3)
        for i in range(60):
            trace.emit(PlanTraceEvent(str(worker), "searching", str(i)))

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(emit, worker) for worker in range(4)]
        for future in futures:
            future.result(timeout=4)
    snapshot = trace.snapshot()
    assert isinstance(snapshot, tuple) and old == (first,)
    assert len(snapshot) == 241 and snapshot[0] is first
    for worker in range(4):
        assert [int(e.detail) for e in snapshot if e.rung == str(worker)] == list(range(60))


def test_nested_budget_shares_trace_and_cancellation_without_extending_deadline():
    trace = PlanTrace()
    outer = ComputationControl(trace=trace).with_timeout(2)
    inner = outer.with_timeout(20)
    assert inner.trace is trace and inner.cancel_event is outer.cancel_event
    assert inner.deadline == outer.deadline
    inner.trace.emit(PlanTraceEvent("nested", "searching"))
    assert outer.trace.snapshot()[0].rung == "nested"
    assert current_control() is None


def test_real_async_search_publishes_verification_before_completion(monkeypatch, scenario, cfg, qapp):
    from autopark.ui.planning_explainer import PlanningExplainerPanel

    reached, release = threading.Event(), threading.Event()
    original_rollout = portfolio.rollout
    reports = []

    def gated_rollout(*args, **kwargs):
        reached.set()
        assert release.wait(4)
        result = original_rollout(*args, **kwargs)
        reports.append(result.report)
        return result

    monkeypatch.setattr(portfolio, "rollout", gated_rollout)
    session = Session(scenario, cfg, PlannerParams(time_limit=5))
    panel = PlanningExplainerPanel()
    try:
        session.plan_async()
        assert reached.wait(3), "Real near-goal macro lattice did not reach verification"
        assert session.state == SessionState.PLANNING
        before = session.planning_trace
        assert isinstance(before, tuple)
        assert any(e.phase == "skipped" and e.rung == "nối trực tiếp" for e in before)
        assert any(e.phase == "searching" and e.rung == "gộp-nhanh" and e.algorithm for e in before)
        assert any(e.phase == "verifying" and e.rung == "gộp-nhanh" for e in before)
        assert not any(e.phase == "accepted" for e in before)
        panel.refresh(session)
        text = _panel_text(panel).casefold()
        assert "gộp" in text and "kiểm" in text
        panel.refresh(session)
        assert session.planning_trace == before  # UI neither computes nor fabricates progress.
        release.set()
        result = _poll(session)
        assert result.ok and session.state == SessionState.READY, result.message
        events = session.planning_trace
        assert events[:len(before)] == before
        _assert_terminal(events, accepted=True)
        chosen = [e for e in events if e.phase == "accepted"][-1]
        assert chosen.rung == "gộp-nhanh"
        assert chosen.length_m == pytest.approx(result.trajectory.length)
        assert chosen.cusps == result.trajectory.n_cusps
        assert chosen.expanded == result.expanded
        assert reports[-1].completed and not reports[-1].collided
        panel.refresh(session)
        assert panel.accepted_rung == chosen.rung
        assert panel.rows[chosen.rung].phase == "accepted", "Overall finish must not erase the selected tier"
    finally:
        release.set()
        panel.close()
        session.close()


@pytest.mark.parametrize("failure_status", ["NO_PATH", "TIMEOUT"])
def test_failed_tier_explains_escalation_and_does_not_run_unneeded_tier(monkeypatch, scenario, cfg, failure_status):
    trajectory = _path(scenario, cfg)
    called = []

    def failed(*args, **kwargs):
        called.append("first")
        return PlanResult(failure_status, "Không tìm được đường", expanded=17)

    def candidate(*args, **kwargs):
        called.append("second")
        return PlanResult("OK", "candidate", trajectory, expanded=23)

    def unused(*args, **kwargs):
        pytest.fail("Search continued after verified acceptance")

    monkeypatch.setattr(portfolio, "rollout", lambda *a, **kw: _report(scenario))
    params = portfolio.PortfolioParams(ladder=[
        portfolio.Rung(name, fn, portfolio.ref.RefParams(), 1)
        for name, fn in [("first", failed), ("second", candidate), ("third", unused)]])
    result, events = _run(scenario, cfg, params)
    assert result.ok and result.trajectory is trajectory and called == ["first", "second"]
    rejection = next(e for e in events if e.rung == "first" and e.phase == "rejected")
    second_start = next(e for e in events if e.rung == "second" and e.phase == "searching")
    assert rejection.detail and rejection.expanded == 17
    assert events.index(rejection) < events.index(second_start)
    assert not any(e.rung == "third" and e.phase in {"searching", "verifying", "accepted"} for e in events)
    _assert_terminal(events, accepted=True)


def test_real_planner_output_is_unchanged_when_trace_is_enabled(scenario, cfg):
    args = (scenario.start, scenario.goal.pose, cfg, scenario.obstacles, scenario.bounds)
    ordinary = portfolio.plan(*args)
    trace = PlanTrace()
    observed = portfolio.plan(*args, control=ComputationControl(trace=trace))
    assert ordinary.ok and observed.ok
    assert ordinary.trajectory.points == observed.trajectory.points
    assert ordinary.expanded == observed.expanded
    assert ordinary.margin_used == observed.margin_used
    _assert_terminal(trace.snapshot(), accepted=True)


def test_concurrent_portfolios_keep_context_and_events_in_their_own_threads(scenario, cfg):
    barrier = threading.Barrier(2)

    def run(label):
        trace = PlanTrace()

        def candidate(*args, **kwargs):
            assert barrier.wait(timeout=3) in (0, 1)
            assert current_control().trace is trace
            current_control().trace.emit(PlanTraceEvent(label, "searching", "thread-specific marker"))
            return PlanResult("NO_PATH", label)

        params = portfolio.PortfolioParams(ladder=[portfolio.Rung(label, candidate, portfolio.ref.RefParams(), 1)])
        result, events = _run(scenario, cfg, params, control=ComputationControl(trace=trace))
        assert current_control() is None
        return result, events

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run, label) for label in ("A", "B")]
        for label, future in zip(("A", "B"), futures):
            result, events = future.result(timeout=5)
            assert result.status == "NO_PATH"
            assert {e.rung for e in events} <= {label, ""}
            assert any(e.detail == "thread-specific marker" for e in events)
    assert current_control() is None


@pytest.mark.parametrize("prefer_shorter", [False, True])
def test_acceptable_fallback_reports_the_rung_actually_selected(monkeypatch, scenario, cfg, prefer_shorter):
    paths = [_path(scenario, cfg), _path(scenario, cfg, (1, -1, 1, -1))]
    calls = []

    def candidate(*args, **kwargs):
        index = len(calls)
        calls.append(index)
        if index == 1 and not prefer_shorter:
            return PlanResult("NO_PATH", "No second path")
        return PlanResult("OK", "candidate", paths[index], expanded=10 + index)

    reports = iter([_report(scenario, yaw=4.5), _report(scenario)])
    monkeypatch.setattr(portfolio, "rollout", lambda *a, **kw: next(reports))
    params = portfolio.PortfolioParams(ladder=[
        portfolio.Rung(name, candidate, portfolio.ref.RefParams(), 1) for name in ("saved", "later")])
    result, events = _run(scenario, cfg, params)
    assert calls == [0, 1] and result.ok and result.trajectory is paths[0]
    accepted = [e for e in events if e.phase == "accepted"]
    assert len(accepted) == 1 and accepted[0].rung == "saved"
    assert accepted[0].length_m == pytest.approx(paths[0].length)
    start_later = next(i for i, e in enumerate(events) if e.rung == "later" and e.phase == "searching")
    assert any(e.rung == "saved" and e.detail for e in events[:start_later] if e.phase != "searching")
    assert events.index(accepted[0]) > start_later
    _assert_terminal(events, accepted=True)


def test_retained_fallback_explains_escalation_without_showing_two_running_tiers(monkeypatch, scenario, cfg, qapp):
    from autopark.ui.planning_explainer import PlanningExplainerPanel

    reached, release = threading.Event(), threading.Event()
    trajectory = build_trajectory([(Pose(.5 + i * .02, 1, 0), 1, 0) for i in range(16)],
                                  scenario.goal.pose, cfg, .15, .08)

    def saved(*args, **kwargs):
        return PlanResult("OK", "acceptable fallback", trajectory)

    def later(*args, **kwargs):
        reached.set()
        assert release.wait(4)
        return PlanResult("NO_PATH", "no better candidate")

    monkeypatch.setattr(portfolio, "rollout", lambda *a, **kw: _report(scenario, yaw=4.5))
    params = portfolio.PortfolioParams(ladder=[
        portfolio.Rung("saved", saved, portfolio.ref.RefParams(), 1),
        portfolio.Rung("later", later, portfolio.ref.RefParams(), 1)])
    session = Session(scenario, cfg, params)
    panel = PlanningExplainerPanel()
    try:
        session.plan_async()
        assert reached.wait(3)
        panel.refresh(session)
        assert panel.accepted_rung is None and panel.rows["later"].phase == "searching"
        assert "saved" in panel.reason.full_text and "dự phòng" in panel.reason.full_text.casefold()
        assert panel.rows["saved"].phase not in {"searching", "verifying"}, (
            "The retained fallback has finished verification; only the later tier is running")
        release.set()
        assert _poll(session).ok
        panel.refresh(session)
        assert panel.accepted_rung == "saved" and panel.rows["saved"].phase == "accepted"
    finally:
        release.set()
        panel.close()
        session.close()


@pytest.mark.parametrize("xy,completed,collided,path_finished", [
    (.06, False, False, True), (.01, False, False, False), (.01, False, True, True)])
def test_untrackable_paths_are_never_accepted_or_ready(monkeypatch, scenario, cfg,
                                                     xy, completed, collided, path_finished):
    trajectory = _path(scenario, cfg)

    def candidate(*args, **kwargs):
        return PlanResult("OK", "candidate", trajectory)

    monkeypatch.setattr(portfolio, "rollout", lambda *a, **kw: _report(
        scenario, xy=xy, completed=completed, collided=collided, path_finished=path_finished))
    params = portfolio.PortfolioParams(ladder=[portfolio.Rung("candidate", candidate, portfolio.ref.RefParams(), 1)])
    session = Session(scenario, cfg, params)
    try:
        result = session.plan_sync()
        assert result.status == "TRACKING_FAILED" and not result.ok
        assert session.state == SessionState.EDITING and session.trajectory is None
        _assert_terminal(session.planning_trace, accepted=False)
        assert any(e.phase == "rejected" and e.detail for e in session.planning_trace)
    finally:
        session.close()


def test_verification_timeout_never_accepts_an_unverified_path(monkeypatch, scenario, cfg):
    def candidate(*args, **kwargs):
        return PlanResult("OK", "candidate", _path(scenario, cfg))

    def timeout(*args, **kwargs):
        raise ComputationTimedOut()

    monkeypatch.setattr(portfolio, "rollout", timeout)
    params = portfolio.PortfolioParams(ladder=[portfolio.Rung("candidate", candidate, portfolio.ref.RefParams(), 1)])
    result, events = _run(scenario, cfg, params)
    assert result.status == "TIMEOUT" and result.trajectory is None
    assert any(e.phase == "verifying" for e in events)
    assert any(e.phase == "rejected" and e.detail for e in events)
    _assert_terminal(events, accepted=False)


@pytest.mark.parametrize("status", ["GOAL_INVALID", "START_INVALID"])
def test_invalid_geometry_stops_escalation_with_actual_terminal_status(scenario, cfg, status):
    def invalid(*args, **kwargs):
        return PlanResult(status, "Invalid geometry")

    def unused(*args, **kwargs):
        pytest.fail("Invalid geometry must not be sent to another planner")

    params = portfolio.PortfolioParams(ladder=[
        portfolio.Rung("invalid", invalid, portfolio.ref.RefParams(), 1),
        portfolio.Rung("unused", unused, portfolio.ref.RefParams(), 1)])
    result, events = _run(scenario, cfg, params)
    assert result.status == status
    assert [e.rung for e in events if e.phase == "searching"] == ["invalid"]
    _assert_terminal(events, accepted=False)


def test_request_invalid_before_search_still_has_terminal_trace(scenario, cfg):
    session = Session(scenario, cfg)
    try:
        session.set_goal_pose(Pose(2.5, 1, 0))  # Exceeds default local maneuver range.
        result = session.plan_sync()
        assert result.status == "MANEUVER_LIMIT"
        events = session.planning_trace
        assert not any(e.phase in {"searching", "verifying"} for e in events)
        _assert_terminal(events, accepted=False)
    finally:
        session.close()


def test_real_invalid_goal_is_reported_without_trying_later_algorithms(scenario, cfg):
    session = Session(scenario, cfg)
    try:
        session.set_goal_pose(Pose(.98, 1, 0))  # Car nose intersects the fixture's obstacle.
        result = session.plan_sync()
        assert result.status == "GOAL_INVALID"
        events = session.planning_trace
        assert [e.rung for e in events if e.phase == "searching"] == ["gộp-nhanh"]
        _assert_terminal(events, accepted=False)
    finally:
        session.close()


def test_zero_time_budget_has_terminal_trace_without_fake_search(scenario, cfg):
    session = Session(scenario, cfg, PlannerParams(time_limit=0))
    try:
        result = session.plan_sync()
        assert result.status == "TIMEOUT"
        events = session.planning_trace
        assert not any(e.phase in {"searching", "verifying"} for e in events)
        _assert_terminal(events, accepted=False)
    finally:
        session.close()


def test_cancelled_worker_cannot_pollute_new_run_or_edited_scene(monkeypatch, scenario, cfg):
    reached, release, late_emitted = threading.Event(), threading.Event(), threading.Event()
    controls = []

    def worker(*args, control=None, **kwargs):
        controls.append(control)
        old = len(controls) == 1
        control.trace.emit(PlanTraceEvent("old" if old else "new", "searching"))
        if old:
            reached.set()
            assert release.wait(4)
            control.trace.emit(PlanTraceEvent("OLD_LATE_EVENT", "rejected"))
            late_emitted.set()
        return PlanResult("NO_PATH", "controlled worker")

    monkeypatch.setattr(session_module, "plan_maneuver", worker)
    session = Session(scenario, cfg)
    try:
        session.plan_async()
        assert reached.wait(2)
        session.cancel_plan()
        assert session.state == SessionState.EDITING
        assert any(e.phase == "cancelled" for e in session.planning_trace)
        session.set_goal_pose(Pose(.82, 1, 0))
        assert session.planning_trace == ()
        session.plan_async()
        release.set()
        result = _poll(session)
        assert late_emitted.is_set() and result.status == "NO_PATH"
        assert len(controls) == 2 and controls[0].trace is not controls[1].trace
        assert controls[0].cancel_event.is_set() and not controls[1].cancel_event.is_set()
        assert any(e.rung == "new" for e in session.planning_trace)
        assert not any(e.rung in {"old", "OLD_LATE_EVENT"} for e in session.planning_trace)
        _assert_terminal(session.planning_trace, accepted=False)
        with pytest.raises(AttributeError):
            session.planning_trace = ()
    finally:
        release.set()
        session.close()


@pytest.mark.parametrize("edit", ["goal", "start", "obstacle", "vehicle", "limits", "scenario"])
def test_scene_and_vehicle_edits_clear_old_teaching_trace(scenario, cfg, edit):
    session = Session(scenario, cfg)
    try:
        assert session.plan_sync().ok
        previous = session.planning_trace
        assert previous
        if edit == "goal":
            session.set_goal_pose(Pose(.82, 1, 0))
        elif edit == "start":
            session.set_start(Pose(.48, 1, 0))
        elif edit == "obstacle":
            session.add_obstacle(Obstacle("new", 2, 1.5, .1, .1, 0))
        elif edit == "vehicle":
            session.set_vehicle(replace(cfg, max_speed=.25))
        elif edit == "limits":
            session.set_maneuver_limits(replace(scenario.maneuver, max_cusps=4))
        else:
            session.replace_scenario(copy.deepcopy(scenario), cfg)
        assert session.planning_trace == () and previous
        assert session.state == SessionState.EDITING and session.plan_result is None
    finally:
        session.close()


@pytest.mark.parametrize("width,height", [(1440, 900), (1100, 720), (880, 600)])
def test_standalone_panel_leaves_scene_and_primary_controls_usable(qapp, scenario, cfg, width, height):
    from PySide6.QtCore import QPoint
    from autopark.ui.planning_explainer import PlanningExplainerPanel
    from autopark.ui.simulation_parking import SimulationParkingWindow

    window = SimulationParkingWindow(Session(scenario, cfg))
    try:
        window.resize(width, height)
        window.show()
        qapp.processEvents()
        panel = window.algorithm_panel
        assert isinstance(panel, PlanningExplainerPanel) and panel.isVisible()
        stage = window.stage
        panel_rect = panel.geometry()
        assert stage.rect().contains(panel_rect)
        assert not panel_rect.intersects(window.action_dock.geometry())
        assert window.view.viewport().width() >= 400
        left, top, right, bottom = window.view.safe_insets
        assert window.view.width() - left - right >= 300
        assert window.view.height() - top - bottom >= 240
        for pose in (window.session.scenario.start, window.session.scenario.goal.pose):
            scene_point = window.view.mapFromScene(pose.x, pose.y)
            stage_point = window.view.viewport().mapTo(stage, scene_point)
            assert not panel_rect.contains(stage_point), "Panel obscures start or goal"
        assert window.primary_action.isVisible() and window.primary_action.isEnabled()
        assert window.childAt(window.primary_action.mapTo(window, QPoint(5, 5))) is window.primary_action
        assert window.session.vehicle_link is None
    finally:
        window.close()


def test_base_window_does_not_gain_simulation_teaching_panel(qapp, scenario, cfg):
    from autopark.ui.main_window import MainWindow
    from autopark.ui.planning_explainer import PlanningExplainerPanel

    window = MainWindow(Session(scenario, cfg))
    try:
        assert not hasattr(window, "algorithm_panel")
        assert not window.findChildren(PlanningExplainerPanel)
    finally:
        window.close()


def test_result_text_cannot_invent_an_algorithm_or_accept_tracking_failure(qapp, scenario, cfg):
    from types import SimpleNamespace
    from autopark.ui.planning_explainer import PlanningExplainerPanel

    panel = PlanningExplainerPanel()
    misleading = PlanResult("TRACKING_FAILED", "[nấc 'ngẫu nhiên'] OK đã thành công", _path(scenario, cfg))
    session = SimpleNamespace(state=SessionState.EDITING, plan_result=misleading,
                              trajectory=None, planning_trace=())
    try:
        panel.refresh(session)
        assert panel.accepted_rung is None and panel.last_attempted_rung is None
        assert all(row.phase == "untried" for row in panel.rows.values())
        assert "Chưa có đường" in panel.summary.full_text
    finally:
        panel.close()


def test_real_postflight_rejection_overrides_provisional_portfolio_acceptance(monkeypatch, scenario, cfg, qapp):
    from autopark.ui.planning_explainer import PlanningExplainerPanel

    # Deliberately mismatched candidate: portfolio trusts the stub rollout,
    # while the actual maneuver guard still rejects its endpoint geometry.
    trajectory = _path(scenario, cfg)

    def candidate(*args, **kwargs):
        return PlanResult("OK", "candidate", trajectory)

    monkeypatch.setattr(portfolio, "rollout", lambda *a, **kw: _report(scenario))
    params = portfolio.PortfolioParams(ladder=[portfolio.Rung("provisional", candidate, portfolio.ref.RefParams(), 1)])
    session = Session(scenario, cfg, params)
    panel = PlanningExplainerPanel()
    try:
        result = session.plan_sync()
        assert result.status == "MANEUVER_LIMIT" and session.trajectory is None
        events = session.planning_trace
        assert any(e.rung == "provisional" and e.phase == "accepted" for e in events)
        assert next(e for e in reversed(events) if e.rung == "provisional").phase == "rejected"
        panel.refresh(session)
        assert panel.accepted_rung is None
        assert panel.rows["provisional"].phase == "rejected"
        assert "Chưa có đường" in panel.summary.full_text
    finally:
        panel.close()
        session.close()
