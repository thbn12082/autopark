"""Lớp vẽ riêng cho FSD 2D; không sửa bản đồ, định vị hoặc quyền điều khiển."""
from functools import lru_cache
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsRectItem
from autopark.perception.bev import EgoBox
from autopark.perception import live_obstacles as lo
from autopark.ui.items import MapObstacleLayer, paint_car
from autopark.ui.scan_view import ScanView


@lru_cache(maxsize=1)
def unknown_brush():
    """Vân đục, không bị đậm tại chỗ các nhóm ô bản đồ chồng nhau."""
    texture=QPixmap(32,32);texture.fill(QColor('#142330'))
    p=QPainter(texture);p.setPen(QPen(QColor('#223747'),1))
    p.drawLine(0,32,32,0);p.end()
    return QBrush(texture)


def metric_unknown_brush(painter):
    """Vân giữ khoảng cách theo pixel khi sa bàn zoom hoặc dịch chuyển."""
    brush = QBrush(unknown_brush())
    inverse, valid = painter.worldTransform().inverted()
    if valid:
        brush.setTransform(inverse)
    return brush


class FsdUnknownBackdrop(QGraphicsRectItem):
    """Ngoài miền bản đồ cũng chưa được quan sát; không thêm vật cản."""

    def __init__(self, rect):
        super().__init__(rect)
        self.setZValue(-4)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def paint(self, painter, option, widget=None):
        painter.fillRect(self.rect(), metric_unknown_brush(painter))


class FsdMapObstacleLayer(MapObstacleLayer):
    """Đúng đa giác gốc: màu kín cho vật đo được, gạch chéo cho UNKNOWN."""
    def __init__(self, source):
        super().__init__([])
        self.paths=source.paths
        self._batches=source._batches
        self._rect=source.boundingRect()
        self.obstacle_count=source.obstacle_count
        self.setToolTip('Cam: vật cản C1 · Gạch chéo: chưa quan sát, vẫn chặn đường')
    def paint(self,painter,option,widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(metric_unknown_brush(painter))
        for path in self._batches['unknown']:painter.drawPath(path)
        painter.setBrush(QColor('#b1936f'))
        for path in self._batches['box']:painter.drawPath(path)
        painter.restore()


class FsdLiveScanView(ScanView):
    """Cảnh chờ bản đồ: xe đúng tỷ lệ, điểm và quạt đo trong hệ thân xe."""
    def __init__(self, *, body, wheelbase, mount_xy, mount_yaw, parent=None):
        super().__init__(parent,max_range=lo.MAX_RANGE_M,front_up=False)
        self.body,self.wheelbase=body,wheelbase
        self.mount_xy,self.mount_yaw=tuple(mount_xy),float(mount_yaw)
        self.evidence=None
        self._walls=None
        self._contours=()
        self._path_key=None
        self._path=QPainterPath()
    def set_geometry(self, cfg, mount_xy, mount_yaw):
        """Đồng bộ tỷ lệ/gá theo cấu hình phiên; không đổi dữ liệu cho planner."""
        body = EgoBox(-cfg.rear_overhang, cfg.wheelbase + cfg.front_overhang,
                      -cfg.width / 2, cfg.width / 2)
        geometry = (body, cfg.wheelbase, tuple(mount_xy), float(mount_yaw))
        if geometry == (self.body, self.wheelbase, self.mount_xy, self.mount_yaw):
            return
        self.body, self.wheelbase, self.mount_xy, self.mount_yaw = geometry
        self.set_scan(self.scan, stale=self.stale)

    def set_scan(self,scan,detections=None,stale=False):
        self.scan,self.stale=scan,stale
        self.detections=[]
        self.evidence=(lo.scan_evidence(scan,self.mount_xy,self.mount_yaw,body=self.body)
                       if scan is not None and scan.stamp.valid and not stale else None)
        # Chỉ dựng hình học khi dữ liệu đổi, không làm lại theo mỗi lần vẽ.
        self._contours = (lo.observation_contours(self.evidence.observed_triangles)
                          if self.evidence is not None else ())
        self._walls = (lo.obstacle_walls(self.evidence.points, self.mount_xy, body=self.body)
                       if self.evidence is not None else None)
        self._path_key=None
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),unknown_brush())
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        side=min(self.width(),self.height())
        scale=max(1.,(side/2-22)/self.max_range)
        centre=self._to_widget(0.,0.)
        # Cùng quy ước bản đồ: x phía trước sang phải, y bên trái hướng lên.
        def xy(x,y):
            return QPointF(centre.x()+x*scale,centre.y()-y*scale)
        key=(id(self.evidence),self.width(),self.height())
        if key!=self._path_key:
            self._path=QPainterPath();self._path.setFillRule(Qt.FillRule.WindingFill)
            for contour in self._contours:
                self._path.addPolygon(QPolygonF([xy(x,y) for x,y,_ in contour]))
                self._path.closeSubpath()
            self._path_key=key
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#243b49'));p.drawPath(self._path)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor('#304755'),1))
        for distance in (.5,1.,1.5,2.):
            p.drawEllipse(xy(*self.mount_xy),distance*scale,distance*scale)
        if self.evidence is not None:
            # Mép phản hồi có bề dày nét hiển thị, không suy bề dày vật lý.
            p.setPen(QPen(QColor('#b1936f'),4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            for a,b in self._walls.top_edges:p.drawLine(xy(a[0],a[1]),xy(b[0],b[1]))
            p.setPen(QPen(QColor('#f4d6a2'),2,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            if len(self.evidence.points):p.drawPoints(QPolygonF([xy(x,y) for x,y in self.evidence.points]))
        p.save()
        p.setWorldTransform(QTransform(scale,0,0,-scale,centre.x(),centre.y()),True)
        b=self.body
        paint_car(p,b.x_min,self.wheelbase,b.x_max,(b.y_max-b.y_min)/2,
                  QColor('#dce8f1'),QColor('#163044'),QColor('#edf6fc'))
        p.restore()
        if self.evidence is None:
            p.setPen(QColor('#a7becd'))
            p.drawText(self.rect().adjusted(16,32,-16,-16),Qt.AlignmentFlag.AlignTop|Qt.AlignmentFlag.AlignHCenter,
                       'Chờ dữ liệu C1 mới · môi trường chưa được quan sát')
        p.end()

