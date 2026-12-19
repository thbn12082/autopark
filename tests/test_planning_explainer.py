"""Simulation-only trace presentation; all Qt checks run offscreen, with no I/O."""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QPointF, QRect
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QPushButton

from autopark.application.session import Session, SessionState
from autopark.domain.plan_trace import PlanTraceEvent as Event
from autopark.ui.planning_explainer import PlanningExplainerPanel
from autopark.ui.simulation_parking import SimulationParkingWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    # Windows' offscreen plugin has no font database by default. Load an actual
    # local font so geometry checks also cover Vietnamese glyphs/text widths.
    font = Path("C:/Windows/Fonts/segoeui.ttf")
    if font.exists():
        QFontDatabase.addApplicationFont(str(font))
        app.setFont(QFont("Segoe UI", 10))
    return app


@pytest.fixture
def panel(qapp):
    widget = PlanningExplainerPanel()
    widget.resize(300, 660)
    widget.show()
    qapp.processEvents()
    yield widget
    widget.close()


def session_view(events=(), state=SessionState.PLANNING, status=None, has_path=False):
    return SimpleNamespace(planning_trace=tuple(events), state=state,
                           plan_result=SimpleNamespace(status=status) if status else None,
                           trajectory=object() if has_path else None)


def chosen_trace():
    return (
        Event("nối trực tiếp", "skipped", "Đích gần hơn ngưỡng nối trực tiếp."),
        Event("gộp-nhanh", "searching", algorithm="Lưới trạng thái + nhịp gộp"),
        Event("gộp-nhanh", "verifying", algorithm="Lưới trạng thái + nhịp gộp", expanded=42),
        Event("gộp-nhanh", "accepted", "Bám tới đích trong dung sai.",
              "Lưới trạng thái + nhịp gộp", .42, 42, 1.25, 1),
        Event("", "finished", "OK: Đã chọn đường.", elapsed=.43),
    )


def test_editing_and_legacy_session_show_untried_purposes(panel):
    session = session_view(state=SessionState.EDITING)
    del session.planning_trace  # Legacy session: no invented progress or winner.
    panel.refresh(session)
    assert panel.summary.full_text == "Chưa chạy"
    assert len(panel.rows) == 5
    assert {row.phase for row in panel.rows.values()} == {"untried"}
    assert all(row.description.full_text for row in panel.rows.values())
    assert panel.accepted_rung is None and panel.metrics.isHidden()
    assert not panel.findChildren(QPushButton)


def test_explanations_are_available_on_hover_only(panel, qapp):
    panel.refresh(session_view(state=SessionState.EDITING))
    qapp.processEvents()
    assert len({row.title.text() for row in panel.rows.values()}) == 5
    for row in panel.rows.values():
        assert row.title.isVisible() and row.marker.isVisible()
        assert row.description.isHidden() and row.status.isHidden()
        assert row.description.full_text in row.title.toolTip()
    panel.refresh(session_view(chosen_trace(), SessionState.READY, "OK", True))
    qapp.processEvents()
    assert all(label.isHidden() for label in (
        panel.summary, panel.outcome, panel.reason, panel.reason_title, panel.metrics))
    assert panel.rows["gộp-nhanh"].marker.text() == "✓"
    assert "42 nút mở" in panel.heading.toolTip()
    assert "Đã kiểm chứng" in panel.heading.accessibleDescription()
    assert "Đích gần" in panel.rows["nối trực tiếp"].title.toolTip()


def test_search_verification_and_transition_are_structured(panel):
    events = (
        Event("gộp-kỹ", "queued"),
        Event("nối trực tiếp", "skipped", "Đích gần hơn ngưỡng nối trực tiếp."),
        Event("gộp-nhanh", "searching", algorithm="Lưới A* thực tế"),
    )
    session = session_view(events)
    panel.refresh(session)
    assert panel.rows["nối trực tiếp"].phase == "skipped"
    assert panel.rows["gộp-kỹ"].phase == "queued"
    assert panel.rows["ngẫu nhiên"].phase == "untried"
    assert "Đang tìm · Lưới A* thực tế" == panel.summary.full_text
    assert "Đích gần" in panel.reason.full_text
    assert panel.metrics.isHidden()  # Never animate fabricated expanded counts.

    session.planning_trace += (Event("gộp-nhanh", "verifying", "Chạy mô phỏng kín vòng.",
                                     "Lưới A* thực tế", .2, 17, 1.2, 0),)
    panel.refresh(session)
    assert "Kiểm chứng" in panel.summary.full_text
    assert "Đã có hình học" in panel.outcome.full_text
    assert panel.accepted_rung is None
    assert "17 nút mở" in panel.metrics.full_text and "0.20 s" in panel.metrics.full_text

    session.planning_trace += (
        Event("gộp-nhanh", "rejected", "Mô phỏng dừng ngoài dung sai.", elapsed=.3),
        Event("gộp-kỹ", "searching", algorithm="Lưới A* thực tế"),
    )
    panel.refresh(session)
    assert panel.reason_title.text() == "Vì sao chuyển nấc?"
    assert "Mô phỏng dừng ngoài dung sai." in panel.reason.full_text
    assert panel.rows["gộp-nhanh"].phase == "rejected"
    assert panel.rows["gộp-kỹ"].phase == "searching"
    assert "Mô phỏng dừng ngoài dung sai." in panel.heading.toolTip()


