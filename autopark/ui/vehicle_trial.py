"""Mở trực tiếp FSD dùng chung kết nối với xe, không có thanh công cụ thử nghiệm."""
from PySide6.QtCore import QTimer

from autopark.storage.vehicle_trial import TRIAL_ROOT


LAST_BENCH_HOST = "192.168.1.64"


def prepare_trial_window(window, host=""):
    """Chỉ kết nối và quan sát. Người vận hành xác nhận từng lần START trên FSD."""
    connection = window.services.connection
    connect_page = window.page_widget("ket_noi_xe")
    host = host.strip() or window.services.saved_host().strip() or LAST_BENCH_HOST
    connect_page.host.setText(host)
    observer = window.page_widget("quan_sat_pi")
    panel = observer.fsd_2d
    panel.trial_directory = TRIAL_ROOT
    window.show_page("quan_sat_pi")
    observer.tabs.setCurrentWidget(panel)

    def connect_once():
        if not (connection.connected or connection.connecting or connection.requested):
            connection.connect_to("pi", host)
    QTimer.singleShot(0, window, connect_once)
    return panel
