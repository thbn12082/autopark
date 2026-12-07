"""Cảnh 3D sơ đồ từ C1 và lớp cung ToF quan sát, bằng CPU/Qt.

Chấm vàng là điểm đo ở mặt quét 16 cm. Tấm cam là hình học suy ra ở chiều
cao giả định 20 cm, không phải đo độ cao/vật thể. Vạch xám chỉ các dải góc
không có điểm dùng được. Cung xanh là khoảng cách ToF ước lượng theo góc gá;
không phải vật thể hoặc chiều cao đo được. Không tô vùng chưa biết thành sàn có thể lái.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

import numpy as np
from PySide6.QtCore import QLineF, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.perception.tof_overlay import TOF_DISPLAY_Z_M, TofOverlayFrame
from autopark.ui import theme


SCHEMATIC_PRESETS = {
    "bam_sau": s3.View(azimuth_deg=180.0, elevation_deg=38.0, distance_m=2.8, fov_deg=70.0),
    "bam_cao": s3.View(azimuth_deg=180.0, elevation_deg=60.0, distance_m=3.4, fov_deg=70.0),
    "nhin_lui": s3.View(azimuth_deg=0.0, elevation_deg=38.0, distance_m=2.8, fov_deg=70.0),
    "tren": s3.View(azimuth_deg=180.0, elevation_deg=89.5, distance_m=3.4, fov_deg=70.0),
}


CLICK_PX = 4.0                 # nhấn–thả dịch ít hơn chừng này là bấm (chọn ô), nhiều hơn là kéo xoay
SLOT_PICK_PX = 28.0            # bấm ngoài đa giác ô nhưng gần tâm ô hơn chừng này vẫn chọn ô đó
OVERLAY_Z_M = 0.004            # lớp phủ nằm sát mặt sàn, trên lưới


@dataclass(frozen=True)
class PlanOverlay:
    """Ô đỗ và đường đi trong HỆ XE (gốc tâm trục sau, x trước, y trái), để vẽ lên sơ đồ (thêm 07/12/2026)."""

    slots: tuple = ()            # ((số thứ tự 0.., góc (4, 2)), ...)
    chosen: int | None = None
    path: tuple = ()             # ((điểm (N, 2), hướng +1 tiến / -1 lùi), ...)
    obstacles: tuple = ()        # (góc (4, 2), ...): vật cản của phiên đỗ (sa bàn + vật LiDAR đã chèn)

    @property
    def empty(self) -> bool:
        return not self.slots and not self.path and not self.obstacles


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
        self.tof_overlay: TofOverlayFrame | None = None
        self.on_manual_view = None
        self.on_slot_clicked = None              # callback(chỉ số ô) khi bấm vào một ô trên lớp phủ
        self.plan_overlay: PlanOverlay | None = None
        self._drag = None
        self._dragging = False
        self.setMinimumSize(420, 280)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_evidence(self, evidence: lo.ScanEvidence | None) -> None:
        self.evidence = evidence
        self.walls = (None if evidence is None else lo.obstacle_walls(evidence.points, self.lidar_xy,
                                                                      body=self.body))
        self.update()

    def set_tof_overlay(self, frame: TofOverlayFrame | None) -> None:
        """Lớp riêng, không sửa điểm hoặc tấm đứng C1; không dựng vùng trống."""
        previous = self.tof_overlay
        self.tof_overlay = frame
        def geometry(value):
            if value is None or not value.fresh:
                return ()
            return tuple((r.arc_xy, r.health) for r in value.readings if r.valid and r.health is not False)
        # age_s đổi mỗi lần poll, nhưng không cần sơn lại khi hình học giống hệt.
        if geometry(frame) != geometry(previous):
            self.update()

    def _draw_tof_overlay(self, painter, view) -> None:
        frame = self.tof_overlay
        if frame is None or not frame.fresh:
            return
        for reading in frame.readings:
            if not reading.valid or reading.health is False or len(reading.arc_xy) < 2:
                continue
            xy = np.asarray(reading.arc_xy, np.float64)
            if not np.isfinite(xy).all():
                continue
            # Mặt phẳng gá ước lượng, không suy ra độ cao hoặc khối đứng từ số đo ToF.
            xyz = np.column_stack((xy, np.full(len(xy), TOF_DISPLAY_Z_M)))
            segments = np.stack((xyz[:-1], xyz[1:]), axis=1)
            # Mỗi đoạn cung ngắn hơn nét đứt của Qt; chọn cách một đoạn để dấu health
            # chưa rõ luôn phân biệt được với dữ liệu có health riêng.
            unknown = reading.health is None
            if unknown:
                segments = segments[::2]
            cap = Qt.PenCapStyle.FlatCap if unknown else Qt.PenCapStyle.RoundCap
            painter.setPen(QPen(QColor("#4de0f5"), 2 if unknown else 3, Qt.PenStyle.SolidLine, cap))
            self._lines(painter, view, segments)

    def set_plan_overlay(self, overlay: PlanOverlay | None) -> None:
        """Ô đỗ và đường đi (hệ xe). Chỉ vẽ lại khi khác lần trước."""
        if overlay is not None and overlay.empty:
            overlay = None
        if _overlay_key(overlay) != _overlay_key(self.plan_overlay):
            self.plan_overlay = overlay
            self.update()

    def _slot_screen(self, view):
        """[(chỉ số, đa giác màn hình (4, 2) hay None, tâm màn hình hay None)] của các ô trên lớp phủ."""
        out = []
        overlay = self.plan_overlay
        if overlay is None:
            return out
        for index, corners in overlay.slots:
            xy = np.asarray(corners, np.float64)
            xyz = np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M)))
            uv, ok = self._project(view, xyz)
            centre_uv, centre_ok = self._project(view, np.array([[*xy.mean(axis=0), OVERLAY_Z_M]]))
            out.append((index, uv if ok.all() else None, centre_uv[0] if centre_ok[0] else None))
        return out

    def _draw_plan_overlay(self, painter, view) -> None:
        overlay = self.plan_overlay
        if overlay is None:
            return
        painter.setPen(QPen(QColor("#7d8a95"), 1))
        painter.setBrush(QColor(125, 138, 149, 60))
        for corners in overlay.obstacles:
            xy = np.asarray(corners, np.float64)
            uv, ok = self._project(view, np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M))))
            if ok.all():
                self._poly(painter, uv)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for points, direction in overlay.path:
            xy = np.asarray(points, np.float64)
            if len(xy) < 2:
                continue
            xyz = np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M)))
            colour = QColor("#3ad1b0") if direction >= 0 else QColor("#ffa24c")
            painter.setPen(QPen(colour, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            self._lines(painter, view, np.stack((xyz[:-1], xyz[1:]), axis=1))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        for index, uv, centre in self._slot_screen(view):
            chosen = index == overlay.chosen
            painter.setPen(QPen(QColor("#5be3a6") if chosen else QColor("#9fc3d6"), 3 if chosen else 2))
            painter.setBrush(QColor(91, 227, 166, 70) if chosen else QColor(159, 195, 214, 28))
            if uv is not None:
                self._poly(painter, uv)
            if centre is not None:
                painter.setPen(QColor("#f2fbff"))
                painter.drawText(QPointF(centre[0] - 4, centre[1] + 5), str(index + 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def slot_at(self, x: float, y: float) -> int | None:
        """Chỉ số ô ở điểm màn hình (x, y): trong đa giác, không thì tâm gần nhất trong SLOT_PICK_PX."""
        from PySide6.QtCore import QPointF as _P
        view = replace(self.view, width=max(1, self.width()), height=max(1, self.height()))
        best, best_d = None, SLOT_PICK_PX
        for index, uv, centre in self._slot_screen(view):
            if uv is not None and QPolygonF([_P(*p) for p in uv]).containsPoint(_P(x, y), Qt.FillRule.OddEvenFill):
                return index
            if centre is not None:
                d = math.hypot(centre[0] - x, centre[1] - y)
                if d < best_d:
                    best, best_d = index, d
        return best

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

    @staticmethod
    def _quad_geometry(body, top_edges):
        """Từng mặt thân/tấm đứng như trước, gom thành mảng để chiếu một lượt."""
        corners = [(body.x_min, body.y_min), (body.x_max, body.y_min),
                   (body.x_max, body.y_max), (body.x_min, body.y_max)]
        box = np.array([[x, y, z] for z in (0, s3.BODY_HEIGHT_M) for x, y in corners])
        faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
        body_quads = box[np.asarray(faces)]
        body_centers = body_quads.mean(axis=1)
        body_count = len(body_quads)
        if top_edges is None or not len(top_edges):
            return body_quads, body_centers, body_count
        top_edges = np.asarray(top_edges)
        bottom_edges = top_edges.copy()
        bottom_edges[:, :, 2] = 0
        walls = np.stack((bottom_edges[:, 0], bottom_edges[:, 1], top_edges[:, 1], top_edges[:, 0]), axis=1)
        # Tính tâm tấm trước khi ghép hai dtype; giữ độ chính xác của phép sắp xếp cũ.
        centers = np.concatenate((body_centers, walls.mean(axis=1)), axis=0)
        return np.concatenate((body_quads, walls), axis=0), centers, body_count

    @classmethod
    def _project_quads(cls, view, quads, centers):
        """Chiếu toàn bộ đỉnh, bỏ mặt không hợp lệ, xếp xa trước (giữ thứ tự khi cùng độ sâu)."""
        uv, ok = cls._project(view, quads.reshape(-1, 3))
        visible = np.flatnonzero(ok.reshape(-1, 4).all(axis=1))
        eye, _, _, forward = view.basis()
        # Chỉ sắp các mặt khả kiến. Không đưa giá trị NaN/inf vào sắp xếp hay QPainter.
        depth = (centers[visible] - eye) @ forward
        finite = np.isfinite(depth)
        order = visible[finite][np.argsort(-depth[finite], kind="stable")]
        return order, uv.reshape(-1, 4, 2)[order]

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
        self._draw_plan_overlay(painter, view)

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
        top_edges = self.walls.top_edges if self.walls is not None else None
        quads, centers, body_count = self._quad_geometry(self.body, top_edges)
        order, polygons = self._project_quads(view, quads, centers)
        styles = ((QColor("#728598"), QPen(QColor("#bbcbd6"), 1)),
                  (QColor(210, 120, 56, 62), QPen(QColor("#ff9e64"), 1)))
        # Painter: vẽ mặt xa trước. Không khẳng định chiều cao thật của tấm cam.
        previous_style = -1
        for index, uv in zip(order, polygons):
            style = int(index >= body_count)
            if style != previous_style:
                fill, pen = styles[style]
                painter.setPen(pen)
                painter.setBrush(fill)
                previous_style = style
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
            text = "Không có vòng LiDAR mới — chưa biết môi trường"
            # chữ ở mép trên để không đè lên hình xe hay ô/đường
            painter.drawText(self.rect().adjusted(0, 48, 0, 0), Qt.AlignmentFlag.AlignHCenter, text)
        self._draw_tof_overlay(painter, view)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.position(), self.view)
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            p, base = self._drag
            delta = event.position() - p
            if not self._dragging and abs(delta.x()) + abs(delta.y()) < CLICK_PX:
                return
            if not self._dragging:
                self._dragging = True                # 07/12/2026: chỉ bỏ góc nhìn đặt sẵn khi kéo thật
                if self.on_manual_view:
                    self.on_manual_view()
            self.view = replace(base, azimuth_deg=base.azimuth_deg - .4 * delta.x(),
                                elevation_deg=max(15, min(89.5, base.elevation_deg + .3 * delta.y())))
            self.update()

    def mouseReleaseEvent(self, event):
        clicked = (self._drag is not None and not self._dragging
                   and event.button() == Qt.MouseButton.LeftButton)
        self._drag = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if clicked and self.on_slot_clicked is not None:
            index = self.slot_at(event.position().x(), event.position().y())
            if index is not None:
                self.on_slot_clicked(index)

    def wheelEvent(self, event):
        distance = self.view.distance_m * 1.1 ** (-event.angleDelta().y() / 120.0)
        self.view = replace(self.view, distance_m=max(.6, min(8.0, distance)))
        self.update()


def _overlay_key(overlay: PlanOverlay | None):
    if overlay is None:
        return None
    slots = tuple((i, tuple(np.round(np.asarray(c, float), 4).ravel())) for i, c in overlay.slots)
    path = tuple((tuple(np.round(np.asarray(p, float), 4).ravel()), d) for p, d in overlay.path)
    obstacles = tuple(tuple(np.round(np.asarray(c, float), 4).ravel()) for c in overlay.obstacles)
    return slots, overlay.chosen, path, obstacles
