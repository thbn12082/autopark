"""Hình chiếu bằng của cùng mẫu coupe 3D cho sa bàn, FSD, BEV và vệt lái."""
from __future__ import annotations

from functools import lru_cache
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform

from autopark.perception.bev import EgoBox
from autopark.ui.fsd_vehicle_mesh import PEARL
from autopark.ui.vehicle_surface import shaded_vehicle, smooth_brushes


@lru_cache(maxsize=24)
def _top_view(rear, front, half, wheelbase, paint, lights=0):
    """Chiếu thẳng từ trên xuống một lần theo cấu hình, trục dọc xe là +x."""
    box = EgoBox(rear, front, -half, half)
    faces, centres, colors, normals, corners = shaded_vehicle(box, wheelbase, paint, False, lights)
    length = front - rear
    width, height = 768, max(2, round(768*half*2/length))
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    ids = np.flatnonzero(normals[:, 2] > 1e-6)
    ids = ids[np.argsort(centres[ids, 2], kind="stable")]
    projected = (faces[ids, :, :2]-[rear, -half])*[width/length, height/(2*half)]
    brushes = smooth_brushes(colors, corners, ids, projected)
    painter = QPainter(image)
    try:
        painter.setPen(Qt.PenStyle.NoPen)
        for i, quad in zip(ids, projected):
            painter.setBrush(brushes[i])
            painter.drawPolygon(QPolygonF([QPointF(*point) for point in quad]))
    finally:
        painter.end()
    return image.scaledToWidth(384, Qt.TransformationMode.SmoothTransformation)


def prepare_drive_art(cfg):
    """Dựng sẵn xe đứng, tiến và lùi trước khi FSD mượn cổng điều khiển."""
    rear = -cfg.rear_overhang
    front = cfg.wheelbase + cfg.front_overhang
    half = cfg.width / 2
    box = EgoBox(rear, front, -half, half)
    for light in (0, -1, 1):
        # Hình chiếu bằng cũng chuẩn bị màu cho lưới 3D chi tiết.
        _top_view(rear, front, half, cfg.wheelbase, PEARL, light)
        shaded_vehicle(box, cfg.wheelbase, PEARL, True, light)


def _pen(color, width, dashed=False):
    pen = QPen(QColor(color), width)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if dashed:
        pen.setStyle(Qt.PenStyle.DashLine)
    return pen


def _shell():
    """Đường bao cho bóng và ô đích, đối xứng qua trục dọc."""
    edge = QPainterPath(QPointF(0, 0))
    edge.cubicTo(0, .81, .01, 1., .16, 1.)
    edge.cubicTo(.37, 1., .44, .93, .73, .99)
    edge.cubicTo(.95, 1.04, 1., .91, 1., 0)
    edge.connectPath(QTransform.fromScale(1, -1).map(edge.toReversed()))
    edge.closeSubpath()
    return edge


_SHELL = _shell()


def _goal(painter, outline):
    tint = QColor(outline)
    tint.setAlpha(24)
    painter.fillPath(_SHELL, tint)
    painter.strokePath(_SHELL, _pen(outline, 1.4, True))
    arrow = QPainterPath(QPointF(.65, 0))
    arrow.lineTo(.873, 0)
    arrow.moveTo(.821, -.172)
    arrow.lineTo(.873, 0)
    arrow.lineTo(.821, .172)
    painter.strokePath(arrow, _pen(outline, 1.6))


def paint_vehicle(painter, rear, wheelbase, front, half, body, glass, outline,
                  steer=0., dashed=False, lights=0, shadow=True):
    """Giữ gốc trục sau, hướng lái và tín hiệu tiến/lùi trong hệ mét của sa bàn."""
    length = front - rear
    if length <= 0 or half <= 0:
        return
    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if dashed or body.alpha() < 120:
            painter.translate(rear, 0)
            painter.scale(length, half)
            _goal(painter, outline)
            return
        if shadow:
            for offset, alpha in ((.048, 18), (.022, 42)):
                transform = QTransform().translate(rear-length*.003, -half*offset)
                painter.fillPath(transform.scale(length, half).map(_SHELL), QColor(0, 0, 0, alpha))
        area = QRectF(rear, -half, length, 2*half)
        painter.setClipRect(area, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(area, _top_view(rear, front, half, wheelbase, body.name(), lights))
        if abs(steer) > 1e-4:
            # Góc lái tính theo mét trước khi chuyển sang tọa độ chuẩn hóa của hình xe.
            tire = QPainterPath()
            tire.addRoundedRect(QRectF(-length*.074, -half*.044, length*.148, half*.088),
                                half*.04, half*.04)
            for side in (-1, 1):
                transform = QTransform().translate(wheelbase, side*half*.79)
                painter.fillPath(transform.rotate(math.degrees(steer)).map(tire), QColor("#778390"))
    finally:
        painter.restore()


def paint_bev_vehicle(image, pixel, box):
    """Vẽ xe trên nền BGR của bộ ghép. Mũi xe ở trên, bên trái xe ở trái ảnh."""
    from autopark.perception.surround_view import BODY

    x0, y0 = pixel(box.x_max, box.y_max)
    x1, y1 = pixel(box.x_min, box.y_min)
    canvas = QImage(image.data, image.shape[1], image.shape[0], image.strides[0],
                    QImage.Format.Format_BGR888)
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate(x0, y1)
        painter.rotate(-90)
        painter.drawImage(QRectF(0., 0., y1-y0, x1-x0),
                          _top_view(BODY.x_min, BODY.x_max, (BODY.y_max-BODY.y_min)/2, .210, PEARL))
    finally:
        painter.end()
