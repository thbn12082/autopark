"""Real Qt event-loop checks for hidden views, freshness and nonblocking teardown."""
from __future__ import annotations
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import threading
import time
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import QObject, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from autopark.ui import remote_sensor_view as rv
from autopark.ui.car_connection import CarConnection, CarConnectionPage, Connector
from autopark.ui.sensor_monitor import SensorMonitorPage
from autopark.rig.remote_view_link import RemoteCameraSample
from autopark.domain.sensors import LidarScan, SourceStamp
from tests.test_remote_sensor_view import FakeLink
from tests.test_sensor_monitor_page_current import FakeMonitor, _snapshot

@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])

def spin(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()

def test_bgr_image_has_correct_colors_owned_memory_and_strided_fallback(app):
    frame = np.zeros((6,8,3), np.uint8)
    frame[:] = (17,83,201)
    for view in (frame, frame[:,::2]):
        image = rv.to_qimage(view)
        assert image.pixelColor(1,1).getRgb() == (201,83,17,255)
        assert image.width() == view.shape[1]
    owned = rv.to_qimage(frame)
    frame[:] = 0
    assert owned.pixelColor(1,1).getRgb() == (201,83,17,255)

def test_hidden_observer_skips_conversion_but_consumes_current_frames_on_show(app, monkeypatch):
    now = [100.]
    window = rv.RemoteSensorWindow('192.0.2.1',camera_count=4,link_factory=FakeLink,clock=lambda: now[0])
    window.timer.stop(); window.connect_link()
    calls = []
    convert = rv.to_qimage
    monkeypatch.setattr(rv,'to_qimage',lambda frame: (calls.append(True),convert(frame))[1])
    def feed(seq):
        window.link.state.status = 'live'
        window.link.state.cameras = tuple(RemoteCameraSample(np.full((12,16,3),n,np.uint8),seq,now[0]) for n in range(4))
    try:
        feed(1); window.show(); app.processEvents()
        assert len(calls)==4
        window.hide(); feed(2); window._tick()
        assert len(calls)==4 and not window.link.closed
        window.show(); app.processEvents()
        assert len(calls)==8 and window.shown_frames==[2]*4
        window.hide(); now[0]+=1.; window._tick(); window.show(); app.processEvents()
        assert all(tile.pixmap is None for tile in window.camera_tiles)
        assert all(label.text()=='Dữ liệu cũ' for label in window.camera_status)
    finally:
        window.close()

def test_hidden_bev_discards_pending_and_late_render_result(app):
    window = rv.RemoteSensorWindow('192.0.2.1',camera_count=4,link_factory=FakeLink)
    window.timer.stop(); window.connect_link()
    started, release = threading.Event(), threading.Event()
    renders=[]
    class Renderer:
        is_preview=True
        notice='synthetic test'
        def render(self,frames,**kwargs):
            started.set(); release.wait(2); renders.append(True)
            return np.zeros((20,20,3),np.uint8)
    window.bird_eye._renderer_factory=Renderer
    try:
        state=window.link.state; state.status='live'
        state.cameras=tuple(RemoteCameraSample(np.zeros((12,16,3),np.uint8),1,time.monotonic()) for _ in range(4))
        window.show(); window.tabs.setCurrentWidget(window.bird_eye)
        assert started.wait(1)
        window.bird_eye.submit({1:state.cameras[0].frame})
        assert window.bird_eye._pending is not None
        window.hide()
        assert window.bird_eye._pending is None
        window._tick(); release.set(); spin(100)
        assert renders==[True] and window.bird_eye.canvas._pixmap is None
    finally:
        release.set(); window.close()

def test_hidden_observer_finalizes_own_recording_when_stream_ends(app, tmp_path):
    class Recorder(FakeLink):
        recording=False
        stopped=0
        def start_lidar_recording(self,path):
            self.recording=True; return path
        def lidar_recording_count(self):
            return 3 if self.recording else None
        def stop_lidar_recording(self):
            self.recording=False; self.stopped+=1
            return tmp_path/'synthetic.npz',3
    window=rv.RemoteSensorWindow('192.0.2.1',link_factory=Recorder,lidar_dir=tmp_path)
    window.timer.stop(); window.connect_link()
    try:
        window.lidar_record_button.setChecked(True)
        assert window.link.recording
        window.link.state.status='error'; window._tick()
        assert window.link.stopped==1 and not window.link.recording
        assert not window.lidar_record_button.isChecked()
    finally:
        window.close()

def test_bev_new_or_expired_scan_updates_even_if_camera_sequences_unchanged(app):
    now=[100.]
    window=rv.RemoteSensorWindow('192.0.2.1',camera_count=4,link_factory=FakeLink,clock=lambda: now[0])
    window.timer.stop(); window.connect_link()
    submitted=[]; cleared=[]
    window.bird_eye.submit=lambda frames,lidar=None: submitted.append(lidar)
    window.bird_eye.clear=lambda: cleared.append(True)
    try:
        state=window.link.state; state.status='live'
        state.cameras=tuple(RemoteCameraSample(np.zeros((12,16,3),np.uint8),1,100.) for _ in range(4))
        state.scan=LidarScan(SourceStamp('pi_lidar',99.7),(0.,),(.5,))
        state.scan_seq=1; state.scan_at=99.7
        window.tabs.setCurrentWidget(window.bird_eye)
        assert len(submitted)==1 and submitted[-1] is not None
        state.scan=LidarScan(SourceStamp('pi_lidar',99.8),(0.,),(.8,))
        state.scan_seq=2; state.scan_at=99.8
        window.refresh()
        assert len(submitted)==2
        now[0]=100.6; window.refresh()
        assert len(submitted)==3 and submitted[-1] is None and cleared
    finally:
        window.close()

def test_sensor_unchanged_style_and_hidden_reader_handoff(app):
    connection=CarConnection(auto_tick=False)
    monitor=FakeMonitor('192.0.2.1','main',_snapshot()).start()
    page=SensorMonitorPage(connection); page.timer.stop(); page.monitor=monitor; page.refresh()
    class StyleEvents(QObject):
        count=0
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Type.StyleChange: self.count+=1
            return False
    events=StyleEvents(); app.installEventFilter(events)
    try:
        page.show(); app.processEvents(); events.count=0
        for _ in range(10): page.refresh()
        assert events.count==0
        page.hide()
        calls=[]
        original=monitor.snapshot
        monitor.snapshot=lambda: (calls.append(True),original())[1]
        page._tick()
        assert not calls and connection.sensor_monitor_reader is monitor
        monitor.current=replace(monitor.current,age=.8)
        page.show(); app.processEvents()
        assert page.rows['tof_front'][0].text()=='—'
        page.hide(); connection.requested=True
        page._tick()
        assert monitor.stop_calls==1 and not connection.sensor_monitor_active
    finally:
        app.removeEventFilter(events); page.close(); connection.shutdown()

def test_hidden_sensor_pending_handoff_still_starts_after_overlay_release(app):
    connection=CarConnection(auto_tick=False); created=[]
    def factory(host,mode):
        monitor=FakeMonitor(host,mode,_snapshot()); created.append(monitor); return monitor
    page=SensorMonitorPage(connection,host='192.0.2.1',monitor_factory=factory); page.timer.stop()
    owner=object()
    try:
        connection.reserve_tof_overlay(owner,lambda: None)
        page.toggle(); assert connection.sensor_monitor_pending and not created
        connection.release_tof_overlay(owner); page._tick()
        assert len(created)==1 and connection.sensor_monitor_active and not connection.sensor_monitor_pending
    finally:
        page.close(); connection.shutdown()

def test_hidden_connection_page_keeps_telemetry_loop_running_without_drive_commands(app):
    class SyncConnector(Connector):
        def start(self):
            self.run_now(); return self
    connection=CarConnection(connector_factory=SyncConnector)
    page=CarConnectionPage(connection)
    try:
        assert connection.connect_to('sim','sim')
        spin(350)
        assert connection.connected
        first=connection.shared_sensor_monitor.snapshot().total
        assert first>0 and not page.isVisible()
        spin(180)
        assert connection.shared_sensor_monitor.snapshot().total>first
        assert connection.io.stats.commands_sent==0
        page.show(); app.processEvents()
        assert page.board['state'].text()!='—' and page.stop_button.isEnabled()
        connection.disconnect(); page.hide(); page.show(); app.processEvents()
        assert page.board['state'].text()=='—'
    finally:
        page.close(); connection.shutdown()

def test_sensor_close_does_not_wait_for_slow_reader_or_release_ownership_early(app):
    release=threading.Event()
    class SlowMonitor(FakeMonitor):
        def stop(self):
            self.stopping=True
            def finish():
                release.wait(2); self.running=False
            self.thread=threading.Thread(target=finish,daemon=True); self.thread.start()
        def join(self,timeout):
            self.thread.join(timeout)
    c=CarConnection(auto_tick=False); p=SensorMonitorPage(c); p.timer.stop()
    m=p.monitor=SlowMonitor('192.0.2.1','main',_snapshot()).start(); p.refresh()
    try:
        start=time.perf_counter(); p.close()
        assert time.perf_counter()-start<.2
        assert c.sensor_monitor_active and c.sensor_monitor_reader is m
        release.set(); m.thread.join(1); spin(100)
        assert not c.sensor_monitor_active and c.sensor_monitor_reader is None
    finally:
        release.set(); c.shutdown()
