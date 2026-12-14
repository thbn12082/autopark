"""C1 parking workspace owned by Observation, independent of the simulation page."""
import math
from pathlib import Path
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QShortcut, QKeySequence
from PySide6.QtWidgets import QMessageBox
from autopark.application.fsd_live import FsdLive
from autopark.application.straight_trial import straight_trial_matches
from PySide6.QtWidgets import QLabel, QFrame, QGridLayout, QPushButton, QGraphicsRectItem
from autopark.application.session import EDITABLE_STATES, Session, SessionState, SessionError
from autopark.application.vehicle_link import DriveMode
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, wrap_angle
from autopark.storage.scenario_store import load_vehicle_config
from autopark.ui.items import CarItem, RotationHandle, COLOR_GOAL
from autopark.ui.lidar_app import BenchWindow
from autopark.ui.fsd_2d_scene import FsdLiveScanView, FsdMapObstacleLayer, FsdUnknownBackdrop
from autopark.ui import theme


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
                         label="ĐÍCH", on_change=panel._on_goal_item_changed,
                         dashed=False, opacity=.95)
        old_handle = self._rotation_handle
        old_handle.setParentItem(None)
        self._rotation_handle = _TargetRotationHandle(self)
        self._sync_rotation_handle()
        self._label.setPos(self.rear, -self.half - .065)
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
    trial_saved = Signal(str)
    trial_directory = None
    _straight_trial = None

    def __init__(self, fsd, connection=None):
        self._fsd_ui_ready=False
        self._fsd_action_error=None
        self._fsd_stacked=None
        self.fsd = fsd
        self.tracking = FsdLive(fsd.clock)
        self._capture_context = self._pi_stream = self._pi_host = self._subscribe = None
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
        self.live_scan = FsdLiveScanView(body=fsd.body,wheelbase=cfg.wheelbase,
                                       mount_xy=fsd.mount_xy,mount_yaw=fsd.mount_yaw)
        self.live_scan.setParent(self.stage)
        self.live_scan.setMinimumSize(180,180)
        self.live_scan.setGeometry(self.stage.rect())
        self.live_scan.lower()
        self.c1_status = QLabel("Chờ C1")
        self.c1_status.setStyleSheet("color:#b4c9dc;font-size:12px")
        self.header.layout().insertWidget(1,self.c1_status,1)
        self.statusBar().hide()
        if connection is not None and callable(getattr(connection,"status",None)):
            self.set_shared_car_connection(connection)
        fsd.set_parking_provider(lambda:self)
        self._build_fsd_cockpit()
        for panel in (self, fsd):
            shortcut = QShortcut(QKeySequence("Ctrl+F5"), panel)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.plan_straight)
            panel.straight_shortcut = shortcut
            back = QShortcut(QKeySequence("Ctrl+Shift+F5"), panel)
            back.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            back.activated.connect(lambda: self.plan_straight(reverse=True))
            panel.reverse_shortcut = back
        for button in (self.plan_action, fsd.drive_bar.btn_plan):
            button.setToolTip("Lập đường 50 cm · Ctrl+F5 tiến · Ctrl+Shift+F5 lùi")
        self._refresh_status()

    def _build_fsd_cockpit(self):
        """Hai hành động cố định; giữ dispatch/phím cũ nhưng không hiện nút cũ."""
        self.fsd_actions=QFrame(self.stage);self.fsd_actions.setObjectName('fsd2dActions')
        self.fsd_actions.setStyleSheet('QFrame#fsd2dActions{background:#101c29;border:1px solid #24394b;border-radius:14px;}')
        layout=QGridLayout(self.fsd_actions);layout.setContentsMargins(12,10,12,10);layout.setSpacing(7)
        self._fsd_action_layout=layout
        self.plan_action=QPushButton('Lập đường');self.follow_action=QPushButton('Đi bám đường')
        for col,button in enumerate((self.plan_action,self.follow_action)):
            button.setMinimumWidth(0);button.setMinimumHeight(38)
            button.setStyleSheet('QPushButton{padding:6px 12px;font-size:13px;min-height:22px;border-radius:9px;}')
            layout.addWidget(button,0,col);layout.setColumnStretch(col,1)
        self.stop_action=QPushButton('Dừng',self.header)
        self.stop_action.setMinimumWidth(84);theme.set_role(self.stop_action,'danger')
        self.header.layout().addWidget(self.stop_action)
        self.plan_action.clicked.connect(self._plan_from_fsd)
        self.follow_action.clicked.connect(lambda:self._fsd_command('run'))
        self.stop_action.clicked.connect(lambda:self._fsd_command('stop'))
        self.fsd_status=QLabel();self.fsd_status.setWordWrap(True)
        self.fsd_status.setStyleSheet('color:#c5d7e3;font-size:12px;')
        layout.addWidget(self.fsd_status,1,0,1,2)
        layout.addWidget(self.mode_badge,2,0,Qt.AlignmentFlag.AlignLeft)
        hint=QLabel('Kéo / xoay xe xanh để chọn đích')
        hint.setAlignment(Qt.AlignmentFlag.AlignRight);hint.setStyleSheet('color:#8da9b8;font-size:11px;')
        hint.setWordWrap(True)
        self.fsd_hint=hint
        layout.addWidget(hint,2,1)
        self.fsd_legend=QLabel(self.stage)
        self.fsd_legend.setText('Cam: vật cản C1 · Gạch chéo: chưa quan sát\nVùng sáng trước tia đo không xác nhận sàn trống')
        self.fsd_legend.setStyleSheet('color:#b7cbd7;background:#101c29;border:1px solid #24394b;border-radius:9px;padding:8px;font-size:11px;')
        self.fsd_legend.setWordWrap(True)
        self.header.setObjectName('fsd2dHeader')
        self.header.setStyleSheet('QWidget#fsd2dHeader{background:#101c29;border:1px solid #24394b;border-radius:12px;}')
        self.header.layout().setContentsMargins(12,4,12,4)
        self.c1_status.setStyleSheet('color:#a9c2d5;font-size:12px;')
        self.c1_status.setWordWrap(True)
        self._fsd_ui_ready=True
        self._sync_fsd_controls()
        self._arrange_cockpit(self.stage.width(),self.stage.height())

    def _fsd_command(self,name):
        bridge=self.fsd.drive_bar.bridge
        self._fsd_action_error=None
        try:
            if bridge is not None:getattr(bridge,name)()
        except SessionError as exc:
            self._fsd_action_error=(self.session.state,str(exc))
        self._refresh_status();self.fsd.drive_bar.refresh(force=True)

    def _plan_from_fsd(self):
        if self.session.state in (SessionState.COMPLETED,SessionState.STOPPED,SessionState.FAULT):
            bridge = self.fsd.drive_bar.bridge
            if bridge is not None and bridge.snapshot().can_find:
                self._fsd_action_error=None
                try:
                    self._return_to_editing()
                except SessionError as exc:
                    self._fsd_action_error=(self.session.state,str(exc))
                self._sync_fsd_controls()
        else:self._fsd_command('plan')

    def _return_to_editing(self):
        was_real = self.session.drive_mode == DriveMode.VEHICLE_IO
        super()._return_to_editing()
        if was_real and self.session.state in EDITABLE_STATES:
            self.session.set_vehicle_link(None)
            self.tracking.close()
            self.slot_picker.real_map = None
        if self.slot_picker.active_real_map() is None:
            self._auto_map_attempted=False
            self._auto_map_retry_at=float('-inf')

    def _sync_fsd_controls(self):
        if not self._fsd_ui_ready:return
        for w in (self.action_dock,self.map_tools,self.hero,self.steps,self.instrument,self.object_editor,
                  self.lbl_report,self.scene_context,self.combo_case):w.hide()
        bridge=self.fsd.drive_bar.bridge
        snap=bridge.snapshot() if bridge is not None else None
        again=self.session.state in (SessionState.COMPLETED,SessionState.STOPPED,SessionState.FAULT)
        self.plan_action.setEnabled(bool(snap and (snap.can_plan or again and snap.can_find)))
        self.follow_action.setEnabled(bool(snap and snap.can_run))
        self.stop_action.setVisible(bool(snap and snap.can_stop))
        self.stop_action.setEnabled(bool(snap and snap.can_stop))
        theme.set_role(self.follow_action,'primary' if snap and snap.can_run else 'secondary')
        theme.set_role(self.plan_action,'secondary' if snap and snap.can_run else 'primary')
        message=(snap.label if snap is not None else 'Chờ phiên C1')
        if self.slot_picker.active_real_map() is None:
            message='Đang dựng bản đồ C1…' if self.slot_picker.busy else self._capture_problem or 'Giữ xe đứng yên để gom đủ vòng quét C1'
        elif again:message+=' · Lập đường để chọn đích tiếp'
        if self._fsd_action_error is not None and self._fsd_action_error[0]==self.session.state:
            message=self._fsd_action_error[1]
        self.fsd_status.setText(message.replace('Tính đường','Lập đường'))
        self.follow_action.setToolTip((snap.run_label+' · '+snap.drive_note) if snap else 'Chưa có đường')

    def _refresh_mode_widgets(self):
        super()._refresh_mode_widgets()
        self.combo_case.hide()
        self._refresh_goal_target()
        if self.slot_picker.active_real_map() is None:
            self.primary_action.setEnabled(False)
        self._sync_fsd_controls()

    def _rebuild_scene(self):
        super()._rebuild_scene()
        if self._map_layer is not None:
            original=self._map_layer
            self._map_layer=FsdMapObstacleLayer(original)
            self.scene.removeItem(original);self.scene.addItem(self._map_layer)
        for item in self.scene.items():
            if isinstance(item,QGraphicsRectItem) and item.zValue()==-3:
                item.setBrush(QColor('#243b49'))
        self.scene.addItem(FsdUnknownBackdrop(self.view.map_rect.adjusted(-10,-10,10,10)))
        self.view.setBackgroundBrush(QColor('#142330'))
        self.view.fit_scene()
        previous = self.goal_item
        self.scene.removeItem(previous)
        self.goal_item = _TargetCarItem(self)
        self.goal_item.set_pose(self.session.scenario.goal.pose)
        self.scene.addItem(self.goal_item)
        self._refresh_goal_target()
        if hasattr(self.start_item,'_label'):
            self.start_item._label.setText('XE')
        if self._map_layer is not None and not self._map_layer.paths['box'].isEmpty():
            # Thu phần đệm chưa biết, giữ mọi vật đã đo và cả hai xe trong khung.
            # Chỉ đổi camera với tỷ lệ đều hai trục, không sửa bounds của planner.
            focus=self._map_layer.paths['box'].boundingRect()
            for car in (self.start_item,self.goal_item):
                focus=focus.united(car.sceneBoundingRect())
            self.view.map_rect=focus.adjusted(-.18,-.18,.18,.18)
            self.view.fit_scene()
        if hasattr(self, 'live_scan'):
            self.live_scan.set_geometry(self.session.cfg, self.fsd.mount_xy, self.fsd.mount_yaw)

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
        if (self.session.state == SessionState.RUNNING and self.session.drive_mode == DriveMode.VEHICLE_IO
                and not self.isVisible() and not self.fsd.isVisible()):
            self.stop()
        super()._on_tick()
        self._refresh_goal_target()
        self._sync_fsd_controls()

    def _refresh_status(self):
        super()._refresh_status()
        if not hasattr(self,"live_scan"):
            return
        mapped = self.slot_picker.active_real_map() is not None
        self.live_scan.setVisible(not mapped)
        self.view.setVisible(mapped)
        if self._fsd_ui_ready:
            self.fsd_legend.setText('Cam: vật cản C1 · Gạch chéo: chưa quan sát\n' +
                                   ('Bản đồ đã chốt · xe trắng là mốc tham chiếu' if mapped else
                                    'Vùng sáng trước tia đo không xác nhận sàn trống'))
        # Finding a map must remain reachable while waiting for the first snapshot.
        self.find_slots_action.setVisible(self.session.state in EDITABLE_STATES)
        if not mapped:
            self.phase_hint.setText("C1 hiện quanh xe. Giữ xe đứng yên để dựng bản đồ và tìm ô đỗ.")
            self.lbl_plan.setText("Đang dựng bản đồ C1…" if self.slot_picker.busy else
                                  self._capture_problem or "Chờ dữ liệu C1 trực tiếp từ Kết nối xe")
        source = "C1 trực tiếp" if self._c1_source == "pi_lidar" else "C1 phát lại / nguồn ngoài"
        self.c1_status.setText(("Bản đồ C1 đã chốt · " if mapped else "") +
                                      (source if self._c1_fresh else "C1 chưa có dữ liệu mới"))
        self.c1_status.setToolTip("C1 quét ở độ cao khoảng 16 cm. Vật thấp có thể nằm dưới mặt quét.")
        if self.session.drive_mode == DriveMode.SIM:
            self.mode_badge.setText("Xe thật · C1" if self.real_requested() else "Xe ảo trên C1")
            if self.session.state == SessionState.READY:self.primary_action.setText("Chạy xe ảo   →")
        snap = self.fsd.drive_bar.bridge.snapshot() if self.fsd.drive_bar.bridge is not None else None
        self._refresh_goal_target()
        if mapped and snap is not None and snap.can_edit:
            self.phase_hint.setText("Kéo xe đích màu xanh, kéo nút tròn để xoay. Thả chuột để xác nhận đích.")
        if self.session.state == SessionState.EDITING:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_plan)
        elif self.session.state == SessionState.READY:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_run)
        self._sync_fsd_controls()

    def receive_scan(self, scan, *, fresh, allow_auto_map=False):
        self.live_scan.set_geometry(self.session.cfg, self.fsd.mount_xy, self.fsd.mount_yaw)
        source_key = self.mapping_source_key()
        if source_key != self._auto_map_source_key:
            # Nguồn mới được gom đủ vòng rồi thử lại; không lặp yêu cầu theo từng khung ảnh/quét.
            self._auto_map_source_key = source_key
            self._auto_map_attempted = False
            self._auto_map_retry_at = float('-inf')
        self._c1_fresh = bool(fresh and scan is not None and scan.stamp.valid and scan.stamp.source_id == "pi_lidar")
        self._c1_source = scan.stamp.source_id if self._c1_fresh else ""
        shown = scan if self._c1_fresh else None
        self.tracking.feed(shown, self._pi_host, self._live_context())
        if (self.tracking.error and self.tracking.source is None and self._pi_stream is not None
                and self._c1_fresh and self.session.state in EDITABLE_STATES
                and self.tracking.disconnected):
            # Giữ ảnh cuối khi ngắt; khi có nguồn mới, không tái dùng đích/đường của bản đồ cũ.
            self.slot_picker.real_map = None
            self._auto_map_attempted = False
            self._capture_context = None
            self.tracking.error = ""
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

    def _arrange_cockpit(self,width,height):
        super()._arrange_cockpit(width,height)
        if hasattr(self,"live_scan"):
            self.live_scan.setGeometry(self.stage.rect())
            self.live_scan.lower()
        if not self._fsd_ui_ready:return
        margin=12
        self.header.setGeometry(margin,margin,max(1,width-2*margin),52)
        stacked=width<460
        if stacked!=self._fsd_stacked:
            layout=self._fsd_action_layout
            for widget in (self.plan_action,self.follow_action,self.fsd_status,self.mode_badge,self.fsd_hint):
                layout.removeWidget(widget)
            layout.addWidget(self.plan_action,0,0,1,2 if stacked else 1)
            layout.addWidget(self.follow_action,1 if stacked else 0,0 if stacked else 1,1,2 if stacked else 1)
            layout.addWidget(self.fsd_status,2 if stacked else 1,0,1,2)
            layout.addWidget(self.mode_badge,3 if stacked else 2,0,Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(self.fsd_hint,3 if stacked else 2,1)
            self._fsd_stacked=stacked
        dock_height=174 if stacked else 126 if width<700 else 112
        self.fsd_actions.setGeometry(margin,max(76,height-dock_height-margin),max(1,width-2*margin),dock_height)
        self.fsd_legend.setGeometry(margin,max(76,height-dock_height-78),min(390,max(1,width-2*margin)),54)
        self.view.safe_insets=(24,80,24,dock_height+92)
        self.view.reframe()
        self.action_dock.hide();self.map_tools.hide()
        self.fsd_actions.raise_();self.header.raise_();self.fsd_legend.raise_()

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

    def use_real_lidar_map(self, real, scenario):
        if not super().use_real_lidar_map(real, scenario):
            return False
        self.tracking.capture(real, self.session.cfg, self._pi_host, self._capture_context, self._subscribe)
        return True

    def accept_pi_stream(self, host, stream, subscribe=None):
        """Gắn danh tính luồng thật; tên source_id của bản phát lại không đủ."""
        self._pi_host = host
        self._pi_stream = stream
        self._subscribe = subscribe

    def _live_context(self):
        return (self._pi_stream, self.mapping_source_key()) if self._pi_stream else None

    def real_requested(self):
        conn = self._shared_car_connection
        return self.trial_directory is not None or bool(
            conn is not None and conn.mode == "pi" and (conn.connected or conn.requested))

    def plan_straight(self, *, reverse=False):
        """Ctrl+F5 chỉ đặt đích và lập đường. Không bao giờ phát lệnh cho xe."""
        bridge = self.fsd.drive_bar.bridge
        self._fsd_action_error = None
        ok = bridge is not None and bridge.service.plan_straight(reverse=reverse)
        self._straight_trial = (self.session.plan_version, reverse, ok)
        if ok:
            self._refresh_status()
            self.fsd.drive_bar.refresh(force=True)

        else:
            side = "sau đuôi" if reverse else "trước mũi"
            message = f"Chờ bản đồ C1 hoặc kiểm khoảng trống {side} xe, rồi chọn lại bài 50 cm."
            self._fsd_action_error = (self.session.state, message)
            self.fsd.drive_bar._notice = message
            self.fsd.drive_bar.refresh(force=True)
            self._sync_fsd_controls()

    def _trial_problem(self):
        request = self._straight_trial
        if request is not None and self.session.plan_version == request[0]:
            if not request[2] or not straight_trial_matches(
                    self.session.scenario.start, self.session.trajectory, request[1]):
                return "Đường chưa khớp bài 50 cm đã chọn. Kiểm khoảng trống rồi lập lại đường."
        return ""

    def run(self):
        real = self.slot_picker.active_real_map()
        if real is None or self.session.state != SessionState.READY:
            return
        problem = self._trial_problem()
        if problem:
            QMessageBox.warning(self, "Chưa chạy xe", problem)
            return
        if self.trial_directory is not None:
            conn = self._shared_car_connection
            if conn is None or not conn.connected or conn.mode != "pi":
                QMessageBox.warning(self, "Chưa chạy xe", "Mở Kết nối xe và kết nối lại đúng Pi.")
                return
        if not self.real_requested():
            if self.session.drive_mode != DriveMode.SIM:
                self.session.set_vehicle_link(None)
            super().run()
            return
        if self.session.trajectory is None or self.sync_flash.lit() or not self._c1_fresh:
            self._fsd_action_error = (self.session.state, "Chờ C1 trực tiếp")
            return
        # Không tự đổi lượt chạy xe ảo thành lượt chạy xe thật khi kết nối vừa đổi.
        context = self._live_context()
        trajectory = self.session.trajectory
        conn = self._shared_car_connection
        board = conn.io
        try:
            issues = self.tracking.start_issues(conn, real, context, trajectory)
        except (OSError, RuntimeError, ValueError) as exc:
            issues = [str(exc)]
        if issues:
            self._fsd_action_error = (self.session.state, issues[0])
            QMessageBox.warning(self, "Chưa chạy xe", "Chưa cấp quyền lái:\n• " + "\n• ".join(issues))
            return
        first_leg = "tiến" if trajectory.points[0].direction == 1 else "lùi"
        answer = QMessageBox.question(
            self, "Xe thật · bám đường C1",
            f"Cho xe thật {first_leg} trước, bám đường {trajectory.length*100:.0f} cm, "
            f"{trajectory.n_cusps} lần đổi chiều?\nGiữ vùng chạy trống và quan sát xe.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if (context != self._live_context() or real is not self.slot_picker.active_real_map()
                or board is not conn.io or trajectory is not self.session.trajectory
                or self.session.state != SessionState.READY or not self._c1_fresh):
            QMessageBox.warning(self, "Chưa chạy", "Nguồn xe hoặc đường đã thay đổi, hãy lập lại đường.")
            return
        link = None
        try:
            issues = self.tracking.start_issues(conn, real, context, trajectory)
            if issues or self._trial_problem():
                QMessageBox.warning(self, "Chưa chạy xe", "\n".join(issues) or self._trial_problem())
                return
            link = self.tracking.borrow(conn, self, real, context)
            if self.trial_directory is not None:
                from autopark.storage.vehicle_trial import save_trial
                request = self._straight_trial
                link.reverse_trial = bool(request and request[0] == self.session.plan_version and request[1] and request[2])
                goal, sources = self.session.scenario.goal, tuple(real.sources)
                directory = self.trial_directory
                def record(result, commands, events):
                    save_trial(directory, goal, dict(result, map_sources=sources, first_leg=first_leg,
                               trajectory_m=trajectory.length), commands, events, self.trial_saved.emit)
                link.on_trial_end = record
            self.session.set_vehicle_link(link)
            self._start_selected_run()
        except (RuntimeError, ValueError, SessionError) as exc:
            if link is not None:
                link.close()
            QMessageBox.warning(self, "Chưa chạy xe", str(exc))
        finally:
            if link is not None and self.session.state == SessionState.READY:
                link.close()
                if self.session.vehicle_link is link:
                    self.session.set_vehicle_link(None)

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
        accepted = super().load_lidar_recordings([save_live_recording(scans,root)])
        if accepted:
            self._capture_context = self._live_context()
        return accepted

    def _on_case_activated(self, index):
        return

    def closeEvent(self,event):
        if not self._shutdown:
            self._shutdown = True
            self.tracking.close()
            super().closeEvent(event)
        else:event.accept()