def test_accepted_algorithm_is_not_the_last_attempt(panel):
    events = chosen_trace()[:3] + (
        Event("gộp-nhanh", "rejected", "Giữ dự phòng; thử tiếp để tìm đường tốt hơn."),
        Event("ngẫu nhiên", "searching", algorithm="RRT-Connect + Reeds–Shepp"),
        Event("ngẫu nhiên", "rejected", "Hết ngân sách nấc này."),
    ) + chosen_trace()[3:]
    panel.refresh(session_view(events, SessionState.READY, "OK", True))
    assert panel.accepted_rung == "gộp-nhanh"
    assert panel.last_attempted_rung == "ngẫu nhiên"
    assert "Lưới trạng thái + nhịp gộp" in panel.summary.full_text
    assert "Thử cuối: ngẫu nhiên" in panel.outcome.full_text
    assert "Đã kiểm chứng" in panel.outcome.full_text
    assert "42 nút mở" in panel.metrics.full_text


def test_rejected_rung_shows_actual_outcome_before_next_search(panel):
    events = (Event("gộp-nhanh", "searching"),
              Event("gộp-nhanh", "rejected", "Hết ngân sách nấc này.", elapsed=.8),
              Event("gộp-kỹ", "queued"))
    panel.refresh(session_view(events))
    assert panel.summary.full_text == "Chưa nhận · gộp-nhanh"
    assert panel.reason.full_text == "Hết ngân sách nấc này."
    assert panel.rows["gộp-kỹ"].phase == "queued"


@pytest.mark.parametrize("state", [SessionState.READY, SessionState.PREPARING_PREVIEW,
                                       SessionState.PREVIEW, SessionState.RUNNING, SessionState.COMPLETED])
def test_preview_and_run_preserve_actual_winner(panel, state):
    panel.refresh(session_view(chosen_trace(), state, "OK", True))
    assert panel.accepted_rung == "gộp-nhanh"
    assert panel.rows["gộp-nhanh"].phase == "accepted"


def test_geometry_only_acceptance_does_not_claim_verification(panel):
    events = (Event("nối trực tiếp", "accepted", "Kiểm chứng bị tắt."),)
    panel.refresh(session_view(events, SessionState.READY, "OK", True))
    assert panel.accepted_rung == "nối trực tiếp"
    assert "chưa ghi nhận kiểm chứng" in panel.outcome.full_text
    assert "Đã kiểm chứng" not in panel.outcome.full_text


@pytest.mark.parametrize("status", ["CANCELLED", "ERROR", "TIMEOUT", "TRACKING_FAILED", None])
def test_cancel_error_and_missing_result_clear_stale_winners(panel, status):
    session = session_view(chosen_trace(), SessionState.READY, "OK", True)
    panel.refresh(session)
    assert panel.accepted_rung == "gộp-nhanh"
    session.state = SessionState.EDITING
    session.plan_result = SimpleNamespace(status=status) if status else None
    session.trajectory = None
    panel.refresh(session)
    assert panel.accepted_rung is None
    assert panel.rows["gộp-nhanh"].phase != "accepted"
    assert "Đã chọn" not in panel.summary.full_text
    assert "Đã kiểm chứng" not in panel.outcome.full_text


def test_cancellation_finishes_active_row_even_before_session_poll(panel):
    events = (Event("gộp-nhanh", "searching"), Event("", "cancelled", "Đã hủy tính đường."))
    panel.refresh(session_view(events))
    assert panel.rows["gộp-nhanh"].phase == "cancelled"
    assert panel.summary.full_text == "Đã hủy tìm đường"


