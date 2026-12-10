"""Vẽ bản đồ theo nhóm phải giữ từng pixel, cả DPI phân số và vùng chồng lặp."""
import os
import math
import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor,QImage,QPainter,QPainterPath,QPolygonF
from PySide6.QtWidgets import QApplication
from autopark.domain.types import Obstacle
from autopark.ui.items import COLOR_BOX,MapObstacleLayer


@pytest.mark.parametrize('dpr',[1.,1.25,2.])
@pytest.mark.parametrize('scale,rotation',[(91.,0.),(127.33,0.),(180.1,17.)])
@pytest.mark.parametrize('opacity,mode',[(1.,QPainter.CompositionMode.CompositionMode_SourceOver),
                                       (.6,QPainter.CompositionMode.CompositionMode_SourceOver),
                                       (1.,QPainter.CompositionMode.CompositionMode_Xor)])
def test_map_batches_match_unsplit_paths(dpr,scale,rotation,opacity,mode):
    app=QApplication.instance() or QApplication([])
    obstacles=[Obstacle(f'ban_do_{i}',(i%25)*.08-1.,(i//25)*.08-.8,.1,.1,0.,'unknown') for i in range(500)]
    obstacles.extend(Obstacle(f'ban_do_box_{i}',.1+i*.025,.2,.2,.04,i*.07,'box') for i in range(40))
    layer=MapObstacleLayer(obstacles)
    paths={kind:QPainterPath() for kind in ('unknown','box')}
    for path in paths.values():path.setFillRule(Qt.FillRule.WindingFill)
    for obstacle in obstacles:
        path=paths[obstacle.kind]
        path.addPolygon(QPolygonF([QPointF(x,y) for x,y in obstacle.corners()]))
        path.closeSubpath()
    def render(reference,shift):
        image=QImage(round(640*dpr),round(480*dpr),QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(dpr);image.fill(QColor('#15232f'))
        painter=QPainter(image)
        painter.setOpacity(opacity);painter.setCompositionMode(mode)
        painter.translate(320+shift,240-shift*.3);painter.scale(scale,-scale);painter.rotate(rotation)
        try:
            if reference:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing,False)
                painter.setPen(Qt.PenStyle.NoPen)
                for kind,color in (('unknown',QColor('#293b49')),('box',COLOR_BOX)):
                    painter.setBrush(color);painter.drawPath(paths[kind])
            else:layer.paint(painter,None)
        finally:painter.end()
        return np.frombuffer(image.constBits(),np.uint8).copy()
    for shift in (0.,7.3,-12.8):
        np.testing.assert_array_equal(render(False,shift),render(True,shift))
    assert layer.obstacle_count==len(obstacles)
    assert layer.paths['unknown'].boundingRect()==paths['unknown'].boundingRect()
