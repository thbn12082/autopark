"""Vẽ vùng thay đổi phải khớp vẽ toàn khung, kể cả bóng, nhãn, tường và DPI phân số."""
import os
from dataclasses import replace
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
import pytest
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication
from autopark.perception.live_obstacles import ScanEvidence
from autopark.perception.surround_3d import View
from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay
from tests.test_fsd_motion_performance import pixels


@pytest.mark.parametrize('preset', ['bam_sau','bam_cao','nhin_lui','tren'])
@pytest.mark.parametrize('dpr', [1.,1.25,2.])
def test_damage_render_matches_independent_full_frames(preset,dpr,monkeypatch):
    app=QApplication.instance() or QApplication([])
    fast,reference=LidarSchematicCanvas(),LidarSchematicCanvas()
    points=np.column_stack((np.linspace(-.7,.8,95),np.full(95,.11)))
    evidence=ScanEvidence(points,np.ones(72,bool),'offline',95,95)
    path=((tuple((x,.1) for x in np.linspace(-1,1,40)),1),)
    clips=[]
    draw=fast._paint_sorted_faces
    def observe(*args,**kwargs):
        clips.append(fast._motion_clip)
        return draw(*args,**kwargs)
    monkeypatch.setattr(fast,'_paint_sorted_faces',observe)
    for c in (fast,reference):
        c.resize(760,480);c.use_preset(preset);c.set_evidence(evidence)
        monkeypatch.setattr(c,'devicePixelRatioF',lambda:dpr)
    try:
        for pose in ((-.6,-.2,-1.1),(.2,.1,.4),(.8,.1,1.2),(-1.,.6,2.2),(.15,.0,-.6)):
            overlay=PlanOverlay(goal=(.35,.15,.4),simulated_vehicle=pose,path=path)
            fast.set_plan_overlay(overlay);reference.set_plan_overlay(overlay)
            reference._motion_static_key=None
            actual,expected=pixels(fast.grab()),pixels(reference.grab())
            delta=np.abs(actual.astype(int)-expected.astype(int))
            assert delta.max()<=8
            assert delta.mean()<.03
        if preset!='tren':assert any(clip is not None for clip in clips)
        # Đổi font và nguồn phải dựng lại cả ảnh; không để nhãn hoặc điểm cũ ngoài vùng xe.
        for c in (fast,reference):
            font=QFont(c.font());font.setPointSize(17);c.setFont(font);c.set_evidence(None)
            c.set_plan_overlay(PlanOverlay(goal=(-.3,-.2,1.),simulated_vehicle=(.7,-.3,.2)))
        reference._motion_static_key=None
        delta=np.abs(pixels(fast.grab()).astype(int)-pixels(reference.grab()).astype(int))
        assert clips[-1] is None
        assert delta.max()<=8 and delta.mean()<.03
    finally:
        fast.close();reference.close();app.processEvents()


def test_view_basis_cache_does_not_share_mutable_arrays_with_callers():
    view=View()
    points=np.array([[.1,.1,0.],[.2,.0,.1]])
    expected=view.project(points)
    vectors=view.basis()
    for v in vectors:v[:]=99
    actual=view.project(points)
    for a,b in zip(actual,expected):np.testing.assert_array_equal(a,b)
    changed=replace(view,azimuth_deg=view.azimuth_deg+30)
    assert not np.array_equal(changed.project(points)[0],expected[0])
