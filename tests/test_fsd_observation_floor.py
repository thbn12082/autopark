"""Kiểm vùng chưa biết và hai hành động FSD 3D; dữ liệu tổng hợp, không IO."""
import math
import numpy as np
import pytest
from autopark.perception.live_obstacles import observation_fan, scan_evidence
from autopark.domain.sensors import LidarScan, SourceStamp

def test_no_floor_behind_nearest_return():
    tri=observation_fan(np.radians([0.,1.]),[.7,1.8],[True,True],[.18,.03])
    assert len(tri)==1
    assert np.max(np.linalg.norm(tri[:,1:,:2]-[.18,.03],axis=2))<.7

@pytest.mark.parametrize('angles,ranges,valid',[
    ([0.,.1],[1.,1.],[True,True]),
    ([0.,.01,.02],[1.,1.,1.],[True,False,True]),
    ([0.],[1.],[True]),
    ([0.,float('nan')],[1.,1.],[True,True]),
    ([0.,.01],[1.,1.],[False,False]),
])
def test_missing_or_invalid_beams_never_create_observed_area(angles,ranges,valid):
    assert not len(observation_fan(angles,ranges,valid,[0.,0.]))

def test_full_scan_keeps_gap_and_is_bounded():
    angles=np.linspace(0,2*math.pi,4000,endpoint=False)
    tri=observation_fan(angles,np.ones(len(angles)),np.ones(len(angles),bool),[0,0])
    assert 0<len(tri)<=720 and not tri.flags.writeable
    scan=LidarScan(SourceStamp('test',0.),(0.,.01,.02),(1.,float('nan'),1.))
    evidence=scan_evidence(scan,(0.,0.))
    assert evidence.usable_beams==2 and not len(evidence.observed_triangles)

def test_wrap_uses_short_arc_only():
    tri=observation_fan(np.radians([359.5,.5]),[1.,1.],[True,True],[0,0])
    assert len(tri)==1
    assert np.all(tri[:,1:,0]>.98)

def test_duplicate_returns_do_not_show_behind_near_hit():
    tri=observation_fan(np.radians([0.,0.,1.]),[.4,2.,2.],[True]*3,[0,0])
    assert len(tri)==1
    assert np.max(np.linalg.norm(tri[:,1:,:2],axis=2))<.4

def test_merged_contours_keep_area_and_unknown_gap():
    from autopark.perception.live_obstacles import observation_contours
    tri=observation_fan(np.radians([0.,1.,2.,3.,4.,5.]),[.4,.6,1.,1.,.5,.8],
                        [True,True,True,False,True,True],[.18,.03])
    contours=observation_contours(tri)
    assert len(contours)==2
    def area(points):
        x,y=points[:,0],points[:,1]
        return abs(float(np.dot(x,np.roll(y,-1))-np.dot(y,np.roll(x,-1))))/2
    assert sum(area(c) for c in contours)==pytest.approx(sum(area(t) for t in tri),abs=1e-10)

def test_expired_canvas_clears_observed_floor():
    import os
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtWidgets import QApplication
    from autopark.ui.lidar_schematic import LidarSchematicCanvas
    app=QApplication.instance() or QApplication([])
    canvas=LidarSchematicCanvas();canvas.resize(800,600)
    scan=LidarScan(SourceStamp('test',0.),(0.,.01,.02),(1.,1.,1.))
    canvas.set_evidence(scan_evidence(scan,canvas.lidar_xy))
    with_scan = canvas.grab().toImage()
    assert canvas.evidence is not None
    canvas.set_evidence(None)
    assert canvas.evidence is None and canvas.walls is None
    assert canvas.grab().toImage() != with_scan
    canvas.close();app.processEvents()

