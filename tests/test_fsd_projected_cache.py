"""Cache phép chiếu phải giữ kiểu vẽ, vùng cắt và nhận dữ liệu mới; chỉ kiểm offline."""
import os
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

from autopark.perception import surround_3d as s3
from autopark.perception.live_obstacles import ScanEvidence
from autopark.ui import lidar_schematic as schematic
from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay


@pytest.fixture
def canvas():
    app = QApplication.instance() or QApplication([])
    widget = LidarSchematicCanvas()
    widget.resize(760, 480)
    yield widget
    widget.close()
    app.processEvents()


def _render(draw, *, dpr=1., configure=None):
    image = QImage(round(760 * dpr), round(480 * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(dpr)
    image.fill(QColor("#183043"))
    painter = QPainter(image)
    try:
        if configure is not None:
            configure(painter)
        draw(painter)
    finally:
        painter.end()
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine()).copy()


def _same_picture(actual, expected):
    # Giữ ngưỡng so ảnh đang dùng cho QPicture trong bộ kiểm FSD.
    delta = np.abs(actual.astype(int) - expected.astype(int))
    assert delta.max() <= 8
    assert delta.mean() < .03


@pytest.mark.parametrize("dpr", [1., 1.25, 2.])
@pytest.mark.parametrize("change", ["pen", "antialias", "opacity", "composition", "clip"])
def test_line_commands_follow_current_painter_style_and_clip(canvas, dpr, change):
    view = canvas._current_view()
    segments = np.array([[[-.9, -.5, 0.], [.9, .5, 0.]],
                         [[-.8, .3, 0.], [.8, -.3, 0.]]])
    uv, valid = canvas._project(view, segments.reshape(-1, 3))
    lines = [QLineF(*a, *b) for (a, b), ok in zip(uv.reshape(-1, 2, 2), valid.reshape(-1, 2)) if ok.all()]
    assert len(lines) == 2

    def configure(painter, changed=False):
        painter.setPen(QPen(QColor("#e59965"), 3.25))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if changed:
            if change == "pen":
                painter.setPen(QPen(QColor("#4de0f5"), 5.5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
            elif change == "antialias":
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            elif change == "opacity":
                painter.setOpacity(.35)
            elif change == "composition":
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                painter.setPen(QPen(QColor(50, 180, 210, 125), 4.))
            elif change == "clip":
                painter.setClipRect(QRectF(0, 0, 380, 480))

    draw = lambda p: canvas._lines(p, view, segments)
    original = _render(draw, dpr=dpr, configure=configure)
    for changed in (True, False):
        style = lambda p: configure(p, changed)
        actual = _render(draw, dpr=dpr, configure=style)
        expected = _render(lambda p: p.drawLines(lines), dpr=dpr, configure=style)
        _same_picture(actual, expected)
        if changed:
            assert np.any(actual != original)
        else:
            np.testing.assert_array_equal(actual, original)


@pytest.mark.parametrize("gesture", ["orbit", "target", "oversize"])
def test_transient_lines_bypass_recording_and_keep_exact_drawing(canvas, monkeypatch, gesture):
    segments = np.array([[[-.2, -.1, 0.], [.5, .2, 0.]]])
    view = canvas._current_view()
    uv, valid = canvas._project(view, segments.reshape(-1, 3))
    assert valid.all()
    lines = [QLineF(*uv[0], *uv[1])]
    def configure(painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(.6)
    expected = _render(lambda p: p.drawLines(lines), configure=configure)
    _render(lambda p: canvas._lines(p, view, segments), configure=configure)
    if gesture == "orbit":
        canvas._dragging = True
    elif gesture == "target":
        canvas._goal_preview = (.1, .1, .3)
    else:
        monkeypatch.setattr(schematic, "LINE_CACHE_BYTES", 1)
    record = Mock(side_effect=AssertionError("Không biên dịch QPicture trong khung tạm"))
    monkeypatch.setattr(schematic, "QPicture", record)
    actual = _render(lambda p: canvas._lines(p, view, segments), configure=configure)
    np.testing.assert_array_equal(actual, expected)
    record.assert_not_called()


def _reference_shadows(canvas, painter, view):
    """Chiếu lại từng bóng từ hình học gốc, không dùng cache tư thế."""
    polygons, colors = schematic._vehicle_shadow(canvas.body)
    overlay = canvas.plan_overlay
    poses = (None, overlay.simulated_vehicle, overlay.goal)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    for pose in poses:
        geometry = polygons
        if pose is not None:
            x, y, yaw = pose
            c, s = np.cos(yaw), np.sin(yaw)
            geometry = polygons @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]) + [x, y, 0]
        uv, valid = canvas._project(view, geometry.reshape(-1, 3))
        for polygon, visible, color in zip(uv.reshape(polygons.shape[0], -1, 2),
                                           valid.reshape(polygons.shape[:2]).all(axis=1), colors):
            if visible:
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([QPointF(*point) for point in polygon]))
    painter.restore()


def test_shadow_cache_tracks_exact_pose_view_body_and_stays_bounded(canvas, monkeypatch):
    project = Mock(wraps=canvas._project)
    monkeypatch.setattr(canvas, "_project", project)
    view = canvas._current_view()
    canvas.set_plan_overlay(PlanOverlay(goal=(.4, .2, -.3), simulated_vehicle=(-.2, .1, .2)))
    render = lambda: _render(lambda p: canvas._draw_vehicle_shadow(p, view))
    first = render()
    assert project.call_count == 3
    np.testing.assert_array_equal(first, render())
    assert project.call_count == 3
    for i in range(1, 10):
        canvas.set_plan_overlay(replace(canvas.plan_overlay, simulated_vehicle=(-.2 + i * .07, .1, .2 + i * .03)))
        project.reset_mock()
        actual = render()
        assert project.call_count == 1
        assert len(canvas._shadow_cache) <= 4
        expected = _render(lambda p: _reference_shadows(canvas, p, view))
        np.testing.assert_array_equal(actual, expected)
    for change in ("view", "body"):
        if change == "view":
            view = replace(view, azimuth_deg=view.azimuth_deg + 35)
        else:
            canvas.body = replace(canvas.body, x_max=canvas.body.x_max + .03)
        project.reset_mock()
        actual = render()
        assert project.call_count == 3 and len(canvas._shadow_cache) == 3
        expected = _render(lambda p: _reference_shadows(canvas, p, view))
        np.testing.assert_array_equal(actual, expected)


def _expected_points(canvas, evidence):
    xyz = np.column_stack((evidence.points, np.full(len(evidence.points), s3.LIDAR_HEIGHT_M)))
    uv, valid = canvas._project(canvas._current_view(), xyz)
    return uv[valid]


def _cached_points(canvas):
    return np.array([(p.x(), p.y()) for p in canvas._point_cache]).reshape(-1, 2)


def test_scan_points_refresh_after_resubmit_view_resize_and_disconnect(canvas):
    points = np.array([[.6, .3], [.8, .4], [1., .5]])
    evidence = ScanEvidence(points, np.ones(72, bool), "offline", 3, 3)
    canvas.set_evidence(evidence)
    canvas.grab()
    cached = canvas._point_cache
    np.testing.assert_allclose(_cached_points(canvas), _expected_points(canvas, evidence))
    canvas.set_plan_overlay(PlanOverlay(simulated_vehicle=(.1, -.2, .3)))
    canvas.grab()
    assert canvas._point_cache is cached
    old_points = _cached_points(canvas).copy()
    # Cùng object nhưng mảng do caller giữ đã đổi: set_evidence phải làm mới điểm.
    points[:, 1] += .25
    canvas.set_evidence(evidence)
    canvas.grab()
    assert canvas._point_cache is not cached
    assert not np.array_equal(_cached_points(canvas), old_points)
    np.testing.assert_allclose(_cached_points(canvas), _expected_points(canvas, evidence))
    for change in ("view", "resize"):
        cached = canvas._point_cache
        if change == "view":
            canvas.use_preset("nhin_lui")
        else:
            canvas.resize(900, 600)
        canvas.grab()
        assert canvas._point_cache is not cached
        np.testing.assert_allclose(_cached_points(canvas), _expected_points(canvas, evidence))
    canvas.set_evidence(None)
    canvas.grab()
    assert canvas._point_cache is None
    empty = ScanEvidence(np.empty((0, 2)), np.zeros(72, bool), "offline", 0, 0)
    canvas.set_evidence(empty)
    assert not canvas.grab().isNull()
    assert canvas._point_cache.isEmpty()
