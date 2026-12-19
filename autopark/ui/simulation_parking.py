"""Shell parking page: an independent simulation, with no hardware routing."""
import math

from PySide6.QtCore import QEvent, QSignalBlocker, Qt
from PySide6.QtWidgets import QBoxLayout, QLabel, QSizePolicy

from autopark.application.session import EDITABLE_STATES, Session, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.storage.scenario_store import load_scenario, load_vehicle_config
from autopark.ui import theme
from autopark.ui.main_window import MainWindow
from autopark.ui.planning_explainer import PlanningExplainerPanel
from autopark.ui.slot_picker import MODE_LABEL


class SimulationParkingWindow(MainWindow):
    def __init__(self, session, scenario_path=None):
        super().__init__(session, scenario_path)
        self.view.viewport().installEventFilter(self)
        self.view.setToolTip("Giữ chuột phải hoặc chuột giữa để kéo sa bàn")
        self.btn_fit.clicked.disconnect(self.view.toggle_framing)
        self.btn_fit.clicked.connect(self.view.fit_scene)
        self.btn_fit.setToolTip("Đưa sa bàn về giữa khung")
        self.btn_fit.setAccessibleName("Đưa sa bàn về giữa khung")
        self._compact_controls()
        self.algorithm_panel = PlanningExplainerPanel(self.stage)
        self.algorithm_panel.refresh(self.session)
        self._arrange_cockpit(self.stage.width(), self.stage.height())
        self.view.fit_padding = .96
        self.view.fit_scene()
        with QSignalBlocker(self.combo_drive):
            self.combo_drive.clear()
            self.combo_drive.addItem("Chỉ mô phỏng", DriveMode.SIM.value)

    def _compact_controls(self):
        self.header.findChild(QLabel, "wordmark").hide()
        self.combo_case.setMinimumWidth(180)
        self.header.layout().setSpacing(8)
        for button in (self.btn_grid, self.btn_fit):
            self.header.layout().addWidget(button)
        self.map_tools.layout().setDirection(QBoxLayout.Direction.LeftToRight)
        self.map_tools.layout().setSpacing(8)
        self.mode_badge.setStyleSheet(f"color:{theme.TEXT_DIM};font-size:14px;padding:0 6px;")

        self.object_editor.findChild(QLabel, "hint").hide()
        self.lbl_selected_object.hide()
        self.object_details.setText("Vị trí và kích thước")
        for widget in (self.lbl_plan, self.lbl_report, self.instrument):
            widget.hide()
        self.lbl_step.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_step.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.action_dock.layout().setContentsMargins(18, 9, 18, 9)
        self.action_dock.layout().setSpacing(5)
        self.primary_action.setMinimumWidth(174)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(self._show_notice)

    def show_guidance(self, message, timeout=0):
        # Trạng thái thường đã có ngay trên nút và thanh dưới. Chỉ dành dòng riêng cho thông báo.
        self.statusBar().clearMessage()

    def _show_notice(self, message):
        self.statusBar().setVisible(bool(message))

    def _case_groups(self):
        from autopark.ui.scenario_catalog import parking_groups
        return parking_groups()

    def eventFilter(self, watched, event):
        # Chỉ chặn zoom bằng con lăn ở sa bàn Đỗ xe; các trang FSD dùng view riêng.
        if watched is self.view.viewport() and event.type() == QEvent.Type.Wheel:
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _arrange_cockpit(self, width, height):
        super()._arrange_cockpit(width, height)
        # Lớp cha gọi hàm này ngay khi dựng cửa sổ, trước khi có cột thuật toán.
        if not hasattr(self, "algorithm_panel"):
            return
        panel_width = min(316, max(280, round(width * .23)))
        panel_x = width - panel_width - 16
        map_width = max(1, panel_x - 12)
        dock_y = height - 92
        self.action_dock.setGeometry(16, dock_y, width - 32, 78)
        self.view.setGeometry(0, 0, map_width, height)
        self.header.setGeometry(4, 12, max(1, map_width - 20), 44)
        self.drawer.setGeometry(max(10, map_width - 362), 64, 346, max(1, dock_y - 76))
        self.view.safe_insets = (12, 60, 374 if self.drawer.isVisible() else 12, 98)
        self.view.reframe()
        panel_height = min(294, max(1, dock_y - 152))
        self.algorithm_panel.setGeometry(panel_x, 14, panel_width, panel_height)
        self.object_editor.setGeometry(panel_x, panel_height + 26, panel_width, 100)
        self.map_tools.setGeometry(panel_x, dock_y - 60, panel_width, 46)
        self.algorithm_panel.raise_()

    def _refresh_export_buttons(self):
        super()._refresh_export_buttons()
        if not self.btn_save_run.isEnabled():
            self.btn_save_run.hide()

    def _after_plan(self, result):
        # Cảnh báo và kết quả nằm ở thanh dưới, không lặp lại thông báo kỹ thuật.
        self._refresh_mode_widgets()
        self._refresh_status()

    def _dock_message(self, text, tip="", color=theme.TEXT):
        style = f"font-size:15px;font-weight:600;color:{color};"
        if self.lbl_step.styleSheet() != style:
            self.lbl_step.setStyleSheet(style)
        self.lbl_step.setText(text)
        self.lbl_step.setToolTip(tip)

    def _refresh_status(self):
        # Tab mô phỏng chỉ dùng một dòng trạng thái. Dùng lại tiến độ và số đo của lớp cha.
        s, st = self.session, self.session.state
        self.object_editor.setVisible(st in EDITABLE_STATES and self._selected_obstacle() is not None)
        self.bar.setVisible(st in (SessionState.PLANNING, SessionState.PREPARING_PREVIEW,
                                   SessionState.PREVIEW, SessionState.RUNNING, SessionState.STOPPING))
        if st == SessionState.EDITING:
            self._show_destination()
        elif st == SessionState.READY and s.trajectory is not None:
            check = s.cusp_check()
            if check.refused:
                self._dock_message(f"Vượt giới hạn {check.max_cusps} lần đổi chiều", check.describe(), theme.DANGER)
            elif check.warned:
                self._dock_message(f"Nhiều lần đổi chiều ({s.trajectory.n_cusps})", check.describe(), theme.WARN)
            else:
                self._dock_message(f"{s.trajectory.length:.2f} m  ·  {s.trajectory.n_cusps} lần đổi chiều",
                                   s.cusp_limit().summary())
        elif st in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT):
            self._show_result(s.report, st.label)
        else:
            super()._refresh_progress()
            if st == SessionState.PREVIEW and s.preview and self._preview_index >= len(s.preview.states) - 1:
                self._show_result(s.preview.report, "Xem trước")
            elif st in (SessionState.RUNNING, SessionState.MANUAL, SessionState.PREVIEW, SessionState.STOPPING):
                self._show_motion()
            else:
                self._dock_message(self.lbl_step.text())
        if hasattr(self, "algorithm_panel"):
            self.algorithm_panel.refresh(s)

    def _show_destination(self):
        s = self.session
        for name, check in (("Đích", s.goal_check()), ("Xe", s.start_check())):
            if check.ok:
                continue
            hit = check.collision
            if hit and hit.out_of_bounds:
                text = f"{name} nằm ngoài sa bàn"
            elif hit and hit.collides:
                text = f"{name} chạm vật cản"
            else:
                text = f"{name} không hợp lệ"
            self._dock_message(text, check.describe(), theme.WARN)
            return
        if s.planning_trace and s.planning_trace[-1].phase == "cancelled":
            self._dock_message("Đã hủy tìm đường")
            return
        if s.plan_result is not None and not s.plan_result.ok:
            text = {"CANCELLED": "Đã hủy tìm đường", "TIMEOUT": "Hết thời gian tìm đường",
                    "TRACKING_FAILED": "Không bám được đường", "MANEUVER_LIMIT": "Vượt giới hạn thao tác",
                    "ERROR": "Lỗi tìm đường"}.get(s.plan_result.status, "Không tìm được đường")
            self._dock_message(text, s.plan_result.message, theme.WARN)
            return
        sc, picker = s.scenario, self.slot_picker
        text = f"Cách đích {sc.start.distance_to(sc.goal.pose):.2f} m"
        if picker.chosen is not None:
            slot = picker.candidates[picker.chosen]
            mode = slot.modes[picker.mode_index]
            if slot.goal_pose(s.cfg, mode, sc.start.yaw) == sc.goal.pose:
                text = f"Ô {picker.chosen + 1}  ·  {MODE_LABEL.get(mode.value, mode.value)}"
        self._dock_message(text, s.cusp_limit().summary())

    def _show_motion(self):
        super()._refresh_instrument()
        meter, st = self.instrument, self.session.state
        label = self.lbl_step.text()
        if st in (SessionState.MANUAL, SessionState.STOPPING) or (st == SessionState.RUNNING
                                                                 and self.session.last_output is None):
            label = st.label
        parts = [label, f"{meter.gear}  {abs(meter.speed):.2f} m/s", f"Lái {meter.steer:+.0f}°"]
        if meter.clearance is not None:
            parts.append(f"Hở {meter.clearance * 100:.1f} cm")
        self._dock_message("   ·   ".join(parts))

    def _show_result(self, report, label):
        if not report:
            self._dock_message(label)
            return
        if report.collided:
            self._dock_message("Va chạm", report.describe(), theme.DANGER)
        elif report.completed:
            goal = self.session.scenario.goal
            ok = report.position_error <= goal.tolerance_xy and abs(report.heading_error) <= goal.tolerance_yaw
            verdict = "Đạt" if ok else "Ngoài dung sai"
            text = (f"{label}  ·  {verdict}  ·  Lệch {report.position_error * 100:.1f} cm"
                    f" / {math.degrees(report.heading_error):+.1f}°")
            self._dock_message(text, report.describe(), theme.OK if ok else theme.WARN)
        else:
            self._dock_message(report.reason or "Chưa hoàn tất", report.describe(), theme.WARN)

    def _on_tick(self):
        super()._on_tick()
        if hasattr(self, "algorithm_panel"):
            self.algorithm_panel.refresh(self.session)

    def _rebuild_scene(self):
        super()._rebuild_scene()
        self.start_item._label.hide()
        self.goal_item._label.hide()
        self.view.fit_scene()

    def _refresh_mode_widgets(self):
        super()._refresh_mode_widgets()
        for item in self._obstacle_items.values():
            # Khi rê chuột, vật cản tự bật lại nhãn mã nội bộ.
            item._label.setOpacity(0)
        for widget in (self.box_board, self.btn_real_map, self.lbl_shared_pi, self.lbl_shared_telemetry):
            widget.hide()
        self.combo_drive.setEnabled(False)

    def set_shared_car_connection(self, connection):
        return  # Simulation never borrows the physical car connection.

    def _set_drive_mode(self, index):
        return

    def _build_link(self, *args, **kwargs):
        return None

    def load_lidar_recordings(self, paths):
        self.statusBar().showMessage("Bản đồ C1 nằm ở Quan sát xe → FSD 2D.", 6000)
        return False

    def use_real_lidar_map(self, real, scenario):
        return False

    def run(self):
        if self.session.drive_mode != DriveMode.SIM or self.session.vehicle_link is not None:
            self.statusBar().showMessage("Trang Đỗ xe chỉ chạy mô phỏng.", 6000)
            return
        super().run()


def build_window(scenario_path):
    scenario = load_scenario(scenario_path)
    return SimulationParkingWindow(Session(scenario, load_vehicle_config(scenario.vehicle_config_path)), scenario_path)
