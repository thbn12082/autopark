"""Live map admission must match the recorder/builder's warmup split."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from dataclasses import replace
from unittest.mock import Mock
import pytest
from PySide6.QtWidgets import QApplication
from autopark.application.lidar_mapping import PREVIEW_CONFIG,split_placement
from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.fsd_2d_panel import Fsd2DPanel
from autopark.ui.fsd_drive import save_live_recording
from tests.test_fsd_drive import live_scans


@pytest.mark.parametrize('period,expected_at30',[(.1,True),(.099,False)])
def test_live_gate_and_file_split_agree_near_thirty_scan_boundary(tmp_path,period,expected_at30):
    app=QApplication.instance() or QApplication([])
    now=[100.]
    panel=Fsd3DPanel(library=([],[]),use_gl=False,clock=lambda:now[0])
    try:
        scans=[replace(s,stamp=replace(s.stamp,t=10+i*period)) for i,s in enumerate(live_scans(35))]
        for index,scan in enumerate(scans[:30]):
            now[0]=100+index*period
            panel.submit(scan,(0,0,0),1,received_at=now[0])
        selected,reason=panel.live_scans()
        assert (reason is None)==expected_at30
        if not expected_at30:
            assert '19/20' in reason and selected==[]
            with pytest.raises(ValueError,match='19 vòng'):
                split_placement(save_live_recording(scans[:30],tmp_path),PREVIEW_CONFIG)
            now[0]+=period;panel.submit(scans[30],(0,0,0),1,received_at=now[0])
        selected,reason=panel.live_scans()
        assert reason is None
        placement=split_placement(save_live_recording(selected,tmp_path),PREVIEW_CONFIG)
        assert len(placement.train)+len(placement.holdout)>=20
    finally:
        panel.shutdown();panel.close();app.processEvents()


def test_rejected_auto_map_request_retries_later_and_only_marks_accepted_request(monkeypatch):
    app=QApplication.instance() or QApplication([]);now=[100.]
    panel=Fsd3DPanel(library=([],[]),use_gl=False,clock=lambda:now[0]);window=Fsd2DPanel(panel)
    monkeypatch.setattr(panel,'live_scans',lambda:([],None))
    request=Mock(side_effect=[False,True]);monkeypatch.setattr(panel.drive_bar,'find_live',request)
    scan=live_scans(1)[0]
    try:
        window.receive_scan(scan,fresh=True,allow_auto_map=True)
        assert not window._auto_map_attempted
        window.receive_scan(scan,fresh=True,allow_auto_map=True)
        assert request.call_count==1
        now[0]+=1.1;window.receive_scan(scan,fresh=True,allow_auto_map=True)
        assert request.call_count==2 and window._auto_map_attempted
        now[0]+=2;window.receive_scan(scan,fresh=True,allow_auto_map=True)
        assert request.call_count==2
    finally:
        window.close();panel.shutdown();panel.close();app.processEvents()


def test_failed_map_with_same_pi_uses_a_fresh_capture_then_allows_planning(tmp_path):
    from PySide6.QtCore import QTimer
    from tests.test_review_slot_lifecycle import DeferredExecutor
    app = QApplication.instance() or QApplication([])
    now = [100.]
    fsd = Fsd3DPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    window = Fsd2DPanel(fsd)
    for widget in (fsd, window):
        for timer in widget.findChildren(QTimer):
            timer.stop()
    fsd.drive_bar.record_root = tmp_path
    picker = window.slot_picker
    picker._executor = DeferredExecutor()
    scans = live_scans(128)
    def feed(index, moving=False):
        now[0] = 100. + index * .1
        fsd.submit(scans[index], (.2 if moving else 0., 0., 0.), 1, received_at=now[0])
        window.receive_scan(scans[index], fresh=True, allow_auto_map=True)
    try:
        for i in range(31):
            feed(i)
        failed = picker._map_future
        assert failed is not None
        failed.set_exception(ValueError("Lô quét thiếu dữ liệu"))
        assert picker.poll()
        for i in range(31, 61):
            feed(i)
        assert picker._map_future is None
        for i in range(61, 65):
            feed(i, moving=True)
        for i in range(65, 124):
            feed(i)
        assert picker._map_future is None
        for i in range(124, 127):
            feed(i)
        retry = picker._map_future
        assert retry is not None and retry is not failed
        from autopark.application.slot_search import build_real, search
        retry.set_result(build_real(*picker._executor.args))
        assert picker.poll() and picker.active_real_map() is not None
        picker._future.set_result(search(*picker._executor.args))
        assert picker.poll() and not picker.busy
        feed(127)
        assert picker._map_future is None and not window.fsd.drive_bar.bridge.snapshot().can_run
        assert window.session.run_link is None
        assert window.fsd.drive_bar.bridge.set_goal(.1, 0., 0.)
        assert window.fsd.drive_bar.bridge.snapshot().can_plan
    finally:
        window.close()
        fsd.shutdown()
        fsd.close()
        app.processEvents()
