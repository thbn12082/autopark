"""FSD 3D reflow, shared controls and truthful source/range presentation."""
import math
import os
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from autopark.application.session import Session
from autopark.application.sensor_monitor import Reading
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, ParkingGoal, ParkingMode, ParkingSlot, Pose, Scenario
from autopark.perception.tof_overlay import build_tof_overlay
from autopark.planning.slot_finder import SlotCandidate, PERPENDICULAR
from autopark.ui.fsd_beta_panel import Fsd3DPanel, FsdBetaPanel
from autopark.ui.main_window import MainWindow
from autopark.ui.slot_picker import scene_signature


@pytest.fixture
def cockpit(cfg):
    app = QApplication.instance() or QApplication([])
    sc = Scenario("FSD 3D layout", Bounds(-2, -2, 3, 3), Pose(0, 0, 0), ParkingGoal(Pose(.3, 0, 0)))
    window = MainWindow(Session(sc, cfg)); window._timer.stop()
    picker = window.slot_picker
    picker.real_map = (object(), sc)
    picker.show([SlotCandidate(PERPENDICULAR, ParkingSlot(.7, .8, math.pi/2, .5, .3),
                              (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN), .1, 0., False)],
                scene_signature(window.session))
    now = [10.]
    panel = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    panel.set_parking_provider(lambda: window)
    panel.resize(1280, 820); panel.show(); app.processEvents()
    yield app, window, panel, now
    panel.shutdown(); panel.close(); window.close(); app.processEvents()


def test_reflow_preserves_selection_single_signal_and_stop_visibility(cockpit, monkeypatch):
    app, window, panel, _ = cockpit
    assert FsdBetaPanel is Fsd3DPanel
    assert panel.title.text() == "FSD 3D"
    bar = panel.drive_bar
    bar._slot_clicked(0)
    goal = window.session.scenario.goal.pose
    widgets = tuple(map(id, (bar.combo_slot, bar.combo_mode, bar.btn_run, bar.btn_stop)))
    for width in (1280, 900, 700, 1280, 900):
        panel.resize(width, 820); app.processEvents()
        assert tuple(map(id, (bar.combo_slot, bar.combo_mode, bar.btn_run, bar.btn_stop))) == widgets
        assert window.slot_picker.chosen == 0 and window.session.scenario.goal.pose == goal
        stop = QRect(bar.btn_stop.mapTo(panel, QPoint()), bar.btn_stop.size())
        assert panel.rect().contains(stop) and bar.btn_stop.isVisible()
        assert bar.btn_stop.parentWidget() is panel.header
        assert panel.scene_frame.height() >= 280
        if width >= 1100:
            assert bar.x() > panel.scene_frame.x() + panel.scene_frame.width()
        else:
            assert bar.y() >= panel.scene_frame.y() + panel.scene_frame.height()
            for button in (bar.btn_map, bar.btn_find, bar.btn_goal):
                assert button.fontMetrics().horizontalAdvance(button.text()) + 12 <= button.width()
        bar.scroll.verticalScrollBar().setValue(bar.scroll.verticalScrollBar().maximum())
        assert QRect(bar.btn_stop.mapTo(panel, QPoint()), bar.btn_stop.size()) == stop
    pick = Mock(wraps=window.slot_picker.pick)
    monkeypatch.setattr(window.slot_picker, "pick", pick)
    bar.combo_mode.setCurrentIndex(bar.combo_mode.findData("head_in")); app.processEvents()
    assert pick.call_count == 1 and window.slot_picker.mode_index == 1


def test_tiles_preserve_invalid_raw_unknown_health_and_expire(cockpit):
    _, _, panel, now = cockpit
    frame = build_tof_overlay((Reading(200, "mm", True, health=True),
                               Reading(240, "mm", True, health=None),
                               Reading(110, "mm", False, health=False),
                               Reading(1500, "mm", True, health=True)),
                              source="Kiểm thử UI", firmware="1.4", age_s=0.)
    panel.set_tof_overlay(frame)
    assert [tile.value.text() for tile in panel.tof_tiles] == ["200 mm", "240 mm", "Thô 110 mm", "Thô 1500 mm"]
    assert [tile.property("tone") for tile in panel.tof_tiles] == ["ok", "warn", "error", "warn"]
    assert "health" in panel.tof_tiles[1].state.text()
    assert "Kiểm thử UI" in panel.tof_caption.text()
    now[0] += .6; panel._tick()
    assert all(tile.value.text() == "—" for tile in panel.tof_tiles)
    assert all(tile.state.text() == "Hết hạn" for tile in panel.tof_tiles)
    assert not panel.schematic.tof_overlay.fresh

    invalid = build_tof_overlay((Reading(300, "mm", False, "Chưa ổn định"),), source="Kiểm thử UI")
    panel.set_tof_overlay(invalid)
    assert panel.tof_tiles[0].value.text() == "Thô 300 mm"
    assert "Ngoài vùng" not in panel.tof_tiles[0].state.text()


def test_header_distinguishes_live_replay_unknown_and_expired(cockpit):
    _, _, panel, now = cockpit
    for source, text in (("pi_lidar", "trực tiếp"), ("C1 phát lại", "phát lại"), ("unverified", "chưa xác minh")):
        scan = LidarScan(SourceStamp(source, now[0], frame_id="lidar"), (0.,), (.8,))
        panel.submit(scan, received_at=now[0])
        assert text in panel.source_badge.text()
    now[0] += 1.; panel._tick()
    assert "quá hạn" in panel.source_badge.text()
    assert panel.schematic.evidence is None
    panel.details_button.click()
    assert panel.details.isVisible() and "quá hạn" in panel.notice.text()
