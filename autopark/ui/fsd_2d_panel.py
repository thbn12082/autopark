"""C1 parking workspace owned by Observation, independent of the simulation page."""
import math
from uuid import uuid4
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QPointF
from PySide6.QtGui import QAction, QColor, QShortcut, QKeySequence, QPainterPath, QPen
from PySide6.QtWidgets import QMessageBox, QGraphicsPathItem
from autopark.application.fsd_live import FsdLive
from autopark.application.fsd_control import FsdControlLoop
from autopark.application.parking_recovery import ReplanTicket
from autopark.application.parking_service import AFTER_RUN_STATES
from autopark.application.straight_trial import straight_trial_matches
from PySide6.QtWidgets import QLabel, QFrame, QGridLayout, QPushButton, QGraphicsRectItem
from autopark.application.session import EDITABLE_STATES, Session, SessionState, SessionError
from autopark.application.vehicle_link import DriveMode
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, wrap_angle
from autopark.storage.scenario_store import load_vehicle_config
from autopark.ui.items import CarItem, RotationHandle, COLOR_GOAL
from autopark.ui.lidar_app import BenchWindow
from autopark.ui.fsd_2d_scene import FsdLiveScanView, FsdMapObstacleLayer, FLOOR
from autopark.ui import theme
from autopark.ui.car_2d_art import prepare_drive_art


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
        self._label.hide()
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
        # Khi xe đích chiếm gần hết ô, bấm thân xe vẫn đổi được kiểu
        # đỗ. Kéo thân hoặc xoay tay nắm vẫn giữ hành vi đặt đích tự do.
        tap = (event.button() == Qt.MouseButton.LeftButton and self.gesture_allowed()
               and self.pose() == self.gesture[1]
               and (event.screenPos() - event.buttonDownScreenPos(Qt.MouseButton.LeftButton)).manhattanLength() < 3)
        super().mouseReleaseEvent(event)
        self.finish_gesture()
        if tap:
            bridge = self.panel.fsd.drive_bar.bridge
            snap = bridge.snapshot() if bridge is not None else None
            if snap and snap.can_edit and snap.chosen is not None and len(snap.modes) > 1:
                bridge.pick(snap.chosen)
                self.panel.fsd.drive_bar.refresh(force=True)


