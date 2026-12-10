"""A cleared BEV cannot resurrect old frames; cleanup never blocks Qt."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import threading,time
import numpy as np
import pytest
from PySide6.QtCore import QEventLoop,QSettings,QTimer
from PySide6.QtWidgets import QApplication
from autopark.ui.surround_view_panel import SurroundViewPanel


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def spin_until(qapp, predicate, timeout=2):
    end=time.monotonic()+timeout
    while not predicate() and time.monotonic()<end:
        qapp.processEvents();time.sleep(.003)
    assert predicate()


class Renderer:
    is_preview=True
    notice='Synthetic fixture'
    def __init__(self):self.calls=[];self.closed=0
    def render(self,frames,**extra):
        self.calls.append(extra)
        return next(iter(frames.values())).copy()
    def close(self):self.closed+=1


def test_clear_forgets_inputs_and_style_toggle_cannot_restore_old_camera(qapp,tmp_path):
    renderer=Renderer()
    panel=SurroundViewPanel(renderer_factory=lambda:renderer,settings=QSettings(str(tmp_path/'prefs.ini'),QSettings.IniFormat))
    try:
        panel.submit({1:np.full((20,20,3),127,np.uint8)})
        spin_until(qapp,lambda:panel.canvas._pixmap is not None)
        before=len(renderer.calls);panel.clear();panel._set_mark_ai(not panel._mark_ai)
        qapp.processEvents()
        assert panel.canvas._pixmap is None and panel._pending is None and panel._last_frames is None
        assert len(renderer.calls)==before
    finally:
        panel.shutdown();panel._cleanup_future.result(timeout=2);panel.close()
    assert renderer.closed==1


def test_style_toggle_keeps_lidar_pose_and_epoch(qapp,tmp_path):
    renderer=Renderer()
    panel=SurroundViewPanel(renderer_factory=lambda:renderer,settings=QSettings(str(tmp_path/'prefs.ini'),QSettings.IniFormat))
    points=np.array([[.3,.4]])
    try:
        panel.submit({1:np.zeros((20,20,3),np.uint8)},points,lidar_pose=(.1,.2,.3),pose_epoch=8)
        spin_until(qapp,lambda:panel.canvas._pixmap is not None)
        panel._set_mark_ai(not panel._mark_ai)
        spin_until(qapp,lambda:len(renderer.calls)==2)
        assert renderer.calls[-1]['lidar_pose']==(.1,.2,.3)
        assert renderer.calls[-1]['pose_epoch']==renderer.calls[0]['pose_epoch']==(panel._generation,8)
        assert renderer.calls[-1]['lidar_xy'] is points
    finally:
        panel.shutdown();panel._cleanup_future.result(timeout=2);panel.close()


def test_shutdown_queues_cleanup_after_inflight_render_without_waiting(qapp,tmp_path):
    entered=threading.Event();release=threading.Event()
    class Slow(Renderer):
        def render(self,frames,**extra):
            entered.set();assert release.wait(3)
            assert self.closed==0
            return super().render(frames,**extra)
    renderer=Slow()
    panel=SurroundViewPanel(renderer_factory=lambda:renderer,settings=QSettings(str(tmp_path/'prefs.ini'),QSettings.IniFormat))
    try:
        panel.submit({1:np.zeros((20,20,3),np.uint8)})
        assert entered.wait(1)
        panel.shutdown()
        assert not panel._cleanup_future.done() and renderer.closed==0
        # The GUI still services its event queue while the renderer is blocked.
        beat=[];QTimer.singleShot(0,lambda:beat.append(True));qapp.processEvents()
        assert beat and panel.canvas._pixmap is None
        release.set();panel._cleanup_future.result(timeout=2);qapp.processEvents()
        assert renderer.closed==1 and panel.canvas._pixmap is None
        panel.shutdown();assert renderer.closed==1
    finally:
        release.set();panel.shutdown();panel.close()
