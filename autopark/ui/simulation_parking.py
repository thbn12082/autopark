"""Shell parking page: an independent simulation, with no hardware routing."""
from PySide6.QtCore import QEvent, QSignalBlocker
from autopark.application.session import Session
from autopark.application.vehicle_link import DriveMode
from autopark.storage.scenario_store import load_scenario, load_vehicle_config
from autopark.ui.main_window import MainWindow
from autopark.ui.planning_explainer import PlanningExplainerPanel


class SimulationParkingWindow(MainWindow):
    def __init__(self, session, scenario_path=None):
        super().__init__(session, scenario_path)
        self.view.viewport().installEventFilter(self)
        self.view.setToolTip("Giữ chuột phải hoặc chuột giữa để kéo sa bàn")
        self.btn_fit.clicked.disconnect(self.view.toggle_framing)
        self.btn_fit.clicked.connect(self.view.fit_scene)
        self.btn_fit.setToolTip("Đưa sa bàn về giữa khung")
        self.btn_fit.setAccessibleName("Đưa sa bàn về giữa khung")
        self.combo_case.setMinimumWidth(180)
        self.algorithm_panel = PlanningExplainerPanel(self.stage)
        self.algorithm_panel.refresh(self.session)
        self._arrange_cockpit(self.stage.width(), self.stage.height())
        self.view.fit_padding = .88
        self.view.fit_scene()
        with QSignalBlocker(self.combo_drive):
            self.combo_drive.clear()
            self.combo_drive.addItem("Chỉ mô phỏng", DriveMode.SIM.value)

    def eventFilter(self, watched, event):
        # Chỉ chặn zoom bằng con lăn ở sa bàn Đỗ xe; các trang FSD dùng view riêng.
        if watched is self.view.viewport() and event.type() == QEvent.Type.Wheel:
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _arrange_cockpit(self, width, height):
        super()._arrange_cockpit(width, height)
        # MainWindow calls this override while building its cockpit. The panel
        # exists only after super().__init__, and only on this simulation page.
        if not hasattr(self, "algorithm_panel"):
            return
        panel_width = min(338, max(282, round(width * .24)))
        panel_x = width - panel_width - 20
        map_width = max(1, panel_x - 12)
        self.algorithm_panel.setGeometry(panel_x, 20, panel_width, max(1, height - 138))
        # A separate viewport, not a HUD over the vehicle/path. Keep the action
        # dock full-width so its existing run/edit/picker buttons still fit.
        self.view.setGeometry(0, 0, map_width, height)
        self.header.setGeometry(34, 20, max(1, map_width - 68), 44)
        self.map_tools.move(map_width - 142, 173)
        self.drawer.move(max(10, map_width - 380), 84)
        self.view.reframe()
        self.algorithm_panel.raise_()

    def _refresh_status(self):
        super()._refresh_status()
        if hasattr(self, "algorithm_panel"):
            self.algorithm_panel.refresh(self.session)

    def _on_tick(self):
        super()._on_tick()
        if hasattr(self, "algorithm_panel"):
            self.algorithm_panel.refresh(self.session)

    def _rebuild_scene(self):
        super()._rebuild_scene()
        self.view.fit_scene()

    def _refresh_mode_widgets(self):
        super()._refresh_mode_widgets()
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
