"""Nhóm mặt xe động phải giữ đúng màu, thứ tự che khuất và trạng thái bút."""
from dataclasses import replace
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

from autopark.ui.lidar_schematic import LidarSchematicCanvas, SCHEMATIC_PRESETS


@pytest.mark.parametrize("order", [
    [0, 1, 2, 3, 4, 5, 6, 7],
    [2, 3, 6, 0, 4, 1, 7, 5],
    [6, 0, 2, 7, 3, 1, 4, 5],
])
@pytest.mark.parametrize("dpr", [1.0, 1.5, 2.0])
@pytest.mark.parametrize("clipped", [False, True])
def test_grouped_faces_match_individual_depth_sorted_paint(order, dpr, clipped):
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas()
    colors = tuple(QColor(color) for color in
                   ("#dce3ed", "#153243", "#b6a0ef", "#635785", "#26212e", "#efefef"))
    moving = np.array([False, False, True, True, True, True, False, False])
    order = np.array(order)
    geometry = np.array([[(12+i*5, 8+i*4), (67+i*2, 11+i*3),
                         (58+i*4, 66+i*2), (9+i*3, 55+i*3)] for i in range(8)], float)
    polygons = geometry[order]
    view = replace(SCHEMATIC_PRESETS["bam_sau"], width=120, height=100)
    clip = QRectF(29, 24, 55, 46) if clipped else None
    images = []
    try:
        for reference in (True, False):
            image = QImage(round(120*dpr), round(100*dpr), QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            image.fill(QColor("#0b111a"))
            painter = QPainter(image)
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(QPen(QColor("red"), 4))
                if clip is not None:
                    painter.setClipRect(clip)
                if reference:
                    for index, uv in zip(order, polygons):
                        wall = bool(index >= 6)
                        polygon = QPolygonF([QPointF(*p) for p in uv])
                        # Giữ nguyên vật liệu tường hiện tại, chỉ đối chiếu thứ tự và cách nhóm.
                        fill = canvas._wall_color(index - 6) if wall else colors[index]
                        canvas._paint_face(painter, (polygon, fill, wall))
                else:
                    canvas._motion_clip = clip
                    canvas._paint_sorted_faces(painter, view, order, polygons, colors, 6, moving, None)
            finally:
                painter.end()
            images.append(bytes(image.constBits()))
        assert images[0] == images[1]
    finally:
        canvas.close()
        app.processEvents()


@pytest.mark.parametrize("preset", ["bam_sau", "bam_cao", "nhin_lui", "tren"])
def test_new_lidar_walls_reuse_car_cache_and_match_uncached_render(preset, monkeypatch):
    from autopark.perception.live_obstacles import ScanEvidence
    from autopark.ui.lidar_schematic import PlanOverlay
    from tests.test_fsd_motion_performance import pixels, reference_faces

    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas()
    canvas.resize(760, 480)
    canvas.use_preset(preset)
    canvas.set_plan_overlay(PlanOverlay(goal=(.35, .15, .4)))
    optimized = canvas._paint_sorted_faces
    previous = None
    try:
        for offset in (-.18, .11, .38):
            points = np.column_stack((np.linspace(-.4, .65, 70), np.full(70, offset)))
            canvas.set_evidence(ScanEvidence(points, np.ones(72, bool), "test", 70, 70))
            monkeypatch.setattr(canvas, "_paint_sorted_faces", optimized)
            actual = pixels(canvas.grab())
            if previous is not None:
                assert canvas._static_face_commands is previous
            previous = canvas._static_face_commands
            assert all(not item[2] for item in previous)
            canvas._frame_key = None
            monkeypatch.setattr(canvas, "_paint_sorted_faces", reference_faces.__get__(canvas))
            expected = pixels(canvas.grab())
            delta = np.abs(actual.astype(int) - expected.astype(int))
            assert delta.max() <= 8 and delta.mean() < .03
        monkeypatch.setattr(canvas, "_paint_sorted_faces", optimized)
        canvas.set_plan_overlay(PlanOverlay(goal=(-.2, .25, -.6)))
        canvas.grab()
        assert canvas._static_face_commands is not previous
    finally:
        canvas.close()
        app.processEvents()
