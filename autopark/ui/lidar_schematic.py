"""Cảnh 3D sơ đồ chỉ từ điểm LiDAR C1, có cả CPU/Qt; không cần bản đồ hay 3DGS.

Chấm vàng là điểm đo ở mặt quét 16 cm. Tấm cam là hình học suy ra ở chiều
cao giả định 20 cm, không phải đo độ cao/vật thể. Vạch xám chỉ các dải góc
không có điểm dùng được. Không tô vùng chưa biết thành sàn có thể lái.
"""
from __future__ import annotations

from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.ui import theme


SCHEMATIC_PRESETS = {
    "bam_sau": s3.View(azimuth_deg=180.0, elevation_deg=38.0, distance_m=2.8, fov_deg=70.0),
    "bam_cao": s3.View(azimuth_deg=180.0, elevation_deg=60.0, distance_m=3.4, fov_deg=70.0),
    "nhin_lui": s3.View(azimuth_deg=0.0, elevation_deg=38.0, distance_m=2.8, fov_deg=70.0),
    "tren": s3.View(azimuth_deg=180.0, elevation_deg=89.5, distance_m=3.4, fov_deg=70.0),
}


class LidarSchematicCanvas(QWidget):
    """Sơ đồ phối cảnh nhẹ, hỗ trợ kéo xoay và zoom không cần dựng lại texture."""

    def __init__(self, parent=None, *, body=None, lidar_xy=None):
        super().__init__(parent)
        from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY

        self.body = body or BODY
        self.lidar_xy = LIDAR_MOUNT_XY if lidar_xy is None else lidar_xy
        self.view = SCHEMATIC_PRESETS["bam_sau"]
        self.evidence: lo.ScanEvidence | None = None
        self.walls: lo.Walls | None = None
        self.on_manual_view = None
        self._drag = None
        self.setMinimumSize(420, 280)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_evidence(self, evidence: lo.ScanEvidence | None) -> None:
        self.evidence = evidence
        self.walls = (None if evidence is None else lo.obstacle_walls(evidence.points, self.lidar_xy,
                                                                      body=self.body))
        self.update()

    def use_preset(self, key: str) -> None:
        self.view = SCHEMATIC_PRESETS[key]
        self.update()

    @staticmethod
    def _project(view, points):
        u, v, ok = view.project(points)
        # Giới hạn toạ độ để không truyền số vô cực/cực lớn vào QPainter.
        good = ok & np.isfinite(u) & np.isfinite(v) & (np.abs(u) < 1e5) & (np.abs(v) < 1e5)
        return np.column_stack((u, v)), good

    def _lines(self, painter, view, segments):
        segments = np.asarray(segments, np.float64).reshape(-1, 2, 3)
        projected, valid = self._project(view, segments.reshape(-1, 3))
        projected = projected.reshape(-1, 2, 2)
        lines = [QLineF(*a, *b) for (a, b), ok in zip(projected, valid.reshape(-1, 2)) if ok.all()]
        if lines:
            painter.drawLines(lines)

    @staticmethod
    def _poly(painter, xy):
        painter.drawPolygon(QPolygonF([QPointF(*p) for p in xy]))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BG))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        view = replace(self.view, width=max(1, self.width()), height=max(1, self.height()))

        # Lưới chỉ để thấy tỷ lệ; nền không phải vùng LiDAR xác nhận là trống.
        r = lo.MAX_RANGE_M
        grid = []
        for value in np.arange(-r, r + 1e-9, 0.4):
            grid += [((value, -r, 0), (value, r, 0)), ((-r, value, 0), (r, value, 0))]
        painter.setPen(QPen(QColor("#34434e"), 1))
        self._lines(painter, view, grid)

        evidence = self.evidence
        if evidence is not None:
            origin = np.asarray(self.lidar_xy)
            sectors = np.flatnonzero(~evidence.covered)
            ang = (sectors + 0.5) * (2 * math.pi / len(evidence.covered))
            vec = np.column_stack((np.cos(ang), np.sin(ang)))
            a = np.column_stack((origin + 0.30 * vec, np.full(len(vec), s3.LIDAR_HEIGHT_M)))
            b = np.column_stack((origin + 0.38 * vec, np.full(len(vec), s3.LIDAR_HEIGHT_M)))
            painter.setPen(QPen(QColor("#8996a0"), 2, Qt.PenStyle.DashLine))
            self._lines(painter, view, np.stack((a, b), axis=1))

        # Hình hộp thân xe đo thật (cao giả định), không phải xe nhận diện từ ảnh.
        b = self.body
        corners = [(b.x_min, b.y_min), (b.x_max, b.y_min), (b.x_max, b.y_max), (b.x_min, b.y_max)]
        box = np.array([[x, y, z] for z in (0, s3.BODY_HEIGHT_M) for x, y in corners])
        faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
        quads = [(box[list(face)], QColor("#728598"), QColor("#bbcbd6")) for face in faces]
        if self.walls is not None:
            for edge in self.walls.top_edges:
                a, b = edge
                bottom_a, bottom_b = a.copy(), b.copy()
                bottom_a[2] = bottom_b[2] = 0
                quads.append((np.array([bottom_a, bottom_b, b, a]), QColor(210, 120, 56, 62), QColor("#ff9e64")))
        eye, _, _, forward = view.basis()
        # Painter: vẽ mặt xa trước. Không khẳng định chiều cao thật của tấm cam.
        for points, fill, outline in sorted(quads, key=lambda q: float((q[0].mean(axis=0) - eye) @ forward),
                                            reverse=True):
            uv, ok = self._project(view, points)
            if ok.all():
                painter.setPen(QPen(outline, 1))
                painter.setBrush(fill)
                self._poly(painter, uv)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        front = np.array([[0, 0, s3.BODY_HEIGHT_M + .002], [0.3, 0, s3.BODY_HEIGHT_M + .002]])
        painter.setPen(QPen(QColor("#c4f3eb"), 3))
        self._lines(painter, view, [front])

        if evidence is not None:
            points = np.column_stack((evidence.points, np.full(len(evidence.points), s3.LIDAR_HEIGHT_M)))
            uv, ok = self._project(view, points)
            painter.setPen(QPen(QColor("#ffd166"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if ok.any():
                painter.drawPoints(QPolygonF([QPointF(*p) for p in uv[ok]]))
        else:
            painter.setPen(QColor(theme.TEXT_DIM))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Không có vòng LiDAR mới — chưa biết môi trường")
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.position(), self.view)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self.on_manual_view:
                self.on_manual_view()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            p, base = self._drag
            delta = event.position() - p
            self.view = replace(base, azimuth_deg=base.azimuth_deg - .4 * delta.x(),
                                elevation_deg=max(15, min(89.5, base.elevation_deg + .3 * delta.y())))
            self.update()

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        distance = self.view.distance_m * 1.1 ** (-event.angleDelta().y() / 120.0)
        self.view = replace(self.view, distance_m=max(.6, min(8.0, distance)))
        self.update()