def test_new_run_removes_old_state_and_refresh_is_cached(panel, monkeypatch):
    session = session_view(chosen_trace(), SessionState.READY, "OK", True)
    panel.refresh(session)
    render = Mock(wraps=panel._render)
    monkeypatch.setattr(panel, "_render", render)
    for _ in range(20):
        panel.refresh(session)
    render.assert_not_called()
    session.state = SessionState.PLANNING
    session.plan_result = session.trajectory = None
    session.planning_trace = (Event("", "queued", "Chờ worker."),)
    panel.refresh(session)
    render.assert_called_once()
    assert panel.accepted_rung is None
    assert all(row.phase == "untried" for row in panel.rows.values())


def test_result_message_never_supplies_a_stage_or_algorithm(panel):
    session = session_view(state=SessionState.READY, status="OK", has_path=True)
    session.plan_result.message = "[nấc 'ngẫu nhiên', đã mở 9999 nút, thắng cuộc]"
    panel.refresh(session)
    assert panel.accepted_rung is None
    assert all(row.phase == "untried" for row in panel.rows.values())
    assert panel.metrics.isHidden()


def test_long_details_stay_in_tooltips_and_custom_rungs_clear(panel, qapp):
    detail = "Lý do thực tế do backend cung cấp. " * 100
    session = session_view((Event("tùy chỉnh", "searching", algorithm="Bộ tìm đường riêng"),
                            Event("tùy chỉnh", "rejected", detail),
                            Event("gộp-kỹ", "searching")))
    panel.refresh(session)
    qapp.processEvents()
    assert panel.reason.text().count("\n") <= 1
    assert len(panel.reason.text()) < 200
    assert detail in panel.reason.toolTip()
    assert "Bộ tìm đường riêng" in panel.rows["tùy chỉnh"].title.full_text
    session.planning_trace = ()
    session.state = SessionState.EDITING
    panel.refresh(session)
    assert len(panel.rows) == 5


@pytest.fixture
def window(qapp, scenario, cfg):
    widget = SimulationParkingWindow(Session(scenario, cfg))
    widget._timer.stop()
    yield widget
    widget.close()


@pytest.mark.parametrize("size", [(900, 600), (1280, 800), (1580, 900)])
def test_dedicated_sidebar_keeps_map_and_controls_available(window, qapp, size):
    window.resize(*size)
    window.show()
    qapp.processEvents()
    panel = window.algorithm_panel
    assert not panel.geometry().intersects(window.view.geometry())
    assert not panel.geometry().intersects(window.action_dock.geometry())
    assert not panel.geometry().intersects(window.header.geometry())
    assert window.stage.rect().contains(panel.geometry())
    assert window.view.width() >= size[0] * .6
    assert panel.width() >= 280
    assert panel.scroll.widget().width() <= panel.scroll.viewport().width()
    assert window.header.rect().contains(window.combo_case.geometry())
    assert not window.combo_case.geometry().intersects(window.mode_badge.geometry())
    assert panel.rect().contains(panel.reason.geometry())
    for button in (window.find_slots_action, window.primary_action):
        assert button.isVisible() and button.isEnabled()
        assert window.action_dock.rect().contains(button.geometry())
    # Every tier remains reachable at short heights, rather than clipped below
    # an overlay. At taller sizes all five fit without scrolling.
    scroll = panel.scroll.verticalScrollBar()
    scroll.setValue(scroll.maximum())
    qapp.processEvents()
    last = panel.rows["lưới mịn"]
    rect = QRect(last.mapTo(panel.scroll.viewport(), last.rect().topLeft()), last.size())
    assert panel.scroll.viewport().rect().intersects(rect)


def test_compact_scene_keeps_one_warning_and_no_instruction_labels(window, qapp):
    window.resize(880, 600)
    window.show()
    assert window.load_case("maneuver_refuse_goal_overlap")
    result = window.plan(sync=True)
    assert result is not None and not result.ok
    qapp.processEvents()
    assert window.lbl_step.text() == "Đích chạm vật cản"
    assert not window.lbl_plan.isVisible() and not window.statusBar().isVisible()
    assert not window.start_item._label.isVisible() and not window.goal_item._label.isVisible()
    assert not window.bar.isVisible()
    assert window.btn_fit.isVisible() and window.btn_grid.isVisible()
    assert window.algorithm_panel.scroll.verticalScrollBar().maximum() == 0
    item = next(iter(window._obstacle_items.values()))
    item.setSelected(True)
    qapp.processEvents()
    assert item._label.effectiveOpacity() == 0
    assert window.object_editor.isVisible()
    assert not window.view.geometry().intersects(window.object_editor.geometry())
    assert window.load_case("maneuver_turn_left_forward")
    assert "vật cản" not in window.lbl_step.text()
    window.statusBar().showMessage("Lỗi tìm ô đỗ")
    assert window.statusBar().isVisible()
    window.statusBar().clearMessage()
    assert not window.statusBar().isVisible()


