"""C1 parking workspace owned by Observation, independent of the simulation page."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from autopark.application.session import EDITABLE_STATES, Session, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario
from autopark.storage.scenario_store import load_vehicle_config
from autopark.ui.lidar_app import BenchWindow
from autopark.ui.scan_view import ScanView


class Fsd2DPanel(BenchWindow):
    live_only = True

    def __init__(self, fsd, connection=None):
        self.fsd = fsd
        self._auto_map_attempted = False
        self._c1_fresh = False
        self._c1_source = ""
        self._received_scan = None
        self._display_key = None
        self._shutdown = False
        cfg = load_vehicle_config(Path(__file__).resolve().parents[2] / "configs/vehicle_measured.json")
        scenario = Scenario("C1 · chờ dữ liệu", Bounds(-2,-2,2,2), Pose(0,0,0), ParkingGoal(Pose(0,0,0)))
        super().__init__(Session(scenario,cfg), None, port=None, recording=None)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setMinimumSize(0,0)
        for label in self.header.findChildren(QLabel):
            if label.text() == "Đỗ xe":label.setText("FSD 2D")
        self.combo_case.hide()
        self.box_file.hide()
        self.box_obstacles.hide()
        self.box_start.hide()
        self.live_scan = ScanView(max_range=2.,front_up=True)
        self.live_scan.setParent(self.stage)
        self.live_scan.setMinimumSize(180,180)
        self.live_scan.setGeometry(self.stage.rect())
        self.live_scan.lower()
        self.c1_status = QLabel("Chờ C1")
        self.c1_status.setStyleSheet("color:#b4c9dc;font-size:12px")
        self.header.layout().insertWidget(1,self.c1_status,1)
        self._tof_text = "ToF · chưa có số đo mới"
        self.statusBar().hide()
        if connection is not None and callable(getattr(connection,"status",None)):
            self.set_shared_car_connection(connection)
        fsd.set_parking_provider(lambda:self)
        self._refresh_status()

    def _refresh_mode_widgets(self):
        super()._refresh_mode_widgets()
        self.combo_case.hide()
        if self.slot_picker.active_real_map() is None:
            self.primary_action.setEnabled(False)

    def _refresh_status(self):
        super()._refresh_status()
        if not hasattr(self,"live_scan"):
            return
        mapped = self.slot_picker.active_real_map() is not None
        self.live_scan.setVisible(not mapped)
        self.view.setVisible(mapped)
        # Finding a map must remain reachable while waiting for the first snapshot.
        self.find_slots_action.setVisible(self.session.state in EDITABLE_STATES)
        if not mapped:
            self.phase_hint.setText("C1 hiện quanh xe. Giữ xe đứng yên để dựng bản đồ và tìm ô đỗ.")
            self.lbl_plan.setText("Đang dựng bản đồ C1…" if self.slot_picker.busy else
                                  "Chờ dữ liệu C1 trực tiếp từ Kết nối xe")
        source = "C1 trực tiếp" if self._c1_source == "pi_lidar" else "C1 phát lại / nguồn ngoài"
        self.c1_status.setText(("Bản đồ C1 đã chốt · " if mapped else "") +
                                      (source if self._c1_fresh else "C1 chưa có dữ liệu mới"))
        self.c1_status.setToolTip("Bản đồ đã chốt giữ làm tham chiếu; định vị và START được kiểm riêng.\n"+self._tof_text)
        if self.session.drive_mode == DriveMode.SIM:
            self.mode_badge.setText("Xe ảo trên C1")
            if self.session.state == SessionState.READY:self.primary_action.setText("Chạy xe ảo   →")
        snap = self.fsd.drive_bar.bridge.snapshot() if self.fsd.drive_bar.bridge is not None else None
        if self.session.state == SessionState.EDITING:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_plan)
        elif self.session.state == SessionState.READY:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_run)

    def receive_scan(self, scan, *, fresh, allow_auto_map=False):
        self._c1_fresh = bool(fresh and scan is not None and scan.stamp.valid and scan.stamp.source_id == "pi_lidar")
        self._c1_source = scan.stamp.source_id if self._c1_fresh else ""
        shown = scan if self._c1_fresh else None
        if shown is not self._received_scan:
            self._received_scan = shown
            if self.slot_picker.active_real_map() is None or shown is None:
                self.live_scan.set_scan(shown,stale=not self._c1_fresh)
        if (allow_auto_map and self._c1_fresh and self._c1_source == "pi_lidar" and not self._auto_map_attempted
                and self.slot_picker.active_real_map() is None and not self.slot_picker.busy
                and self.session.state == SessionState.EDITING):
            _, problem = self.fsd.live_scans()
            if problem is None:
                self._auto_map_attempted = True
                self.fsd.drive_bar.find_live()
        key=(self._c1_fresh,self._c1_source,id(self.slot_picker.active_real_map()),self.slot_picker.busy,self.session.state)
        if key != self._display_key:
            self._display_key=key
            self._refresh_status()

    def set_tof_overlay(self, frame):
        text = "ToF · chưa có số đo mới"
        if frame is not None and frame.fresh:
            text = "ToF · " + frame.source + "\n" + " · ".join(f"{r.label}: {r.readout}" for r in frame.readings)
        if text != self._tof_text:
            self._tof_text = text
            self.c1_status.setToolTip(text)

    def _arrange_cockpit(self,width,height):
        super()._arrange_cockpit(width,height)
        if hasattr(self,"live_scan"):
            self.live_scan.setGeometry(self.stage.rect())
            self.live_scan.lower()

    def find_slots(self):
        if self.fsd.drive_bar.find_live():
            self._auto_map_attempted = True
        self._refresh_status()
        self.lbl_plan.setText(self.fsd.drive_bar.status.text())

    def _place_goal(self, point):
        if self.slot_picker.active_real_map() is None:return False
        return super()._place_goal(point)

    def plan(self, *args, **kwargs):
        if self.slot_picker.active_real_map() is None:return None
        if self.fsd.drive_bar.bridge is not None and not self.fsd.drive_bar.bridge.snapshot().can_plan:return None
        return super().plan(*args, **kwargs)

    def run(self):
        if self.slot_picker.active_real_map() is None:return
        super().run()

    def _open_scenario(self):
        return

    def _open_lidar_recordings(self):
        return

    def load_lidar_recordings(self, paths):
        self.statusBar().showMessage("FSD chỉ dùng dữ liệu C1 trực tiếp từ Kết nối xe.",6000)
        return False

    def load_live_scans(self, scans, root=None):
        """Only current C1 samples enter this workspace; files are internal capture artifacts."""
        from autopark.ui.fsd_drive import save_live_recording
        if (not self._c1_fresh or not scans or
                any(not s.stamp.valid or s.stamp.source_id != "pi_lidar" for s in scans)):
            return False
        return super().load_lidar_recordings([save_live_recording(scans,root)])

    def _on_case_activated(self, index):
        return

    def closeEvent(self,event):
        if not self._shutdown:
            self._shutdown = True
            super().closeEvent(event)
        else:event.accept()
