"""Shell parking page: an independent simulation, with no hardware routing."""
from PySide6.QtCore import QSignalBlocker
from autopark.application.session import Session
from autopark.application.vehicle_link import DriveMode
from autopark.storage.scenario_store import load_scenario, load_vehicle_config
from autopark.ui.main_window import MainWindow


class SimulationParkingWindow(MainWindow):
    def __init__(self, session, scenario_path=None):
        super().__init__(session, scenario_path)
        self.view.fit_padding = .88
        self.view.fit_scene()
        with QSignalBlocker(self.combo_drive):
            self.combo_drive.clear()
            self.combo_drive.addItem("Chỉ mô phỏng", DriveMode.SIM.value)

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
