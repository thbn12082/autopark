"""Top-down vehicle artwork in the existing rear-axle metric frame."""
from __future__ import annotations
import math
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF


def _pen(color, width=1., dashed=False):
    p=QPen(QColor(color),width,Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine)
    p.setCosmetic(True); p.setJoinStyle(Qt.PenJoinStyle.RoundJoin);p.setCapStyle(Qt.PenCapStyle.RoundCap)
    return p


def _polygon(points):
    p=QPainterPath();p.addPolygon(QPolygonF([QPointF(x,y) for x,y in points]));p.closeSubpath()
    return p


def _shell():
    p=QPainterPath();p.moveTo(.055,-.80)
    p.cubicTo(.01,-.77,0,-.60,0,-.40);p.lineTo(0,.40)
    p.cubicTo(0,.60,.01,.77,.055,.80)
    p.cubicTo(.19,.91,.30,.92,.43,.89)
    p.cubicTo(.61,.87,.73,.89,.86,.83)
    p.cubicTo(.96,.80,1,.62,1,.38);p.lineTo(1,-.38)
    p.cubicTo(1,-.62,.96,-.80,.86,-.83)
    p.cubicTo(.73,-.89,.61,-.87,.43,-.89)
    p.cubicTo(.30,-.92,.19,-.91,.055,-.80);p.closeSubpath()
    return p


