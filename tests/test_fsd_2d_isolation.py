"""Observation C1 session is shared by 2D/3D and isolated from simulation."""
import os
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from autopark.application.vehicle_link import DriveMode
from autopark.domain.sensors import LidarScan,SourceStamp
from autopark.domain.types import Bounds,ParkingGoal,Pose,Scenario
from autopark.ui.app import DEFAULT_SCENARIO
from autopark.ui.remote_sensor_view import RemoteSensorWindow
from autopark.ui.simulation_parking import build_window


@pytest.fixture
def pages():
    app=QApplication.instance() or QApplication([])
    simulation=build_window(DEFAULT_SCENARIO)
    observer=RemoteSensorWindow("",camera_count=4,auto_connect=False)
    simulation._timer.stop();observer.timer.stop();observer.fsd_2d._timer.stop()
    observer.fsd_beta._timer.stop();observer.fsd_beta.drive_bar.timer.stop()
    yield app,simulation,observer
    observer.close();simulation.close()


def test_real_map_and_goals_never_replace_simulation(pages):
    app,simulation,observer=pages
    w=observer.fsd_2d;bar=observer.fsd_beta.drive_bar
    original=simulation.session.scenario.to_dict()
    assert not hasattr(simulation,"workspace")  # Layout redesign was explicitly rejected.
    assert w.session is not simulation.session and bar.bridge.window is w
    sc=Scenario("Test C1",Bounds(-2,-2,2,2),Pose(0,0,0),ParkingGoal(Pose(.3,0,0)))
    real=SimpleNamespace(warnings=(),bounds=sc.bounds,sources=("test",))
    assert w.use_real_lidar_map(real,sc)
    w.slot_picker.real_map=(real,w.session.scenario)
    assert bar.bridge.set_goal(.4,.2,.1)
    pose=w.session.scenario.goal.pose
    assert (pose.x,pose.y,pose.yaw)==pytest.approx((.4,.2,.1))
    for panel in (w,observer.fsd_beta,w):
        observer.tabs.setCurrentWidget(panel);app.processEvents()
        assert bar.bridge.window.session is w.session
    assert simulation.session.scenario.to_dict()==original
    assert not simulation.use_real_lidar_map(real,sc)
    assert not simulation.load_lidar_recordings(["should-not-be-opened.npz"])
    assert simulation.session.scenario.to_dict()==original


def test_simulation_cannot_borrow_or_start_hardware(pages,monkeypatch):
    _,simulation,_=pages
    conn=Mock()
    simulation.set_shared_car_connection(conn)
    assert simulation._shared_car_connection is None and not conn.mock_calls
    assert not simulation.combo_drive.isEnabled() and simulation.combo_drive.count()==1
    monkeypatch.setattr(type(simulation.session),"drive_mode",property(lambda self:DriveMode.VEHICLE_IO))
    start=Mock();monkeypatch.setattr(simulation.session,"start_run",start)
    simulation.run()
    start.assert_not_called()


def test_missing_invalid_and_expired_c1_do_not_show_fake_map(pages):
    _,_,observer=pages;w=observer.fsd_2d
    assert w.slot_picker.active_real_map() is None and not w.primary_action.isEnabled()
    scan=LidarScan(SourceStamp("pi_lidar",1.),(0.,),(.8,))
    w.receive_scan(scan,fresh=True)
    assert w.live_scan.scan is scan and "trực tiếp" in w.c1_status.text()
    w.receive_scan(scan,fresh=False)
    assert w.live_scan.scan is None and "chưa có" in w.c1_status.text()
    bad=LidarScan(SourceStamp("pi_lidar",1.,valid=False),(0.,),(.8,))
    w.receive_scan(bad,fresh=True)
    assert w.live_scan.scan is None
    assert w.plan(sync=True) is None and w.session.trajectory is None


def test_auto_map_only_once_for_live_c1_and_never_on_tab_switch(pages,monkeypatch):
    app,_,observer=pages;w=observer.fsd_2d
    monkeypatch.setattr(observer.fsd_beta,"live_scans",lambda:([],None))
    find=Mock(return_value=True);monkeypatch.setattr(observer.fsd_beta.drive_bar,"find_live",find)
    replay=LidarScan(SourceStamp("replay",1.),(0.,),(.8,))
    w.receive_scan(replay,fresh=True,allow_auto_map=True)
    find.assert_not_called()
    assert w.live_scan.scan is None
    scan=LidarScan(SourceStamp("pi_lidar",1.),(0.,),(.8,))
    w.receive_scan(scan,fresh=True,allow_auto_map=True)
    w.receive_scan(scan,fresh=True,allow_auto_map=True)
    for panel in (observer.fsd_beta,w):observer.tabs.setCurrentWidget(panel);app.processEvents()
    assert find.call_count==1


def test_observation_has_no_file_import_and_rejects_recordings(pages,monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    _,_,observer=pages;w=observer.fsd_2d;bar=observer.fsd_beta.drive_bar
    dialog=Mock(side_effect=AssertionError("File import must not open"))
    monkeypatch.setattr(QFileDialog,"getOpenFileNames",dialog)
    assert not hasattr(w,"source_button")
    for compact in (False,True,False):
        bar.set_compact(compact);bar.refresh(force=True)
        assert bar.btn_map.isHidden()
    bar._choose_recordings();w._open_lidar_recordings();w._open_scenario()
    assert not bar.load_recordings(["not-allowed.npz"])
    assert not w.load_lidar_recordings(["not-allowed.npz"])
    dialog.assert_not_called()


def test_live_capture_still_builds_c1_map_without_touching_simulation(pages,tmp_path):
    from tests.test_fsd_drive import live_scans
    _,simulation,observer=pages;w=observer.fsd_2d;fsd=observer.fsd_beta
    original=simulation.session.scenario.to_dict()
    scans=live_scans()
    for scan in scans:fsd.submit(scan)
    w.receive_scan(scans[-1],fresh=True)
    fsd.drive_bar.record_root=tmp_path
    assert fsd.drive_bar.find_live()
    assert w.slot_picker.wait(30)
    assert w.slot_picker.active_real_map() is not None
    assert w.slot_picker.candidates
    assert fsd.drive_bar.bridge.window is w
    assert simulation.session.scenario.to_dict()==original
