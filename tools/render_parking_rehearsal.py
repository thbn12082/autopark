"""Vẽ quỹ đạo từ vệt trạng thái được lưu trong báo cáo kiểm thử C1."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autopark.application.lidar_real_parking import build_real_map
from autopark.domain.types import Obstacle, ParkingSlot
from autopark.evaluation.parking_rehearsal import DATA
from autopark.perception.costmap import FREE, OCCUPIED


def render(out):
    cases = json.loads((out/"results.json").read_text(encoding="utf-8"))["cases"]
    names = {"song_song":"Song song", "vuong_goc":"Vuông góc", "cheo":"Chéo 45°",
             "hep":"Ô hẹp 21 cm", "lui_vao_o":"Lùi thẳng vào ô", "qua_hep":"Ô quá hẹp 14 cm"}
    room = build_real_map([DATA/"room.npz"])
    app = QApplication.instance() or QApplication([])
    font_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    QFontDatabase.addApplicationFont(str(font_dir/"segoeui.ttf"))
    canvas = QImage(1020, 686, QImage.Format.Format_RGB32)
    canvas.fill(QColor("#f9fafb"))
    draw = QPainter(canvas)
    def label_at(x,y,size,text):
        font = QFont("Segoe UI")
        font.setPixelSize(size)
        draw.setFont(font)
        draw.setPen(QColor("#14364a"))
        draw.drawText(x,y+size,text)
    label_at(22,11,27,"Các đường đỗ trên bản ghi C1")
    label_at(24,52,17,"Xanh: tiến     Cam: lùi     Tím: biên ô thêm vào     Xám đậm: chưa quét     • Điểm đầu ở tâm trục sau")
    for i,r in enumerate(c for c in cases if c["map"] == "room.npz"):
        xoff = 17 + i%3*333
        yoff = 91 + i//3*294
        label_at(xoff,yoff,20,names[r["case"]])
        left,bottom,scale=-.98,-.43,174
        w,h=318,225
        xs=left+np.arange(w)/scale
        ys=bottom+(h-1-np.arange(h))/scale
        g=room.grid
        rows=np.floor((ys-g.y_min)/g.resolution).astype(int)
        cols=np.floor((xs-g.x_min)/g.resolution).astype(int)
        sub=room.states[np.ix_(rows,cols)]
        rgb=np.empty((h,w,3),dtype=np.uint8)
        rgb[:]=(80,94,106)
        rgb[sub==FREE]=(222,232,234)
        rgb[sub==OCCUPIED]=(120,74,44)
        board = QImage(rgb.data,w,h,rgb.strides[0],QImage.Format.Format_RGB888).copy()
        pen = QPainter(board)
        pen.setRenderHint(QPainter.RenderHint.Antialiasing)
        def point(x,y):
            return QPointF((x-left)*scale,h-1-(y-bottom)*scale)
        slot=ParkingSlot.from_dict(r["slot"])
        pen.setPen(QColor("#346d86"))
        pen.drawPolygon(QPolygonF([point(*p) for p in slot.corners()]))
        for ob in r["overlay"]:
            pen.setBrush(QColor("#735194"))
            pen.drawPolygon(QPolygonF([point(*p) for p in Obstacle.from_dict(ob).corners()]))
        trace=json.loads((out/r["trace_t_x_y_yaw_speed"]).read_text())
        for a,b in zip(trace,trace[1:]):
            pen.setPen(QPen(QColor("#00766f" if a[4]+b[4]>=0 else "#c24f09"),4))
            pen.drawLine(point(a[1],a[2]),point(b[1],b[2]))
        start=point(r["start"]["x"],r["start"]["y"])
        pen.setPen(QColor("#111b2b"))
        pen.setBrush(QColor("#111b2b"))
        pen.drawEllipse(start,3,3)
        goal=point(r["goal"]["x"],r["goal"]["y"])
        pen.setBrush(QColor("#e5faf6"))
        pen.drawEllipse(goal,4,4)
        pen.end()
        draw.drawImage(xoff,yoff+33,board)
        m=r["metrics"]
        label=(f'{m["seconds"]:.2f} s   ·   lùi {m["reverse_m"]*100:.1f} cm   ·   {m["changes"]} lần đổi chiều'
               if r["parked"] else 'Từ chối đích · xe rộng 16 cm')
        label_at(xoff,yoff+262,15,label.replace('.',','))
    draw.end()
    if not canvas.save(str(out/"parking.png")):
        raise OSError("Ghi ảnh quỹ đạo thất bại")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    render(parser.parse_args().out)
