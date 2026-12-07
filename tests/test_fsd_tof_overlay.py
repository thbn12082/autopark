"""ToF distance arcs are an independent, observation-only FSD overlay."""
from __future__ import annotations

import math
import os
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from autopark.application.sensor_monitor import Reading
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.perception.tof_overlay import TOF_DISPLAY_Z_M, build_tof_overlay, empty_tof_overlay
from autopark.ui.fsd_beta_panel import FsdBetaPanel
from autopark.ui.lidar_schematic import SCHEMATIC_PRESETS
from autopark.ui.splat_gl import SplatGLWidget


def make_frame(age=None):
    return build_tof_overlay((Reading(200, "mm", True, health=True),
                              Reading(240, "mm", True, health=None),
                              Reading(100, "mm", False, "Lỗi", health=False),
                              Reading(1500, "mm", True, health=True)),
                             source="test ESP32", firmware="1.0", age_s=age)


def test_cpu_draws_only_valid_range_arcs_and_no_fake_c1(monkeypatch):
    app = QApplication.instance() or QApplication([])
    now = [10.0]
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    try:
        frame = make_frame()
        panel.set_tof_overlay(frame)
        assert panel.schematic.evidence is None and panel.schematic.walls is None
        assert panel.schematic.tof_overlay == frame
        text = panel.tof_notice.text()
        for token in ("test ESP32", "1.0", "Trước", "200 mm", "Giữa đuôi", "240 mm", "Góc đuôi trái",
                      "Góc đuôi phải"):
            assert token.casefold() in text.casefold()
        assert "4–5 cm" not in text                  # dòng chú giải dài đã bỏ khỏi khung (07/12/2026)
        # Geometry stays separate from C1 and consists of only the low return arcs.
        lines = Mock()
        monkeypatch.setattr(panel.schematic, "_lines", lines)
        image = QImage(640, 480, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        try:
            panel.schematic._draw_tof_overlay(painter, SCHEMATIC_PRESETS["bam_cao"])
        finally:
            painter.end()
        assert lines.call_count == 2
        for call, reading in zip(lines.call_args_list, frame.readings[:2]):
            segments = call.args[2]
            arc = np.asarray(reading.arc_xy)
            expected = np.stack((arc[:-1], arc[1:]), axis=1)
            if reading.health is None:
                expected = expected[::2]
            assert segments.shape == (len(expected), 2, 3)
            np.testing.assert_allclose(segments[:, :, :2], expected)
            np.testing.assert_allclose(segments[:, :, 2], TOF_DISPLAY_Z_M)
        panel.set_tof_overlay(empty_tof_overlay("ToF không mới"))
        lines.reset_mock()
        painter = QPainter(image)
        try:
            panel.schematic._draw_tof_overlay(painter, SCHEMATIC_PRESETS["bam_cao"])
        finally:
            painter.end()
        assert lines.call_count == 0
        assert "ToF không mới" in panel.tof_notice.text()
    finally:
        panel.shutdown()
        panel.close()
        app.processEvents()


def test_tof_and_c1_expire_separately_and_age_is_not_renewed_by_repoll():
    app = QApplication.instance() or QApplication([])
    now = [10.0]
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    try:
        scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.,), (.8,))
        panel.submit(scan, received_at=now[0])
        frame = make_frame(age=.3)
        panel.set_tof_overlay(frame)
        evidence, walls = panel.schematic.evidence, panel.schematic.walls
        now[0] = 10.1
        panel.set_tof_overlay(replace(frame, age_s=.4))
        assert panel.schematic.evidence is evidence and panel.schematic.walls is walls
        now[0] = 10.21
        panel._tick()
        assert not panel.schematic.tof_overlay.fresh and "quá hạn" in panel.tof_notice.text()
        assert panel.schematic.evidence is evidence
        now[0] = 10.65
        panel.set_tof_overlay(make_frame(age=.01))
        now[0] = 10.80
        panel._tick()
        assert panel.schematic.evidence is None and panel.schematic.walls is None
        assert panel.schematic.tof_overlay.fresh
        panel.set_tof_overlay(None)
        assert panel.schematic.tof_overlay is None and "chưa có dữ liệu" in panel.tof_notice.text()
    finally:
        panel.shutdown()
        panel.close()
        app.processEvents()


def test_gl_vertices_transform_arcs_only_with_valid_pose():
    frame = make_frame()
    pose = (1.0, 2.0, math.pi / 2)
    vertices = SplatGLWidget._tof_world_vertices(frame, pose)
    # First arc uses solid segments, second uses every other segment to show health unknown.
    expected = []
    for reading in frame.readings[:2]:
        arc = np.asarray(reading.arc_xy)
        transformed = np.column_stack((1.0 - arc[:, 1], 2.0 + arc[:, 0], np.full(len(arc), TOF_DISPLAY_Z_M)))
        segments = np.stack((transformed[:-1], transformed[1:]), axis=1)
        if reading.health is None:
            segments = segments[::2]
        expected.append(segments.reshape(-1, 3))
    np.testing.assert_allclose(vertices[:, :3], np.concatenate(expected), atol=1e-6)
    np.testing.assert_allclose(vertices[0, 3:6], (0x4d/255, 0xe0/255, 0xf5/255))
    for invalid in (None, (1., 2.), (math.nan, 0., 0.)):
        assert SplatGLWidget._tof_world_vertices(frame, invalid).shape == (0, 7)
    assert SplatGLWidget._tof_world_vertices(empty_tof_overlay(), pose).shape == (0, 7)


def test_fsd_gl_overlay_is_cleared_on_fallback_and_keeps_readouts(monkeypatch):
    app = QApplication.instance() or QApplication([])
    panel = FsdBetaPanel(library=([], []), use_gl=False)
    # Stub the GL layer itself; no hardware is required to test panel dispatch.
    canvas = QWidget()
    canvas.set_tof_overlay = Mock()
    canvas.error = None
    canvas.shutdown = Mock()
    panel.stack.addWidget(canvas)
    panel.canvas = canvas
    panel.stack.setCurrentWidget(canvas)
    monkeypatch.setattr(panel, "vehicle_pose_now", lambda: np.array([1., 2., .5]))
    try:
        frame = make_frame()
        panel.set_tof_overlay(frame)
        assert canvas.set_tof_overlay.call_args.args[0] == frame
        np.testing.assert_array_equal(canvas.set_tof_overlay.call_args.args[1], (1., 2., .5))
        # No saved map can be shown on this panel, so scene update falls back to CPU.
        panel._refresh_scene()
        assert panel.stack.currentWidget() is panel.schematic
        assert canvas.set_tof_overlay.call_args.args == (frame, None)
        assert panel.schematic.tof_overlay == frame and "200 mm" in panel.tof_notice.text()
    finally:
        panel.shutdown()
        panel.close()
        app.processEvents()
