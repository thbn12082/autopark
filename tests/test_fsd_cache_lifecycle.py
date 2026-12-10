"""Offline FSD cache/source lifecycle regressions. No hardware or network IO."""
import os
from concurrent.futures import Future
from unittest.mock import Mock

import numpy as np
import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.perception import places as pl
from autopark.ui.fsd_beta_panel import Fsd3DPanel


@pytest.mark.parametrize('source,frame', [('replay', 'lidar'), ('pi_lidar', 'replacement_frame')])
def test_source_discontinuity_discards_capture_pose_and_late_fix(source, frame):
    app = QApplication.instance() or QApplication([])
    now = [10.]
    panel = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    try:
        for index in range(30):
            now[0] = 10. + index * .1
            panel.submit(LidarScan(SourceStamp('pi_lidar', now[0], frame_id='lidar'), (0.,), (.6,)),
                         (0, 0, 0), 1, received_at=now[0])
        assert len(panel.live_scans()[0]) == 30
        old = Future()
        generation = panel._generation
        panel._track_job, panel._track_input = old, (generation, now[0], np.zeros(3), 1)
        place = pl.Place('offline', None, None, None)
        panel.state = pl.TrackState(pl.TRACKING, place, np.array([1., 2., 0.]))
        panel._fix_at, panel._fix_odom = now[0], (np.zeros(3), 1)
        now[0] += .01
        changed = LidarScan(SourceStamp(source, now[0], frame_id=frame), (0.,), (.9,))
        panel.submit(changed, (0, 0, 0), 1, received_at=now[0])
        assert panel._generation == generation + 1
        assert len(panel._live) == 1 and panel._live[0][1] is changed
        assert panel.live_scans()[0] == []
        assert panel.sensor_pose_now() is None
        old.set_result(pl.TrackState(pl.TRACKING, place, np.array([4., 5., 0.])))
        panel._apply_track(old)
        assert panel.state.status == pl.SEARCHING and panel.sensor_pose_now() is None
        assert panel.schematic.evidence is not None
    finally:
        panel.shutdown(); panel.close(); app.processEvents()
from dataclasses import replace
from PySide6.QtGui import QImage, QPainter
from autopark.ui import lidar_schematic as schematic
from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay
from tests.test_fsd_motion_performance import pixels, reference_faces


@pytest.mark.parametrize('dpr', [1., 1.25, 1.5, 2.])
@pytest.mark.parametrize('preset', ['bam_sau', 'nhin_lui', 'tren'])
def test_depth_batches_keep_geometry_occlusion_at_fractional_dpi(dpr, preset, monkeypatch):
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas(); canvas.resize(900, 600); canvas.use_preset(preset)
    monkeypatch.setattr(canvas, 'devicePixelRatioF', lambda: dpr)
    from autopark.perception.live_obstacles import ScanEvidence
    points = np.column_stack((np.linspace(-.4, .65, 70), np.full(70, .11)))
    canvas.set_evidence(ScanEvidence(points, np.ones(72, bool), 'offline', 70, 70))
    fast_method = canvas._paint_sorted_faces
    try:
        for pose in ((-.2, -.1, -.4), (.05, .06, .6), (.4, .2, -.8)):
            canvas.set_plan_overlay(PlanOverlay(goal=(.35, .15, .4), simulated_vehicle=pose))
            canvas._frame_key = None
            monkeypatch.setattr(canvas, '_paint_sorted_faces', fast_method)
            actual = pixels(canvas.grab())
            canvas._frame_key = None
            monkeypatch.setattr(canvas, '_paint_sorted_faces', reference_faces.__get__(canvas))
            expected = pixels(canvas.grab())
            delta = np.abs(actual.astype(int) - expected.astype(int))
            assert delta.max() <= 8
            assert delta.mean() < .03
    finally:
        canvas.close(); app.processEvents()


@pytest.mark.parametrize('gesture', ['orbit', 'target'])
def test_interactive_frames_do_not_build_throwaway_batches_and_match_reference(gesture, monkeypatch):
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas(); canvas.resize(900, 600)
    canvas.set_plan_overlay(PlanOverlay(goal=(.35, .15, .4), simulated_vehicle=(.2, .1, .6)))
    canvas.show(); app.processEvents()
    try:
        canvas.grab()
        previous = canvas._static_face_commands
        if gesture == 'orbit':
            canvas._dragging = True
            canvas.view = replace(canvas.view, azimuth_deg=73.)
        else:
            canvas._goal_preview = (.4, .3, .8)
        actual = pixels(canvas.grab())
        assert canvas._static_face_commands is previous
        canvas._frame_key = None
        monkeypatch.setattr(canvas, '_paint_sorted_faces', reference_faces.__get__(canvas))
        expected = pixels(canvas.grab())
        np.testing.assert_array_equal(actual, expected)
    finally:
        canvas.close(); app.processEvents()


def test_line_cache_is_exact_bounded_and_invalidates_on_view_and_inplace_edits(monkeypatch):
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas(); canvas.resize(900, 600)
    project = Mock(wraps=canvas._project); monkeypatch.setattr(canvas, '_project', project)
    image = QImage(900, 600, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    segments = np.array([[[.2, .1, 0.], [.4, .1, 0.]]])
    try:
        canvas._lines(painter, canvas.view, segments)
        canvas._lines(painter, canvas.view, segments.copy())
        assert project.call_count == 1
        segments[0, 1, 0] += 1e-6
        canvas._lines(painter, canvas.view, segments)
        assert project.call_count == 2
        view = replace(canvas.view, azimuth_deg=12.)
        canvas._lines(painter, view, segments)
        assert project.call_count == 3 and len(canvas._line_cache) == 1
        for i in range(40):
            segments[0, 1, 0] += 1e-6
            canvas._lines(painter, view, segments)
        assert len(canvas._line_cache) == 16
        assert canvas._line_cache_bytes <= schematic.LINE_CACHE_BYTES
    finally:
        painter.end(); canvas.close(); app.processEvents()
