"""C1 parking workspace owned by Observation, independent of the simulation page."""
import math
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel
from autopark.application.session import EDITABLE_STATES, Session, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, wrap_angle
from autopark.storage.scenario_store import load_vehicle_config
from autopark.ui.items import CarItem, RotationHandle, COLOR_GOAL
from autopark.ui.lidar_app import BenchWindow
from autopark.ui.scan_view import ScanView


class _TargetRotationHandle(RotationHandle):
    """Keep Parking's metric rotation, committing only the finished gesture."""

    def mousePressEvent(self, event):
        if not self.owner.begin_gesture():
            event.ignore()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.owner.gesture_allowed():
            self.owner.cancel_gesture()
            event.ignore()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.owner.finish_gesture()


class _TargetCarItem(CarItem):
    """The existing Parking car artwork/handlers with a cancellable draft drag."""

    def __init__(self, panel):
        self.panel = panel
        self.gesture = None
        super().__init__(panel.session.cfg, QColor("#35bd91"), QColor("#143d36"), COLOR_GOAL,
                         label="ĐÍCH · KÉO / XOAY", on_change=panel._on_goal_item_changed,
                         dashed=True, opacity=.9)
        old_handle = self._rotation_handle
        old_handle.setParentItem(None)
        self._rotation_handle = _TargetRotationHandle(self)
        self._sync_rotation_handle()
        self.setZValue(6)
        self.setToolTip("Kéo xe xanh để đặt đích; kéo nút tròn để xoay. Thả chuột để xác nhận.")

    def _sync_rotation_handle(self):
        super()._sync_rotation_handle()
        # Keep the affordance visible even before the first selection.
        self._rotation_handle.setVisible(self._editable)

    def set_editable(self, enabled):
        if not enabled and self.gesture is not None:
            self.cancel_gesture()
        super().set_editable(enabled)

    def begin_gesture(self):
        if not self.panel._can_edit_goal():
            return False
        self.gesture = (self.panel._goal_edit_context(), self.pose())
        return True

    def gesture_allowed(self):
        return (self.gesture is not None and self._editable and self.panel._can_edit_goal()
                and self.gesture[0] == self.panel._goal_edit_context())

    def cancel_gesture(self):
        self.gesture = None
        scene = self.scene()
        if scene is not None and scene.mouseGrabberItem() in (self, self._rotation_handle):
            scene.mouseGrabberItem().ungrabMouse()
        self.set_pose(self.panel._display_goal_pose())

    def finish_gesture(self):
        valid = self.gesture_allowed()
        changed = self.gesture is not None and self.pose() != self.gesture[1]
        pose = self.pose()
        self.gesture = None
        if valid and changed:
            self.panel._commit_goal_pose(pose)
        else:
            self.set_pose(self.panel._display_goal_pose())

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.begin_gesture():
            event.ignore()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.gesture_allowed():
            self.cancel_gesture()
            event.ignore()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.finish_gesture()