def paint_vehicle(painter, rear, wheelbase, front, half, body, glass, outline,
                  steer=0., dashed=False, lights=0, shadow=True):
    """All panels/tires/mirrors stay in the configured rectangle; shadow is decorative."""
    length=front-rear
    if length<=0 or half<=0:return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
    painter.translate(rear,0);painter.scale(length,half)
    shell=_shell()
    target=dashed or body.alpha()<120
    if shadow and not target:
        painter.setPen(Qt.PenStyle.NoPen)
        for offset,alpha in ((.035,16),(.020,28),(.009,42)):
            painter.save();painter.translate(.006,offset);painter.setBrush(QColor(0,0,0,alpha))
            painter.drawPath(shell);painter.restore()
    painter.setClipRect(QRectF(0,-1,1,2))
    if target:
        tint=QColor(outline);tint.setAlpha(18)
        painter.setPen(_pen(outline,1.4,True));painter.setBrush(tint);painter.drawPath(shell)
        painter.setPen(_pen(QColor(outline.red(),outline.green(),outline.blue(),90),.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(.25,-.62,.43,1.24),.08,.18)
        painter.setPen(_pen(outline,1.6))
        painter.drawLine(QPointF(.76,0),QPointF(.91,0))
        painter.drawLine(QPointF(.91,0),QPointF(.865,-.14))
        painter.drawLine(QPointF(.91,0),QPointF(.865,.14))
        painter.restore();return
    painter.restore()
    painter.save();painter.setClipRect(QRectF(rear,-half,length,half*2))
    # Tires use actual axle spacing and steer angle, rather than rotating in stretched artwork space.
    tire_l,tire_w=min(length*.18,half*.70),half*.18
    for axle,angle in ((0.,0.),(wheelbase,steer)):
        for side in (-1,1):
            painter.save();painter.translate(axle,side*(half-tire_w*.55));painter.rotate(math.degrees(angle))
            painter.setPen(_pen("#05090f",.7));painter.setBrush(QColor("#0c1118"))
            painter.drawRoundedRect(QRectF(-tire_l/2,-tire_w/2,tire_l,tire_w),tire_w*.22,tire_w*.22)
            painter.setPen(_pen("#5d6b77",.65));painter.drawLine(QPointF(-tire_l*.32,0),QPointF(tire_l*.32,0))
            painter.restore()
    painter.translate(rear,0);painter.scale(length,half)
    grad=QLinearGradient(0,-1,0,1)
    for at,col in ((0,body.darker(116)),(.17,body.lighter(109)),(.48,body),(.78,body.lighter(104)),(1,body.darker(122))):
        grad.setColorAt(at,col)
    painter.setBrush(grad);painter.setPen(_pen(outline,1.));painter.drawPath(shell)
    # Sculpted side shoulders and subtle door joints.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for side in (-1,1):
        line=QPainterPath();line.moveTo(.10,side*.72);line.cubicTo(.30,side*.82,.68,side*.80,.89,side*.67)
        painter.setPen(_pen(body.darker(150),.65));painter.drawPath(line)
        painter.setPen(_pen(body.lighter(135),.55));painter.drawLine(QPointF(.23,side*.80),QPointF(.69,side*.77))
        for x in (.34,.55):
            painter.setPen(_pen(body.darker(160),.7));painter.drawLine(QPointF(x,side*.80),QPointF(x+.045,side*.80))
        painter.setPen(_pen("#354453",.7));painter.setBrush(body.darker(108))
        painter.drawRoundedRect(QRectF(.585,.80 if side>0 else -.97,.062,.17),.025,.07)
    # Curved windows and a painted roof: no sharp polygon facets.
    cabin=QPainterPath();cabin.moveTo(.24,-.39)
    cabin.cubicTo(.24,-.59,.28,-.68,.37,-.68)
    cabin.lineTo(.57,-.66);cabin.cubicTo(.65,-.65,.735,-.48,.735,-.32)
    cabin.lineTo(.735,.32);cabin.cubicTo(.735,.48,.65,.65,.57,.66)
    cabin.lineTo(.37,.68);cabin.cubicTo(.28,.68,.24,.59,.24,.39);cabin.closeSubpath()
    glazing=QLinearGradient(.23,-.8,.74,.8)
    glazing.setColorAt(0,QColor("#405465"));glazing.setColorAt(.45,glass);glazing.setColorAt(1,QColor("#101c29"))
    painter.setPen(_pen("#60788c",.8));painter.setBrush(glazing);painter.drawPath(cabin)
    roof=QLinearGradient(.34,-.5,.60,.5);roof.setColorAt(0,body.lighter(111));roof.setColorAt(1,body.darker(103))
    painter.setBrush(roof);painter.setPen(_pen(body.darker(115),.65))
    painter.drawRoundedRect(QRectF(.345,-.51,.245,1.02),.055,.19)
    painter.setPen(_pen(QColor(174,204,223,70),.65))
    painter.drawLine(QPointF(.65,-.39),QPointF(.695,.24))
    painter.drawLine(QPointF(.27,-.29),QPointF(.30,.26))
    # Hood/trunk seams, bumpers and narrow LED lamps, all inside the footprint.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for side in (-1,1):
        painter.setPen(_pen(body.darker(150),.65))
        p=QPainterPath();p.moveTo(.76,side*.47);p.quadTo(.86,side*.52,.94,side*.35);painter.drawPath(p)
    painter.setBrush(QColor("#172532"));painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(.968,-.30,.012,.60),.006,.08)
    painter.drawRoundedRect(QRectF(.025,-.35,.014,.70),.006,.08)
    painter.setPen(_pen(body.darker(145),.65));painter.drawLine(QPointF(.125,-.58),QPointF(.125,.58))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for side in (-1,1):
        painter.setPen(_pen("#eff9ff" if lights>0 else "#b9d8e8",2.1 if lights>0 else 1.5))
        lamp=QPainterPath();lamp.moveTo(.943,side*.38);lamp.quadTo(.938,side*.66,.88,side*.72)
        painter.drawPath(lamp)
        painter.setPen(_pen("#b94a5d",1.9))
        lamp=QPainterPath();lamp.moveTo(.050,side*.33);lamp.quadTo(.045,side*.65,.105,side*.72)
        painter.drawPath(lamp)
        if lights<0:
            painter.setPen(_pen("#f4fbff",1.7))
            painter.drawLine(QPointF(.044,side*.22),QPointF(.044,side*.34))
    painter.setBrush(QColor("#92acbc"));painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(.862,0),.009,.025)
    painter.restore()
