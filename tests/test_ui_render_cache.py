"""Rendering cache must retain steering, lights, geometry and edit feedback."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor,QImage,QPainter
from PySide6.QtWidgets import QApplication,QGraphicsItem,QGraphicsScene
from autopark.domain.types import Pose,Obstacle
from autopark.ui.items import CarItem,ObstacleItem


@pytest.fixture
def drawing():
    app=QApplication.instance() or QApplication([])
    scene=QGraphicsScene();scene.setSceneRect(-.6,-.4,1.2,.8)
    image=QImage(900,600,QImage.Format_ARGB32_Premultiplied)
    def render():
        image.fill(QColor('#0b151e'))
        painter=QPainter(image);painter.setRenderHint(QPainter.Antialiasing)
        scene.render(painter,QRectF(0,0,900,600),scene.sceneRect());painter.end()
        return np.frombuffer(image.bits(),dtype=np.uint8).copy().reshape(-1,4)
    yield scene,render
    scene.clear();app.processEvents()


def test_unchanged_vehicle_reuses_artwork_but_steering_lights_and_rotation_invalidate(cfg,drawing):
    scene,render=drawing
    class CountedCar(CarItem):
        paints=0
        def paint(self,*args):
            self.paints+=1
            super().paint(*args)
    car=CountedCar(cfg,QColor('#d8e4ed'),QColor('#172c3d'),QColor('#edf8ff'))
    scene.addItem(car);render();initial=car.paints
    for _ in range(7):
        render()
    assert car.paints==initial
    for pose,steer,lights in [(Pose(.07,0,0),.2,0),(Pose(.07,0,0),.2,1),(Pose(.07,0,.3),.2,-1)]:
        before=car.paints;car.set_pose(pose,steer,lights);render()
        assert car.paints>before
        assert car.pose().x==pytest.approx(pose.x) and car.pose().yaw==pytest.approx(pose.yaw)


@pytest.mark.parametrize('yaw,steer,lights,selected',[(0,0,0,False),(.3,.2,1,True),(-.5,-.3,-1,False)])
def test_cache_matches_direct_render_after_editing_and_vehicle_state_change(cfg,drawing,yaw,steer,lights,selected):
    scene,render=drawing
    car=CarItem(cfg,QColor('#d8e4ed'),QColor('#172c3d'),QColor('#edf8ff'))
    parked=ObstacleItem(Obstacle('parked',-.3,-.22,.29,.16,0,'car'))
    scene.addItem(car);scene.addItem(parked);render()
    car.set_pose(Pose(.013,0,yaw),steer,lights)
    parked.setSelected(selected)
    parked.set_obstacle(Obstacle('parked',-.3,-.22,.33,.18,.1,'car'))
    cached=render();bounds=car.shape().boundingRect()
    for item in (car,parked):item.setCacheMode(QGraphicsItem.NoCache)
    direct=render();difference=np.abs(cached.astype(int)-direct.astype(int))
    # Only tiny antialiasing differences at cache boundaries are tolerated.
    assert difference.mean()<.1
    assert np.any(difference>12,axis=1).mean()<.001
    assert car.shape().boundingRect()==bounds
    assert parked.to_obstacle().width==pytest.approx(.33)


def test_repeated_pose_does_not_emit_transform_changes_and_still_recovers_after_drag(cfg,drawing):
    scene,render=drawing
    class ChangedCar(CarItem):
        transform_changes=0
        def itemChange(self,change,value):
            if change in (QGraphicsItem.ItemPositionChange,QGraphicsItem.ItemRotationChange):
                self.transform_changes+=1
            return super().itemChange(change,value)
    car=ChangedCar(cfg,QColor('#d8e4ed'),QColor('#172c3d'),QColor('#edf8ff'),editable=True)
    scene.addItem(car);pose=Pose(.1,.1,.2);car.set_pose(pose);count=car.transform_changes
    for _ in range(10):car.set_pose(pose)
    assert car.transform_changes==count
    car.setPos(.2,.2);car.setRotation(30);car.set_pose(pose)
    assert car.pose().x==pytest.approx(.1) and car.pose().yaw==pytest.approx(.2)
