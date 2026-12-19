"""Lớp vẽ riêng cho FSD 2D; không sửa bản đồ, định vị hoặc quyền điều khiển."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsRectItem
from autopark.perception.bev import EgoBox
from autopark.perception import live_obstacles as lo
from autopark.ui.items import COLOR_EGO_BODY, COLOR_EGO_WINDOW, COLOR_EGO_OUTLINE, MapObstacleLayer, paint_car
from autopark.ui.scan_view import ScanView


FLOOR = "#111d29"


class FsdMapObstacleLayer(MapObstacleLayer):
    """Chỉ vẽ mặt vật đo được. Vùng chưa biết vẫn bị chặn trong lưới lập đường."""
    def __init__(self, source):
        super().__init__([])
        self.paths=source.paths
        self._batches=source._batches
        self._rect=source.boundingRect()
        self.obstacle_count=source.obstacle_count
        self.setToolTip('Cam là vật C1 đã thấy. Nền tối có thể chưa được quét.')
    def paint(self,painter,option,widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,False)
        pen = QPen(QColor('#f2b579'), 1.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QColor('#e2a669'))
        for path in self._batches['box']:painter.drawPath(path)
        painter.restore()


class FsdLiveScanView(ScanView):
    """Cảnh chờ bản đồ chỉ vẽ xe và phản hồi trực tiếp từ C1."""
    def __init__(self, *, body, wheelbase, mount_xy, mount_yaw, parent=None):
        super().__init__(parent,max_range=lo.MAX_RANGE_M,front_up=False)
        self.body,self.wheelbase=body,wheelbase
        self.mount_xy,self.mount_yaw=tuple(mount_xy),float(mount_yaw)
        self.evidence=None
        self._walls=None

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
        self.evidence=(lo.scan_evidence(scan,self.mount_xy,self.mount_yaw,body=self.body,include_floor=False)
                       if scan is not None and scan.stamp.valid and not stale else None)
        # Chỉ dựng hình học khi dữ liệu đổi, không làm lại theo mỗi lần vẽ.
        self._walls = (lo.obstacle_walls(self.evidence.points, self.mount_xy, body=self.body)
                       if self.evidence is not None else None)
        self.update()
    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(), QColor(FLOOR))
        p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        side=min(self.width(),self.height())
        scale=max(1.,(side/2-22)/self.max_range)
        centre=self._to_widget(0.,0.)
        # Cùng quy ước bản đồ: x phía trước sang phải, y bên trái hướng lên.
        def xy(x,y):
            return QPointF(centre.x()+x*scale,centre.y()-y*scale)
        p.setPen(QPen(QColor(100, 143, 172, 32), 1))
        pitch = .5 * scale
        for i in range(-int(self.width()/pitch), int(self.width()/pitch)+1):
            x = centre.x() + i*pitch
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        for i in range(-int(self.height()/pitch), int(self.height()/pitch)+1):
            y = centre.y() + i*pitch
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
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
                  COLOR_EGO_BODY, COLOR_EGO_WINDOW, COLOR_EGO_OUTLINE)
        p.restore()
        # Trạng thái chờ C1 đã có ở thanh điều khiển.
        p.end()