class Fsd2DPanel(BenchWindow):
    live_only = True
    trial_saved = Signal(str)
    calibration_saved = Signal(object, str)
    trial_directory = None
    _straight_trial = None

    def __init__(self, fsd, connection=None):
        self._pending_case = None
        self._queued_straight = None
        self._live_points = None
        self._survey = None
        self._survey_frame = self._survey_frame_context = None
        self._replan_view = None
        self._fsd_ui_ready=False
        self._fsd_action_error=None
        self._fsd_stacked=None
        self.fsd = fsd
        self.tracking = FsdLive()
        self._capture_context = self._pi_stream = self._pi_host = self._subscribe = None
        self._auto_map_attempted = False
        self._auto_map_source_key = None
        self._auto_map_retry_at = float("-inf")
        self._capture_problem = None
        self._capture_ready_at = None
        self._capture_end_t = None
        self._c1_fresh = False
        self._c1_source = ""
        self._received_scan = None
        self._display_key = None
        self._shutdown = False
        self._control_loop = None
        self._control_frame = None
        self._next_motion_at = 0.
        self._replan = self._replan_capture = self._replanned_version = None
        cfg = load_vehicle_config(Path(__file__).resolve().parents[2] / "configs/vehicle_measured.json")
        scenario = Scenario("C1 · chờ dữ liệu", Bounds(-2,-2,2,2), Pose(0,0,0), ParkingGoal(Pose(0,0,0)))
        from autopark.planning.portfolio import PortfolioParams
        plans = PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
        super().__init__(Session(scenario, cfg, planner_params=plans), None, port=None, recording=None)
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
        self._calibration_notice = None
        self._profile_plan = None
        self._run_hint = None
        self.calibration_saved.connect(self._finish_calibration)
        for button in (self.follow_action, fsd.drive_bar.btn_run):
            button.setAutoDefault(False)
            button.setAutoRepeat(False)
        # Dòng trạng thái vẫn nhận chuột phải khi chưa có đích để bật nút Lập đường.
        # Mỗi thao tác chỉ thuộc tab đang hiện, kể cả khi tiêu điểm nằm ở thanh tab.
        for panel, status in ((self, self.fsd_status), (fsd, fsd.drive_bar.status)):
            status.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            for reverse, label, keys in (
                (False, "Tiến thẳng 50 cm", ("Ctrl+F5",)),
                (True, "Lùi thẳng 50 cm", ("Ctrl+F6", "Ctrl+Shift+F5")),
            ):
                action = QAction(label, status)
                action.setShortcuts([QKeySequence(key) for key in keys])
                action.setAutoRepeat(False)
                action.triggered.connect(lambda checked=False, back=reverse: self.plan_straight(reverse=back))
                status.addAction(action)
            calibration = QAction("Hiệu chuẩn xe · tiến, cua và lùi", status)
            calibration.setShortcut(QKeySequence("Ctrl+F7"))
            calibration.setAutoRepeat(False)
            calibration.triggered.connect(self.plan_calibration)
            status.addAction(calibration)
            back_first = QAction("Hiệu chuẩn xe · lùi chữ S rồi tiến về", status)
            back_first.setShortcut(QKeySequence("Ctrl+Shift+F7"))
            back_first.setAutoRepeat(False)
            back_first.triggered.connect(lambda checked=False: self.plan_calibration(reverse=True))
            status.addAction(back_first)
            add_view = QAction("Ghép thêm góc quét C1 tại chỗ đang đứng", status)
            add_view.setShortcut(QKeySequence("Ctrl+Shift+R"))
            add_view.setAutoRepeat(False)
            add_view.triggered.connect(self._add_c1_view)
            status.addAction(add_view)
            panel.refresh_c1 = QShortcut(QKeySequence("Ctrl+R"), panel)
            panel.refresh_c1.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            panel.refresh_c1.activated.connect(self.reset_trial_map)
        for button in (self.plan_action, fsd.drive_bar.btn_plan):
            button.setToolTip("Kéo xe xanh để đặt đích, kéo nút tròn để xoay. Đích mới sẽ quét lại C1.\nThử 50 cm bằng Ctrl+F5 (tiến), Ctrl+F6 (lùi) hoặc nhấp phải dòng trạng thái.")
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
            button.setStyleSheet('QPushButton{padding:6px 12px;font-size:14px;min-height:22px;border-radius:9px;}')
            layout.addWidget(button,0,col);layout.setColumnStretch(col,1)
        self.stop_action = QPushButton("DỪNG", self.fsd_actions)
        self.stop_action.setMinimumHeight(38)
        self.stop_action.setStyleSheet("background:#a33846;color:white;border-radius:9px;font-weight:600")
        self.header.hide()
        self.plan_action.clicked.connect(self._plan_from_fsd)
        self.follow_action.clicked.connect(lambda:self._fsd_command('run'))
        self.stop_action.clicked.connect(lambda:self._fsd_command('stop'))
        self.fsd_status=QLabel();self.fsd_status.setWordWrap(True)
        self.fsd_status.setStyleSheet('color:#c5d7e3;font-size:14px;')
        layout.addWidget(self.fsd_status,1,0,1,2)
        layout.addWidget(self.mode_badge,2,0,Qt.AlignmentFlag.AlignLeft)
        self.view.setAccessibleDescription('Kéo xe xanh để đặt đích, kéo nút tròn để xoay.')
        self._fsd_ui_ready=True
        self._sync_fsd_controls()
        self._arrange_cockpit(self.stage.width(),self.stage.height())

    def _fill_case_combo(self):
        # Danh mục kiểm thử không phải dữ liệu hiển thị trên FSD.
        self._case_entries = {}
        self.combo_case.hide()

    def _test_case(self, key):
        """Đầu vào cho bộ kiểm thử C1 ngoại tuyến, không có menu tình huống."""
        if not self._case_entries:
            from autopark.application.c1_cases import head_in_case
            from autopark.application.scenario_catalog import entries
            self._case_entries = {entry.key: entry for entry in entries()}
            self._case_entries["c1_head_in"] = head_in_case(self._case_entries["demo_vuong_goc"])
        return self._case_entries.get(key)

    def reset_trial_map(self):
        """Chỉ nhận vòng quét sau yêu cầu làm mới, kể cả khi vừa kết thúc lượt trước."""
        bridge = self.fsd.drive_bar.bridge
        if (bridge is None or not bridge.snapshot().can_find or self._pi_stream is None
                or not self._prepare_selection()):
            return False
        self._survey = None
        self._capture_context = None
        self._restart_capture(None)
        return True

    def _add_c1_view(self):
        """Chốt thêm một chỗ đặt từ cùng luồng Pi. Lấy góc mới làm gốc xuất phát."""
        real = self.slot_picker.active_real_map()
        context = self._live_context()
        if (not self._c1_fresh or self._c1_source != "pi_lidar"
                or real is None or real is not self.tracking.map or not context
                or context != self.tracking.context
                or self.slot_picker.busy):
            self._fsd_action_error = (self.session.state, "Cần bản đồ C1 trực tiếp và xe ở trạng thái chỉnh.")
            self._refresh_status()
            return False
        # Khi xe vừa tới đích, chỉ ghép góc mới sau khi phiên đã
        # trả quyền điều khiển. Vẫn dùng gốc xe hiện tại và cùng luồng Pi.
        previous = tuple(real.sources[:3])
        if not self._prepare_selection() or context != self._live_context():
            return False
        key = self.fsd.drive_bar.bridge.service.case_key
        self._survey = (context, previous)
        self._restart_capture(key)
        return True

    def _restart_capture(self, key):
        self._capture_ready_at = None
        self._replan = self._replan_capture = self._replanned_version = None
        self._profile_plan = self._calibration_notice = None
        self.session.set_goal_pose(self.session.scenario.start)
        self.slot_picker.drop()
        self.slot_picker.real_map = None
        self.tracking.close()
        self._fsd_manual_goal = self._straight_trial = self._fsd_action_error = None
        self._queued_straight = None
        self._pending_case = (key, self._pi_stream) if key else None
        self._auto_map_attempted = False
        self._auto_map_retry_at = float("-inf")
        self._capture_end_t = None
        self.fsd.begin_stationary_capture()
        self._sync_path_items()
        self._refresh_all()
        self.fsd.drive_bar.refresh(force=True)

    def _prepare_selection(self):
        """Chỉ quay về chỉnh đích khi phiên trước đã trả quyền lái."""
        bridge = self.fsd.drive_bar.bridge
        if bridge is None or self._control_loop is not None:
            return False
        if self.session.state in AFTER_RUN_STATES:
            if not bridge.snapshot().can_find:
                return False
            try:
                self._return_to_editing()
            except SessionError as exc:
                self._show_fsd_error(str(exc))
                return False
        return self.session.state in EDITABLE_STATES

    def _show_fsd_error(self, text):
        self._fsd_action_error = (self.session.state, text)
        self._refresh_status()
        self.fsd.drive_bar.refresh(force=True)

    def _queue_selection(self, target):
        # Giữ tên bài hoặc kích thước ô tương đối, không giữ tọa độ của bản đồ cũ.
        self._queued_straight = None
        self._pending_case = (target, self._pi_stream)
        self._straight_trial = self._fsd_action_error = self.fsd.drive_bar._notice = None
        self._sync_fsd_controls()
        self.fsd.drive_bar.refresh(force=True)
        return True

    @property
    def c1_wait_status(self):
        """Cả hai màn hình FSD dùng cùng tiến độ thu vòng quét và lý do chưa dựng được bản đồ."""
        if not self._c1_fresh:
            return "Chờ LiDAR C1"
        return self._capture_problem or "C1 · Giữ xe đứng yên"

    def _finish_calibration(self, path, message):
        # Bỏ thông báo trả về muộn nếu người dùng đã đổi bản đồ hoặc đích.
        if path is self.session.trajectory and self.session.state == SessionState.COMPLETED:
            # Chỉ bỏ tên nhật ký, giữ kết quả đo lái hoặc nguyên nhân chưa lưu.
            notice, _, tail = message.rpartition(" · ")
            self._calibration_notice = (path, notice if notice and tail.endswith(".json") else message)
            self._sync_fsd_controls()
            self.fsd.drive_bar.refresh(force=True)

    def fsd_notice(self):
        if self._replan is not None:
            return "Xe đã dừng · Đang quét lại để giữ đích cũ"
        if (self._replanned_version == self.session.plan_version and self.session.state == SessionState.READY
                and not self._fsd_action_error and self._c1_fresh and self.tracking.source
                and self.tracking.source.available and not self.tracking.source.start_problems()[0]):
            return "Đã lập lại đường · Bấm Đi bám đường để chạy"
        conn = self._shared_car_connection
        if conn and conn.mode == "pi" and not conn.connected:
            error = getattr(conn, "last_error", "")
            if error or getattr(conn, "lost", False):
                return "Kiểm kết nối Pi · " + (error or "Mất kết nối")
        if self._capture_context is not None and not self._c1_fresh:
            return "Đang chờ C1 trực tiếp"
        if self.session.state == SessionState.READY and self.real_requested():
            if self.tracking.source is not None:
                issues = self.tracking.source.start_problems()[0]
                if issues:
                    return "Chờ C1 · " + issues[0]
        if self._fsd_action_error and self._fsd_action_error[0] == self.session.state:
            return self._fsd_action_error[1]
        if self._survey is not None:
            return "Giữ xe đứng yên · Đang thu thêm góc C1"
        if self.session.route_intent == "drive_calibration":
            if self.session.state == SessionState.READY:
                first = self.session.trajectory.points[0].direction
                course = "Lùi chữ S rồi tiến" if first < 0 else "Tiến chữ S rồi lùi"
                return f"Hiệu chuẩn · {course} · 1 lần đổi chiều"
            if self.session.state == SessionState.COMPLETED and self._calibration_notice:
                path, notice = self._calibration_notice
                if path is self.session.trajectory:
                    return notice
        if self._queued_straight:
            direction = "lùi" if self._queued_straight[1] else "tiến"
            return f"Chờ bản đồ C1 mới để lập đường {direction} 50 cm"
        if self.session.state == SessionState.READY and self._active_trial():
            if self._trial_problem():
                return self._trial_problem()
            direction = "Lùi" if self._straight_trial[1] else "Tiến"
            mode = "Xe thật" if self.real_requested() else "Xe ảo"
            return f"{mode} · {direction} thẳng 50 cm · 0 lần đổi chiều"
        if self._pending_case:
            target = self._pending_case[0]
            label = self._case_entries[target].title if isinstance(target, str) else target.label
            return f"{label} · Chờ bản đồ C1 mới"
        return ""

    def select_c1_case(self, key):
        if key == "c1_add_view":
            return self._add_c1_view()
        entry = self._test_case(key)
        bridge = self.fsd.drive_bar.bridge
        if entry is None or not self._prepare_selection():
            return False
        real = self.slot_picker.active_real_map()
        if real is None and self.session.state == SessionState.EDITING:
            return self._queue_selection(key)
        self._pending_case = None
        if not bridge.service.select_c1_case(entry, real):
            return False
        self._straight_trial = None
        self._fsd_action_error = None
        self.fsd.drive_bar._notice = None
        self._sync_path_items()
        self._refresh_all()
        self.fsd.drive_bar.refresh(force=True)
        return True

    def _fsd_command(self,name):
        bridge=self.fsd.drive_bar.bridge
        self._fsd_action_error=None
        try:
            if bridge is not None:
                if name=="run" and (getattr(self,"_displayed_route",None) is None
                                    or self._displayed_route!=bridge.service.route_token()):
                    raise SessionError("Đường đã thay đổi, kiểm tra lại trước khi chạy")
                getattr(bridge,name)()
        except SessionError as exc:
            self._fsd_action_error=(self.session.state,str(exc))
        self._refresh_status();self.fsd.drive_bar.refresh(force=True)

    def _plan_from_fsd(self):
        if self.session.state not in AFTER_RUN_STATES:
            self._fsd_command("plan")
            return
        if self._pi_stream is not None and self.session.drive_mode == DriveMode.VEHICLE_IO:
            # Hộp có thể đã đổi chỗ sau khi dừng. Chỉ nút Đích mới và
            # Ctrl+R bỏ lô đang tích lũy, luồng lập lại đường giữ lô đã kiểm.
            self.reset_trial_map()
        elif self._prepare_selection():
            self._fsd_action_error = None
        self._sync_fsd_controls()
        self.fsd.drive_bar.refresh(force=True)

    def _return_to_editing(self):
        self._replan = None
        was_real = self.session.drive_mode == DriveMode.VEHICLE_IO
        super()._return_to_editing()
        if was_real and self.session.state in EDITABLE_STATES:
            self.session.set_vehicle_link(None)
            self.tracking.close()
            self.slot_picker.real_map = None
            self._survey = self._capture_context = self._capture_end_t = None
            self._fsd_manual_goal = self._straight_trial = self._fsd_action_error = None
            self._pending_case = None
            self._sync_path_items()
        if self.slot_picker.active_real_map() is None:
            self._auto_map_attempted=False
            self._auto_map_retry_at=float('-inf')

    def _sync_fsd_controls(self, snap=None):
        if not self._fsd_ui_ready:return
        for w in (self.action_dock,self.map_tools,self.hero,self.steps,self.instrument,self.object_editor,
                  self.lbl_report,self.scene_context,self.combo_case):w.hide()
        bridge=self.fsd.drive_bar.bridge
        if snap is None and bridge is not None:
            snap = bridge.snapshot()
        again = self.session.state in AFTER_RUN_STATES
        self.header.hide()
        self.maneuver_area_item.hide()
        self.plan_action.setText("Đích mới" if again else "Lập đường")
        self.plan_action.setEnabled(bool(snap and (snap.can_plan or again and snap.can_find)))
        stale = self._capture_context is not None and not self._c1_fresh
        self._displayed_route=(bridge.service.route_token()
                               if bridge and snap and snap.can_run and snap.path and not stale else None)
        self.follow_action.setEnabled(self._displayed_route is not None)
        self.stop_action.setVisible(bool(snap and snap.can_stop))
        self.stop_action.setEnabled(bool(snap and snap.can_stop))
        theme.set_role(self.follow_action,'primary' if snap and snap.can_run else 'secondary')
        theme.set_role(self.plan_action,'secondary' if snap and snap.can_run else 'primary')
        message = self.fsd_notice() or (snap.label if snap is not None else self.c1_wait_status)
        self.fsd_status.setText(message.replace('Tính đường','Lập đường'))
        self.fsd_status.setToolTip(message + "\nCtrl+F7 hiệu chuẩn xe · Ctrl+R quét lại C1 · Nhấp phải để chọn bài.")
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
        # Không dựng hàng nghìn mặt xe ở nhịp đầu tiên đèn đổi trạng thái.
        prepare_drive_art(self.session.cfg)
        if self._map_layer is not None:
            original=self._map_layer
            self._map_layer=FsdMapObstacleLayer(original)
            self.scene.removeItem(original);self.scene.addItem(self._map_layer)
        for item in self.scene.items():
            if isinstance(item, QGraphicsRectItem) and item.zValue() in (-3, -1):
                item.hide()
        self.view.setBackgroundBrush(QColor(FLOOR))
        self._live_points = QGraphicsPathItem()
        self._live_points.setZValue(2.5)
        self._live_points.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        pen = QPen(QColor("#ffe0a3"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        pen.setCosmetic(True)
        self._live_points.setPen(pen)
        self.scene.addItem(self._live_points)
        for index, line in enumerate(self._grid_items):
            line.setVisible(index % 5 == 0)
            pen = line.pen()
            pen.setColor(QColor(100, 143, 172, 40))
            line.setPen(pen)
        self.view.fit_scene()
        previous = self.goal_item
        self.scene.removeItem(previous)
        self.goal_item = _TargetCarItem(self)
        self.goal_item.set_pose(self.session.scenario.goal.pose)
        self.scene.addItem(self.goal_item)
        self._refresh_goal_target()
        if hasattr(self.start_item,'_label'):
            self.start_item._label.hide()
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

    def _display_goal_pose(self, snap=None):
        """Read the same display-only draft as 3D, without changing Session."""
        bridge = self.fsd.drive_bar.bridge
        if bridge is not None:
            if snap is None:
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

    def _refresh_goal_target(self, snap=None):
        if not hasattr(self, "goal_item"):
            return
        mapped = self.slot_picker.active_real_map() is not None
        if snap is None and self.fsd.drive_bar.bridge is not None:
            snap = self.fsd.drive_bar.bridge.snapshot()
        editable = bool(snap and snap.can_edit)
        if self.start_item._editable:
            self.start_item.set_editable(False)
        self.start_item.setFlag(self.start_item.GraphicsItemFlag.ItemIsSelectable, False)
        self.start_item.setToolTip("Xe tham chiếu của bản đồ C1 · không kéo hoặc xoay")
        target = self.goal_item
        if isinstance(target, _TargetCarItem):
            if target.gesture is not None and not target.gesture_allowed():
                target.cancel_gesture()
            if target.gesture is None:
                target.set_pose(self._display_goal_pose(snap))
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

    def stop(self):
        if self._control_loop is not None:
            self._control_loop.request_stop()
            return
        super().stop()

    def finish_control(self):
        """Chờ chủ cổng gửi STOP/DISARM rồi mới cho Qt đóng hoặc trả cổng."""
        loop = self._control_loop
        if loop is None:
            return
        try:
            loop.finish()
        finally:
            self._control_loop = self._control_frame = None
            self._release_shared_link()

    def _on_tick(self):
        if (self.session.state == SessionState.RUNNING and self.session.drive_mode == DriveMode.VEHICLE_IO
                and not self.isVisible() and not self.fsd.isVisible()):
            self.stop()
        loop = self._control_loop
        if loop is not None:
            loop.pulse()
            frame = loop.frame
            if not loop.running:
                self.finish_control()
                self._clock.restart()
                self._draw_advance(loop.frame)
                self._poll_state_change()
            elif self.session.simulating:
                # Chỉ vẽ tư thế mới. Không tính lại quyền nút, nhãn và dữ liệu
                # xuất tệp mỗi nhịp. Vẫn cập nhật ngay khi đổi trạng thái.
                self._poll_state_change()
                now = self.fsd.clock()
                if frame is not None and frame is not self._control_frame and now >= self._next_motion_at:
                    self._control_frame = frame
                    self._next_motion_at = now + 1./30
                    self._draw_advance(frame, motion_only=True)
            return
        super()._on_tick()
        # Chỉ dùng chung trong một lần vẽ. Các thao tác đặt đích, START
        # và dừng vẫn luôn đọc trạng thái mới ngay tại thời điểm bấm.
        bridge = self.fsd.drive_bar.bridge
        snap = bridge.snapshot() if bridge is not None else None
        self._refresh_goal_target(snap)
        self._sync_fsd_controls(snap)

    def _refresh_status(self):
        super()._refresh_status()
        if not hasattr(self,"live_scan"):
            return
        mapped = self.slot_picker.active_real_map() is not None
        stale = self._capture_context is not None and not self._c1_fresh
        self.live_scan.setVisible(not mapped or stale)
        self.view.setVisible(mapped and not stale)
        # Finding a map must remain reachable while waiting for the first snapshot.
        self.find_slots_action.setVisible(self.session.state in EDITABLE_STATES)
        if not mapped:
            self.phase_hint.setText("Giữ xe đứng yên")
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
        self._refresh_goal_target(snap)
        if mapped and snap is not None and snap.can_edit:
            self.phase_hint.clear()
        if self.session.state == SessionState.EDITING:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_plan)
        elif self.session.state == SessionState.READY:
            self.primary_action.setEnabled(mapped and snap is not None and snap.can_run)
        self._sync_fsd_controls(snap)

    def _draw_live_returns(self, scan):
        """Chỉ thêm phản hồi hiện tại khi đã định vị được xe trên bản đồ đang hiển thị."""
        path = QPainterPath()
        source = self.tracking.source
        evidence = self.fsd.schematic.evidence
        if (scan is not None and source is not None and source.available
                and evidence is not None and scan is self.fsd._last_scan and self._c1_fresh):
            pose = source.status().vehicle_pose
            if pose is not None:
                for x, y in evidence.points:
                    point = QPointF(*pose.to_world(x, y))
                    path.moveTo(point)
                    path.lineTo(point + QPointF(.0001, 0))
        self._live_points.setPath(path)

    def _mapping_scans(self):
        """Tận dụng cửa sổ C1 còn trống trước khi tự chốt bản đồ xe thật."""
        scans, problem = self.fsd.live_scans()
        if problem or not scans or not callable(self._subscribe):
            self._capture_ready_at = None
            return scans, problem
        # Chốt ngay ở ngưỡng tối thiểu từng để lại ô chưa quét ở góc
        # xe đích. Dùng thêm tối đa 2,5 s, không chờ vô hạn khi Wi-Fi
        # chậm. Không tích lũy qua thay đổi nguồn hoặc chuyển động xe.
        now = self.fsd.clock()
        if self._capture_ready_at is None:
            self._capture_ready_at = now
        span = scans[-1].stamp.t - scans[0].stamp.t
        if span < 5.4 and now-self._capture_ready_at < 2.5:
            return [], f"C1 · Đang bổ sung bản đồ ({len(scans)} vòng)"
        return scans, None

    def _check_replan(self):
        """Chỉ khởi tạo tác vụ bản đồ và lập đường, không gọi run hay ARM."""
        ticket = self._replan
        if ticket is None:
            return
        conn = self._shared_car_connection
        # Chờ bo giảm ga về 0 và trả quyền cổng sau DISARM. Không mở
        # cổng hoặc gửi lệnh trong giai đoạn đợi xác nhận trung tính.
        if (self._c1_fresh and conn is not None and id(conn.io) == ticket.board_id
                and 0 <= conn.io.now() - ticket.stop_t < .3
                and self.session.state == SessionState.STOPPED and not conn.driving_allowed):
            return
        if (not self._c1_fresh or not ticket.connected(conn, self._live_context())
                or self._pending_case or self._queued_straight or self._shutdown):
            self._replan = None
            return
        bar = self.fsd.drive_bar
        if self._replan_capture is None:
            if self.session.state != SessionState.STOPPED or self.tracking.source is None:
                self._replan = None
                return
            source = self.tracking.source
            scans, problem = self._mapping_scans()
            if self.slot_picker.busy or problem or not scans or not source.available or bar.bridge is None:
                return
            updated = ticket.at_capture(source.latest(), conn.io.now(), source.config.max_pose_age_s)
            self._replan = None
            # Sau khi lùi rồi tiến, chính xe có thể che một phần ô đích.
            # Giữ một góc trước khi chạy qua bước trả giao diện về chỉnh sửa.
            real = self.tracking.map
            if (updated is not None and real is not None and real.sources
                    and self.tracking.context == self._survey_frame_context == updated.context
                    and self._capture_end_t is not None and scans[0].stamp.t > self._capture_end_t):
                self._replan_view = (updated.context, self._survey_frame, real.sources[0])
            try:
                if (updated is not None and bar.bridge.find_slots(scans, bar.record_root)
                        and self._capture_end_t is not None):
                    self._replan = updated
                    self._replan_capture = self._capture_end_t
            except (OSError, ValueError, RuntimeError) as exc:
                self._show_fsd_error(f"Không thể lập lại đường · {exc}")
            finally:
                self._replan_view = None
            return
        if self.slot_picker.busy:
            return
        # Dùng đúng lô quét được chốt sau DISARM. Không ghi đè thao tác người dùng.
        real = self.slot_picker.active_real_map()
        if (not real or self.tracking.map is not real or self._capture_end_t != self._replan_capture
                or self.session.state != SessionState.EDITING or bar.bridge is None
                or bar.bridge.snapshot().goal_source is not None):
            self._replan = None
            return
        if not self._can_edit_goal():
            return
        self._replan = None
        goal, slot = ticket.translated(self.session.scenario.start)
        if self._commit_goal_pose(goal.pose):
            self.session.set_case_requirements(ticket.intent, goal, slot)
            self._plan_from_fsd()
            self._replanned_version = self.session.plan_version

    def receive_scan(self, scan, *, fresh, allow_auto_map=False, draw=True):
        source_key = self.mapping_source_key()
        if source_key != self._auto_map_source_key:
            # Nguồn mới được gom đủ vòng rồi thử lại; không lặp yêu cầu theo từng khung ảnh/quét.
            self._auto_map_source_key = source_key
            self._capture_ready_at = None
            self._capture_end_t = None
            self._auto_map_attempted = False
            self._auto_map_retry_at = float('-inf')
        self._c1_fresh = bool(fresh and scan is not None and scan.stamp.valid and scan.stamp.source_id == "pi_lidar")
        self._c1_source = scan.stamp.source_id if self._c1_fresh else ""
        if (self._c1_fresh and self._fsd_action_error and not self.sync_flash.lit()
                and self._fsd_action_error[1] in ("Chờ C1 trực tiếp", "Đang đồng bộ bản đồ C1")):
            self._fsd_action_error = None
        shown = scan if self._c1_fresh else None
        self.tracking.feed(shown, self._pi_host, self._live_context())
        if self._replan is not None and (allow_auto_map or not self._c1_fresh):
            self._check_replan()
        if (self.tracking.error and self.tracking.source is None and self._pi_stream is not None
                and self._c1_fresh and self.session.state in EDITABLE_STATES
                and self.tracking.disconnected):
            # Giữ ảnh cuối khi ngắt; khi có nguồn mới, không tái dùng đích/đường của bản đồ cũ.
            self.session.set_goal_pose(self.session.scenario.start)
            self.slot_picker.drop()
            self.slot_picker.real_map = None
            self._fsd_manual_goal = None
            self._straight_trial = None
            self._fsd_action_error = None
            self._auto_map_attempted = False
            self._capture_context = None
            self._capture_end_t = None
            self.tracking.error = ""
            self._sync_path_items()
        if not draw:
            return
        self.live_scan.set_geometry(self.session.cfg, self.fsd.mount_xy, self.fsd.mount_yaw)
        if shown is not self._received_scan:
            self._received_scan = shown
            if self.slot_picker.active_real_map() is None or shown is None:
                self.live_scan.set_scan(shown,stale=not self._c1_fresh)
            elif self.isVisible():
                self._draw_live_returns(shown)
        if self.slot_picker.active_real_map() is None:
            scans, self._capture_problem = self._mapping_scans()
            if self._auto_map_attempted and self.slot_picker.map_error and not self.slot_picker.busy:
                # Mỗi lượt lỗi chỉ thử lại khi toàn bộ cửa sổ đã được thay bằng mẫu mới, đứng yên.
                if (not self._capture_problem and scans and self._capture_end_t is not None
                        and scans[0].stamp.t > self._capture_end_t):
                    self._auto_map_attempted = False
                elif not self._capture_problem:
                    self._capture_problem = self.slot_picker.map_error + " · Đang chờ lô C1 mới."
        if (allow_auto_map and self._c1_fresh and self._c1_source == "pi_lidar" and not self._auto_map_attempted
                and self.slot_picker.active_real_map() is None and not self.slot_picker.busy
                and self.session.state == SessionState.EDITING and self.fsd.clock() >= self._auto_map_retry_at):
            if self._capture_problem is None:
                self._auto_map_retry_at = self.fsd.clock() + 1.0
                self._auto_map_attempted = bool(self.fsd.drive_bar.find_live())
        key=(self._c1_fresh,self._c1_source,id(self.slot_picker.active_real_map()),self.slot_picker.busy,self.session.state,
             self._capture_problem)
        if self._queued_straight is not None:
            context, reverse = self._queued_straight
            if context != self._live_context() or self.session.state != SessionState.EDITING:
                self._queued_straight = None
            elif self._c1_fresh and self.slot_picker.active_real_map() is not None and not self.slot_picker.busy:
                self._queued_straight = None
                snap = self.fsd.drive_bar.bridge.snapshot()
                if snap.can_edit and snap.goal_source is None:
                    self.plan_straight(reverse=reverse)
        if self._pending_case is not None:
            case, stream = self._pending_case
            if stream is not None and stream != self._pi_stream:
                self._pending_case = None
            elif self._c1_fresh and self.slot_picker.active_real_map() is not None and not self.slot_picker.busy:
                self._pending_case = None
                snap = self.fsd.drive_bar.bridge.snapshot()
                if snap.can_edit and snap.goal_source is None and self.session.state == SessionState.EDITING:
                    if isinstance(case, str):
                        self.select_c1_case(case)
                    else:
                        self.place_demo_goal(case)
        if key != self._display_key:
            self._display_key=key
            self._refresh_status()

    def _arrange_cockpit(self,width,height):
        super()._arrange_cockpit(width,height)
        if hasattr(self,"live_scan"):
            self.live_scan.setGeometry(self.stage.rect())
            self.live_scan.lower()
        if not self._fsd_ui_ready:return
        margin = 14
        stacked = width < 520
        if stacked != self._fsd_stacked:
            layout = self._fsd_action_layout
            for widget in (self.plan_action, self.follow_action, self.fsd_status, self.mode_badge,
                           self.stop_action):
                layout.removeWidget(widget)
            if stacked:
                for row, button in enumerate((self.plan_action, self.follow_action, self.stop_action)):
                    layout.addWidget(button, row, 0, 1, 2)
            else:
                for col, button in enumerate((self.plan_action, self.follow_action, self.stop_action)):
                    layout.addWidget(button, 0, col)
            layout.addWidget(self.fsd_status, 3 if stacked else 1, 0, 1, 2 if stacked else 3)
            self._fsd_stacked = stacked
        self.mode_badge.hide()
        self.fsd_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dock_height = 182 if stacked else 90
        dock_width = min(580, max(1, width - 2 * margin))
        self.fsd_actions.setGeometry((width-dock_width)//2, max(0,height-dock_height-margin), dock_width, dock_height)
        self.view.safe_insets = (18,18,18,dock_height+2*margin)
        self.view.reframe()
        self.action_dock.hide()
        self.map_tools.hide()
        self.header.hide()
        self.fsd_actions.raise_()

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
        # Giữ nguyên bảng bất biến từ lúc tính bán kính đến lúc bám đường.
        # Tệp vừa ghi xong trong lúc tính đường sẽ dùng cho lần lập kế tiếp.
        conn = self._shared_car_connection
        key = (self._drive_profile_key(conn) if conn is not None and conn.connected
               and conn.mode == "pi" else None)
        profile = self._measured_profile(key)
        # FSD 2D và 3D dùng cùng phiên. Tác vụ nền chỉ giữ tín hiệu
        # của đúng nguồn đang định vị tại thời điểm lập đường.
        self.session.planning_priority_idle = getattr(self.tracking.source, "localization_idle", None)
        params = self.session.planner_params
        if hasattr(params, "c1_latency_s"):
            config = getattr(self.tracking.source, "config", None)
            params.c1_latency_s = getattr(config, "max_pose_age_s", None)
        if hasattr(params, "steering_gain"):
            params.steering_gain = getattr(profile, "steering_gain", None)
        if hasattr(params, "min_planning_radius_m"):
            from autopark.storage.drive_profile import planning_radius
            from autopark.planning.trajectory import reverse_left_approach
            scenario = self.session.scenario
            intent = self.session.route_intent
            left = bool(scenario and scenario.goal and reverse_left_approach(
                scenario.start, scenario.goal.pose, intent))
            params.min_planning_radius_m = (planning_radius(key, reverse_left=left)
                                            if params.steering_gain is None and intent != "drive_calibration" else None)
        before = self.session.plan_version
        result = super().plan(*args, **kwargs)
        if self.session.plan_version != before:
            self._profile_plan = (self.session.plan_version, key, profile)
        return result

    def use_real_lidar_map(self, real, scenario):
        if self._capture_context is not None and self._capture_context != self._live_context():
            self.statusBar().showMessage("Luồng Pi đã đổi trong lúc dựng bản đồ. Đang chờ lô C1 mới.", 10000)
            return False
        if not super().use_real_lidar_map(real, scenario):
            return False
        self._survey = None
        self.tracking.capture(real, self.session.cfg, self._pi_host, self._capture_context, self._subscribe)
        if self.tracking.error:
            self.statusBar().showMessage(self.tracking.error, 10000)
            return False
        return True

    def accept_pi_stream(self, host, stream, subscribe=None):
        """Gắn danh tính luồng thật; tên source_id của bản phát lại không đủ."""
        if (host, stream) != (self._pi_host, self._pi_stream):
            self._replan = self._replan_capture = self._replanned_version = None
            self._queued_straight = None
            self._survey = None
            if self._pending_case:
                target, bound = self._pending_case
                if bound is not None:
                    self._pending_case = None
                    self._show_fsd_error("Đã đổi luồng Pi · chọn lại bài trên bản đồ mới.")
                elif stream is not None:
                    self._pending_case = (target, stream)
        self._pi_host = host
        self._pi_stream = stream
        self._subscribe = subscribe

    def _live_context(self):
        return (self._pi_stream, self.mapping_source_key()) if self._pi_stream else None

    def real_requested(self):
        conn = self._shared_car_connection
        return (self.trial_directory is not None or self._capture_context is not None
                or bool(conn is not None and conn.mode == "pi" and (conn.connected or conn.requested)))

    def place_demo_goal(self, bay):
        """Đặt xe đích giống thao tác kéo. Bản đồ và các vật cản vẫn lấy từ C1."""
        if not self._prepare_selection():
            return False
        if self.slot_picker.active_real_map() is None and self.session.state == SessionState.EDITING:
            return self._queue_selection(bay)
        if not self._can_edit_goal():
            return False
        self._pending_case = None
        applied = self._commit_goal_pose(bay.goal(self.session.scenario.start, self.session.cfg))
        if applied:
            self._straight_trial = None
            self._fsd_action_error = None
            self._sync_fsd_controls()
        return applied

    def plan_calibration(self, *, reverse=False):
        if not self._prepare_selection():
            return False
        self._queued_straight = self._pending_case = self._straight_trial = None
        bridge = self.fsd.drive_bar.bridge
        if (not self._c1_fresh or self.slot_picker.active_real_map() is None
                or not bridge or not bridge.service.plan_calibration(reverse=reverse)):
            self._show_fsd_error("Chờ xe đứng yên và bản đồ C1 mới trước khi lập đường hiệu chuẩn.")
            return False
        self._fsd_action_error = self.fsd.drive_bar._notice = None
        self._refresh_status()
        return True

    def plan_straight(self, *, reverse=False):
        """Phím tắt và menu chỉ đặt đích, lập đường, không phát lệnh cho xe."""
        if not self._prepare_selection():
            return False
        bridge = self.fsd.drive_bar.bridge
        self._fsd_action_error = None
        self._queued_straight = self._pending_case = None
        if (self.session.state == SessionState.EDITING and self._c1_fresh and self._live_context()
                and (self.slot_picker.busy or self.slot_picker.active_real_map() is None)):
            self._queued_straight = (self._live_context(), reverse)
            self._sync_fsd_controls()
            return False
        ok = bridge is not None and bridge.service.plan_straight(reverse=reverse)
        self._straight_trial = (self.session.plan_version, reverse, ok)
        if ok:
            self.fsd.drive_bar._notice = None
            self._refresh_status()
            self.fsd.drive_bar.refresh(force=True)
        else:
            side = "sau đuôi" if reverse else "trước mũi"
            message = f"Chờ bản đồ C1 hoặc kiểm khoảng trống {side} xe, rồi chọn lại bài 50 cm."
            self._fsd_action_error = (self.session.state, message)
            self.fsd.drive_bar._notice = message
            self.fsd.drive_bar.refresh(force=True)
            self._sync_fsd_controls()
        return ok

    def _active_trial(self):
        request = self._straight_trial
        return bool(request and request[0] == self.session.plan_version and request[2])

    def _trial_problem(self):
        request = self._straight_trial
        if request is not None and self.session.plan_version == request[0]:
            if not request[2] or not straight_trial_matches(
                    self.session.scenario.start, self.session.trajectory, request[1]):
                return "Đường chưa khớp bài 50 cm đã chọn. Kiểm khoảng trống rồi lập lại đường."
        return ""

    def _drive_profile_key(self, connection):
        from autopark.storage.drive_profile import vehicle_key
        target = getattr(connection, "target", None)
        firmware = getattr(getattr(connection.io, "hello", None), "firmware_version", None)
        return vehicle_key(self.session.cfg, target, firmware) if target and firmware else None

    def _measured_profile(self, key):
        from autopark.storage.drive_profile import load_profile
        from autopark.storage.vehicle_trial import TRIAL_ROOT
        if not key or self.session.route_intent == "drive_calibration":
            return None
        return load_profile(self.trial_directory if self.trial_directory is not None else TRIAL_ROOT, key)

    def real_run_hint(self, trajectory):
        """Thông tin của đường đã lập, dùng chung cho chú thích hai nút chạy."""
        from autopark.control.lidar_throttle import LidarThrottle
        from autopark.control.drive_math import throttle_step
        planned = self._profile_plan
        measured = bool(planned is not None and planned[0] == self.session.plan_version
                        and planned[2] is not None)
        key = (self.session.plan_version, self.session.route_intent, measured)
        if self._run_hint is not None and self._run_hint[0] is trajectory and self._run_hint[1] == key:
            return self._run_hint[2]
        first = "tiến" if trajectory.points[0].direction == 1 else "lùi"
        source = "bảng đã đo" if measured else "mặc định"
        text = (f"Bấm để chạy xe thật ngay · {first} trước · {trajectory.length:.2f} m · "
                f"{trajectory.n_cusps} lần đổi chiều.\nGa tự động ({source}) · "
                f"Khởi hành tiến ≤{LidarThrottle.FORWARD_START:.0%}, lùi ≤{LidarThrottle.REVERSE_START:.0%} "
                f"· Ga bám đường ≤{LidarThrottle.TRACKING_CAP:.0%} · Nấc 10%.")
        if self.session.route_intent == "drive_calibration":
            text += "\nLùi chữ S, dừng, tiến về." if first == "lùi" else "\nTiến chữ S, dừng, lùi về."
        radius = getattr(self.session.planner_params, "min_planning_radius_m", None)
        if radius and any(abs(p.steer) > 1e-6 for p in trajectory.points):
            text += f" Bán kính lập đường tối thiểu {radius:.2f} m."
        if LidarThrottle.forward_curve_legs(trajectory):
            text += f" Bù khi đang tiến trên cung ≤{LidarThrottle.FORWARD_CURVE_CAP:.0%}."
        if LidarThrottle.reverse_curve_legs(trajectory):
            text += f" Bù khi đang lùi trên cung ≤{throttle_step(LidarThrottle.CURVE_CAP):.0%}."
        self._run_hint = (trajectory, key, text)
        return text

    def run(self):
        real = self.slot_picker.active_real_map()
        if real is None or self.session.state != SessionState.READY:
            return
        problem = self._trial_problem()
        if problem:
            QMessageBox.warning(self, "Chưa chạy xe", problem)
            return
        if not self.real_requested():
            if self.session.drive_mode != DriveMode.SIM:
                self.session.set_vehicle_link(None)
            super().run()
            return
        conn = self._shared_car_connection
        if conn is None or not conn.connected or conn.mode != "pi":
            QMessageBox.warning(self, "Chưa chạy xe", "Mở Kết nối xe và kết nối lại đúng Pi.")
            return
        if self.session.trajectory is None or self.sync_flash.lit() or not self._c1_fresh:
            reason = ("Chưa có đường · bấm Lập đường" if self.session.trajectory is None else
                      "Đang đồng bộ bản đồ C1" if self.sync_flash.lit() else "Chờ C1 trực tiếp")
            self._show_fsd_error(reason)
            return
        # Nạp sẵn hình xe trước khi kiểm START.
        prepare_drive_art(self.session.cfg)
        # Không tự đổi lượt chạy xe ảo thành lượt chạy xe thật khi kết nối vừa đổi.
        context = self._live_context()
        trajectory = self.session.trajectory
        board = conn.io
        try:
            issues = self.tracking.start_issues(conn, real, context, trajectory)
        except (OSError, RuntimeError, ValueError) as exc:
            issues = [str(exc)]
        if issues:
            if self.tracking.source and issues[0] in self.tracking.source.start_problems()[0]:
                # Chỉ hiển thị lỗi còn hiệu lực, không tự START khi C1 ổn định lại.
                self._fsd_action_error = None
                self._sync_fsd_controls()
                self.fsd.drive_bar.refresh(force=True)
                return
            self._show_fsd_error(issues[0])
            QMessageBox.warning(self, "Chưa chạy xe", "Chưa cấp quyền lái:\n• " + "\n• ".join(issues))
            return
        first_leg = "tiến" if trajectory.points[0].direction == 1 else "lùi"
        trial = self._straight_trial
        straight_trial = self._active_trial()
        reverse_trial = straight_trial and trial[1]
        # Chốt đúng bảng đã báo cho người lái trước khi mượn cổng USB.
        # Không đọc tệp đồng bộ đám mây giữa lần kiểm START cuối và lúc chạy.
        from autopark.storage.vehicle_trial import TRIAL_ROOT, save_trial
        intent = self.session.route_intent
        directory = self.trial_directory
        root = directory if directory is not None else TRIAL_ROOT
        key = self._drive_profile_key(conn)
        planned = self._profile_plan
        if planned is not None and planned[0] == self.session.plan_version:
            if planned[1] != key:
                self._show_fsd_error("Đã đổi xe hoặc cấu hình. Hãy lập lại đường.")
                return
            profile = planned[2]
        else:
            # Đường được tạo ngoài bộ điều khiển giao diện không có bảng đi kèm.
            profile = None
        link = None
        try:
            issues = self.tracking.start_issues(conn, real, context, trajectory)
            if issues or self._trial_problem():
                QMessageBox.warning(self, "Chưa chạy xe", "\n".join(issues) or self._trial_problem())
                return
            # Kiểm lại ngay trước khi mượn cổng. Không giữ lệnh chạy
            # sang phiên kết nối, đường hoặc đích mới.
            if (conn is not self._shared_car_connection or not conn.connected or conn.mode != "pi"
                    or context != self._live_context() or real is not self.slot_picker.active_real_map()
                    or board is not conn.io or trajectory is not self.session.trajectory
                    or intent != self.session.route_intent or key != self._drive_profile_key(conn)
                    or trial != self._straight_trial or straight_trial != self._active_trial()
                    or self.session.state != SessionState.READY or not self._c1_fresh):
                self._show_fsd_error("Nguồn xe hoặc đường đã thay đổi, hãy lập lại đường.")
                return
            link = self.tracking.borrow(conn, self, real, context)
            bridge = self.fsd.drive_bar.bridge
            # Giữ đúng bài lúc bấm chạy. Kéo xe đích bằng tay luôn là đỗ thường.
            link.reverse_trial = reverse_trial
            from autopark.storage.drive_profile import forward_gains, reverse_gains
            link.drive_profile = profile
            link.reverse_gains = reverse_gains(key) if profile is None else None
            link.forward_gains = forward_gains(key) if profile is None else None
            link.parking_demo = not straight_trial
            goal, sources = self.session.scenario.goal, tuple(real.sources)
            start, slot = self.session.scenario.start, self.session.goal_slot
            case_key = bridge.service.case_key if bridge else None
            mode = bridge.snapshot().mode if bridge else None

            already_replanned = self._replanned_version == self.session.plan_version
            radius = getattr(self.session.planner_params, "min_planning_radius_m", None)

            def saved(message):
                self.trial_saved.emit(message)
                if intent == "drive_calibration":
                    self.calibration_saved.emit(trajectory, message)

            def finished(result, commands, events):
                self._capture_ready_at = None
                self.fsd.begin_stationary_capture()
                self._replan = self._replan_capture = None
                report = self.session.report
                if (intent != "drive_calibration" and not already_replanned and report is not None
                        and self.session.state == SessionState.STOPPED):
                    self._replan = ReplanTicket.from_stop(
                        result, events, context, board, start, report.final_state, goal, slot, intent,
                        straight=straight_trial)
                result["replanned"] = already_replanned
                if directory is not None or result["esp32_via_pi"]:
                    if intent == "drive_calibration" and trajectory is self.session.trajectory:
                        self._calibration_notice = (trajectory, "Đang lưu kết quả hiệu chuẩn")
                    end = None
                    if report is not None and result["outcome"] == self.session.state.value:
                        end = {
                            "pose": report.final_state.pose.to_dict(),
                            "position_error_m": report.position_error,
                            "heading_error_deg": math.degrees(report.heading_error),
                            "state_source": report.final_state.source_id,
                            "within_goal_and_stopped": report.completed,
                        }
                    save_trial(root, goal, dict(
                        result, vehicle_key=key, case_key=case_key, parking_mode=mode, straight_50cm=straight_trial,
                        start_pose=start.to_dict(), goal_slot=slot.to_dict() if slot is not None else None,
                        map_sources=sources, first_leg=first_leg, final_estimate=end,
                        min_planning_radius_m=radius,
                        parking_assist=link.demo_assist_active, trajectory_m=trajectory.length,
                    ), commands, events, saved)

            link.on_trial_end = finished
            self.session.set_vehicle_link(link)
            self._start_selected_run()
            if self.session.state == SessionState.RUNNING and link.needs_control_loop:
                loop = FsdControlLoop(self.session)
                self._next_motion_at = 0.
                self._timer.setTimerType(Qt.TimerType.PreciseTimer)
                loop.start()
                self._control_loop = loop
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
        context = self._live_context()
        odometry = self.fsd.capture_odometry(scans)
        if odometry is not None and context is not None:
            if context != self._survey_frame_context:
                self._survey_frame_context = context
                self._survey_frame = uuid4().hex
            capture = save_live_recording(scans, root, survey=dict(frame=self._survey_frame, sensor_pose=odometry))
        else:
            capture = save_live_recording(scans, root)
        paths = [capture]
        if self._survey is not None:
            context, previous = self._survey
            if context == self._live_context():
                paths.extend(previous)
        elif self._replan_view is not None and odometry is not None:
            previous_context, frame, previous = self._replan_view
            if context is not None and context == previous_context and frame and frame == self._survey_frame:
                paths.append(previous)
        accepted = super().load_lidar_recordings(paths)
        if accepted:
            # Nếu các góc không khớp, luồng thử lại chỉ chốt từ một lô C1 mới.
            self._survey = None
            self._capture_context = self._live_context()
            self._capture_end_t = scans[-1].stamp.t
        return accepted

    def _on_case_activated(self, index):
        return

    def closeEvent(self,event):
        if not self._shutdown:
            self._shutdown = True
            self.finish_control()
            self.tracking.close()
            super().closeEvent(event)
        else:event.accept()