class Fsd2DPanel(BenchWindow):
    live_only = True

    def __init__(self, fsd, connection=None):
        self.fsd = fsd
        self._auto_map_attempted = False
        self._auto_map_source_key = None
        self._auto_map_retry_at = float("-inf")
        self._capture_problem = None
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
        self._refresh_goal_target()
        if self.slot_picker.active_real_map() is None:
            self.primary_action.setEnabled(False)

    def _rebuild_scene(self):
        super()._rebuild_scene()
        previous = self.goal_item
        self.scene.removeItem(previous)
        self.goal_item = _TargetCarItem(self)
        self.goal_item.set_pose(self.session.scenario.goal.pose)
        self.scene.addItem(self.goal_item)
        self._refresh_goal_target()

    def _can_edit_goal(self):
        bridge = self.fsd.drive_bar.bridge
        return bool(bridge is not None and bridge.snapshot().can_edit)

    def _goal_edit_context(self):
        sc = self.session.scenario
        return (id(self.slot_picker.active_real_map()), id(sc), id(self.session.cfg),
                repr(self.session.cfg), sc.start, sc.goal.pose, repr(sc.bounds),
                self.view.viewportTransform(), self.view.viewport().size(), self.goal_source_context())

    def goal_source_context(self):
        return self._c1_fresh, self._c1_source, self.fsd.goal_edit_context()

    def mapping_source_key(self) -> tuple:
        """Định danh phiên/nguồn/hệ tọa độ; nhịp quét và tuổi mẫu không làm đổi bản chụp đang dựng."""
        return self.fsd.goal_edit_context()[:-1]

    def hideEvent(self, event):
        target = getattr(self, "goal_item", None)
        if isinstance(target, _TargetCarItem) and target.gesture is not None:
            target.cancel_gesture()
        super().hideEvent(event)

    def _display_goal_pose(self):
        """Read the same display-only draft as 3D, without changing Session."""
        bridge = self.fsd.drive_bar.bridge
        if bridge is not None:
            snap = bridge.snapshot()
            if snap.goal is not None:
                return Pose(*snap.goal)
            overlay = bridge.overlay(snap)
            draft = getattr(overlay, "draft_goal", None)
            if draft is not None and snap.pose is not None:
                x, y, yaw = draft
                px, py, heading = snap.pose
                c, s = math.cos(heading), math.sin(heading)
                return Pose(px + c*x - s*y, py + s*x + c*y, wrap_angle(heading + yaw))
        return self.session.scenario.goal.pose

    def _refresh_goal_target(self):
        if not hasattr(self, "goal_item"):
            return
        mapped = self.slot_picker.active_real_map() is not None
        editable = self._can_edit_goal()
        if self.start_item._editable:
            self.start_item.set_editable(False)
        self.start_item.setFlag(self.start_item.GraphicsItemFlag.ItemIsSelectable, False)
        self.start_item.setToolTip("Xe tham chiếu của bản đồ C1 · không kéo hoặc xoay")
        target = self.goal_item
        if isinstance(target, _TargetCarItem):
            if target.gesture is not None and not target.gesture_allowed():
                target.cancel_gesture()
            if target.gesture is None:
                target.set_pose(self._display_goal_pose())
        if target._editable != editable:
            target.set_editable(editable)
        target.setVisible(mapped)

    def _commit_goal_pose(self, pose):
        bridge = self.fsd.drive_bar.bridge
        snap = bridge.snapshot() if bridge is not None else None
        applied = False
        if snap is not None and snap.can_edit and snap.pose is not None:
            px, py, heading = snap.pose
            c, s = math.cos(heading), math.sin(heading)
            dx, dy = pose.x - px, pose.y - py
            applied = bridge.set_goal(c*dx + s*dy, -s*dx + c*dy, wrap_angle(pose.yaw - heading))
        self._refresh_goal_target()
        self.fsd.drive_bar.refresh(force=True)
        return applied

    def _on_goal_item_changed(self):
        target = self.goal_item
        if isinstance(target, _TargetCarItem) and target.gesture is not None:
            if not target.gesture_allowed():
                target.cancel_gesture()
            return
        self._commit_goal_pose(target.pose())

    def _on_start_item_changed(self):
        self.start_item.set_pose(self.session.scenario.start)

    def _on_start_editor_changed(self, pose):
        self.start_editor.set_pose(self.session.scenario.start)

    def _on_tick(self):
        super()._on_tick()
        self._refresh_goal_target()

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
                                  self._capture_problem or "Chờ dữ liệu C1 trực tiếp từ Kết nối xe")
        source = "C1 trực tiếp" if self._c1_source == "pi_lidar" else "C1 phát lại / nguồn ngoài"
        self.c1_status.setText(("Bản đồ C1 đã chốt · " if mapped else "") +
                                      (source if self._c1_fresh else "C1 chưa có dữ liệu mới"))
        self.c1_status.setToolTip("Bản đồ đã chốt giữ làm tham chiếu; định vị và START được kiểm riêng.\n"+self._tof_text)
        if self.session.drive_mode == DriveMode.SIM:
            self.mode_badge.setText("Xe ảo trên C1")
            if self.session.state == SessionState.READY:self.primary_action.setText("Chạy xe ảo   →")
        snap = self.fsd.drive_bar.bridge.snapshot() if self.fsd.drive_bar.bridge is not None else None
        self._refresh_goal_target()
        if mapped and snap is not None and snap.can_edit:
            self.phase_hint.setText("Kéo xe đích màu xanh, kéo nút tròn để xoay. Thả chuột để xác nhận đích.")
        if self.session.state == SessionState.EDITING:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_plan)
        elif self.session.state == SessionState.READY:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_run)

    def receive_scan(self, scan, *, fresh, allow_auto_map=False):
        source_key = self.mapping_source_key()
        if source_key != self._auto_map_source_key:
            # Nguồn mới được gom đủ vòng rồi thử lại; không lặp yêu cầu theo từng khung ảnh/quét.
            self._auto_map_source_key = source_key
            self._auto_map_attempted = False
            self._auto_map_retry_at = float('-inf')
        self._c1_fresh = bool(fresh and scan is not None and scan.stamp.valid and scan.stamp.source_id == "pi_lidar")
        self._c1_source = scan.stamp.source_id if self._c1_fresh else ""
        shown = scan if self._c1_fresh else None
        if shown is not self._received_scan:
            self._received_scan = shown
            if self.slot_picker.active_real_map() is None or shown is None:
                self.live_scan.set_scan(shown,stale=not self._c1_fresh)
        if self.slot_picker.active_real_map() is None:
            _, self._capture_problem = self.fsd.live_scans()
        if (allow_auto_map and self._c1_fresh and self._c1_source == "pi_lidar" and not self._auto_map_attempted
                and self.slot_picker.active_real_map() is None and not self.slot_picker.busy
                and self.session.state == SessionState.EDITING and self.fsd.clock() >= self._auto_map_retry_at):
            if self._capture_problem is None:
                self._auto_map_retry_at = self.fsd.clock() + 1.0
                self._auto_map_attempted = bool(self.fsd.drive_bar.find_live())
        key=(self._c1_fresh,self._c1_source,id(self.slot_picker.active_real_map()),self.slot_picker.busy,self.session.state,
             self._capture_problem)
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
        return self._commit_goal_pose(Pose(point.x(), point.y(), self._display_goal_pose().yaw))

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
