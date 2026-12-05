"""BEV ToF display tests: separate from camera renderer, display geometry only, no hardware."""
from __future__ import annotations

from dataclasses import replace
import os

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication

from autopark.application.sensor_monitor import Reading
from autopark.perception.tof_overlay import build_tof_overlay
from autopark.ui.surround_view_panel import SurroundViewPanel, _SquareCanvas


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def frame(age=0.0):
    return build_tof_overlay([
        Reading(200., "mm", True, "valid", True), Reading(200., "mm", True, "valid", None),
        Reading(150., "mm", True, "valid", True), Reading(None, "mm", False, "missing", False),
    ], source="test/replay", firmware="1.0", fresh=True, age_s=age)


def test_bev_geometry_front_up_and_left_to_left(app):
    square = QRectF(0, 0, 400, 400)
    f = frame()
    for reading in f.readings:
        if reading.valid:
            origin = _SquareCanvas._tof_point(square, reading.origin_xy)
            middle = _SquareCanvas._tof_point(square, reading.arc_xy[len(reading.arc_xy)//2])
            if reading.index == 0:
                assert middle.y() < origin.y()
            elif reading.index == 1:
                assert middle.y() > origin.y()
            elif reading.index == 2:
                assert middle.x() < origin.x() and middle.y() > origin.y()
    assert not f.readings[3].arc_xy


def test_render_tof_without_camera_and_expire(app):
    now = [100.0]
    p = SurroundViewPanel(tof_clock=lambda: now[0])
    try:
        p.resize(640, 700)
        p.show()
        app.processEvents()
        f = frame(.2)
        p.set_tof_overlay(f)
        assert p.canvas._tof_overlay == f and p.canvas._pixmap is None
        assert "200" in p.tof_notice.text() and "1.0" in p.tof_notice.text()
        # Camera staleness doesn't erase independently fresh ranges.
        p.clear()
        assert p.canvas._tof_overlay == f
        image = p.canvas.grab().toImage()
        # At least one visible cyan arc/origin on the black BEV canvas; no camera pixels needed.
        cyan = sum(1 for y in range(image.height()) for x in range(image.width())
                   if (c := image.pixelColor(x, y)).blue() > 220 and c.green() > 170 and c.red() < 120)
        assert cyan > 10
        now[0] += .31
        p._expire_tof()
        assert not p.canvas._tof_overlay.fresh and all(not r.arc_xy for r in p.canvas._tof_overlay.readings)
        assert "quá hạn" in p.tof_notice.text()
    finally:
        p.close()


def test_age_only_does_not_redraw_tof(app):
    now = [100.0]
    p = SurroundViewPanel(tof_clock=lambda: now[0])
    calls = []
    draw = p.canvas.set_tof_overlay
    p.canvas.set_tof_overlay = lambda f: (calls.append(f), draw(f))
    try:
        f = frame(.1)
        p.set_tof_overlay(f)
        now[0] += .1
        p.set_tof_overlay(replace(f, age_s=.2))
        assert len(calls) == 1
        assert p._tof_at == pytest.approx(99.9)
    finally:
        p.close()