def test_cancelled_search_is_reported_in_the_dock(window):
    window.session.state = SessionState.PLANNING
    window.stop()
    assert window.session.state == SessionState.EDITING
    assert window.lbl_step.text() == "Đã hủy tìm đường"
    assert not window.primary_action.text().startswith("Hủy")


def test_existing_primary_picker_and_goal_edit_hooks(window, monkeypatch):
    plan = Mock()
    picker = Mock()
    monkeypatch.setattr(window, "plan", plan)
    monkeypatch.setattr(window.slot_picker, "start", picker)
    window.primary_action.click()
    window.find_slots_action.click()
    plan.assert_called_once()
    picker.assert_called_once()
    assert window._place_goal(QPointF(.75, .85))
    assert window.session.scenario.goal.pose.x == pytest.approx(.75)
    assert window.algorithm_panel.summary.full_text == "Chưa chạy"


def test_existing_tick_polls_trace_without_starting_planners(window, monkeypatch):
    run_planner = Mock(side_effect=AssertionError("UI must not call a planner"))
    monkeypatch.setattr(window.session, "plan_async", run_planner)
    monkeypatch.setattr(window.session, "plan_sync", run_planner)
    window.session.state = SessionState.PLANNING
    window.session._planning_trace.emit(Event("gộp-kỹ", "searching", algorithm="Lưới trạng thái + nhịp gộp"))
    window._on_tick()
    assert window.algorithm_panel.rows["gộp-kỹ"].phase == "searching"
    assert "Đang tìm" in window.algorithm_panel.summary.full_text
    run_planner.assert_not_called()


def test_real_plan_preview_and_simulated_run_keep_trace_then_edit_clears(window, qapp):
    window.resize(900, 600)
    window.show()
    result = window.plan(sync=True)
    assert result is not None and result.ok
    accepted = next(event for event in window.session.planning_trace if event.phase == "accepted")
    assert window.algorithm_panel.accepted_rung == accepted.rung
    assert "Đã kiểm chứng" in window.algorithm_panel.outcome.full_text
    qapp.processEvents()
    for button in (window.reset_action, window.preview_action, window.primary_action):
        assert button.isVisible() and button.isEnabled()
        assert window.action_dock.rect().contains(button.geometry())

    window.preview_action.click()
    window.session._preview_future.result(timeout=10)
    window._on_tick()
    assert window.session.state == SessionState.PREVIEW
    assert window.algorithm_panel.accepted_rung == accepted.rung
    window.stop()
    window.primary_action.click()
    assert window.session.state == SessionState.RUNNING
    assert window.algorithm_panel.accepted_rung == accepted.rung
    qapp.processEvents()
    assert window.primary_action.isVisible() and window.primary_action.text() == "Dừng xe"
    assert not window.instrument.isVisible()
    assert "m/s" in window.lbl_step.text()
    assert window.bar.isVisible()
    # Advance only the mathematical SIM world, never a vehicle link.
    assert window.session.vehicle_link is None
    for _ in range(200):
        if window.session.state != SessionState.RUNNING:
            break
        window.advance_by(.1)
    assert window.session.state == SessionState.COMPLETED
    window._poll_state_change()
    assert not window.lbl_report.isVisible() and "Lệch" in window.lbl_step.text()
    assert window.primary_action.text() != "Dừng xe"
    assert window.algorithm_panel.accepted_rung == accepted.rung
    window.reset_action.click()
    assert window.session.state == SessionState.EDITING
    assert window.algorithm_panel.accepted_rung is None
    assert window.algorithm_panel.summary.full_text == "Chưa chạy"


def test_panel_does_not_leak_to_mainwindow_or_fsd(qapp, scenario, cfg):
    from autopark.ui.fsd_2d_panel import Fsd2DPanel
    from autopark.ui.fsd_beta_panel import Fsd3DPanel
    from autopark.ui.main_window import MainWindow

    base = MainWindow(Session(scenario, cfg))
    fsd3 = Fsd3DPanel(library=([], []), use_gl=False)
    fsd2 = Fsd2DPanel(fsd3)
    base._timer.stop()
    fsd2._timer.stop()
    fsd3._timer.stop()
    fsd3.drive_bar.timer.stop()
    try:
        for widget in (base, fsd2, fsd3):
            assert not hasattr(widget, "algorithm_panel")
            assert not widget.findChildren(PlanningExplainerPanel)
    finally:
        fsd2.close()
        fsd3.close()
        base.close()
