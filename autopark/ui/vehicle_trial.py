"""Thanh thao tác dành riêng cho ngày thử pin trên xe thật."""
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QToolBar

from autopark.application.session import SessionError, SessionState


TRIAL_ROOT = Path(__file__).resolve().parents[2] / "runs" / "thu_xe"
LAST_BENCH_HOST = "192.168.1.64"


def prepare_trial_window(window, host=""):
    """Mở một kết nối chung. Mỗi thao tác lái hoặc START thuộc về người tại xe."""
    connection = window.services.connection
    connect_page = window.page_widget("ket_noi_xe")
    host = host.strip() or window.services.saved_host().strip() or LAST_BENCH_HOST
    connect_page.mode_box.setCurrentIndex(connect_page.mode_box.findData("pi"))
    connect_page.host.setText(host)

    manual = window.page_widget("lai_tay")
    manual.speed.setValue(60)
    observer = window.page_widget("quan_sat_pi")
    panel = observer.fsd_2d
    panel.trial_directory = TRIAL_ROOT
    bar = QToolBar("Thử xe", window)
    bar.setObjectName("vehicleTrialBar")
    bar.setMovable(False)
    window.addToolBar(bar)
    message = QLabel("Trên gá · chờ ESP32 rồi bấm Bật lái")
    def notice(text):
        message.setText(text)
        message.setToolTip(text)
    panel.trial_saved.connect(notice)

    def open_fsd():
        busy = connection.autopark_blocker()
        if busy:
            notice(busy)
            return False
        if connection.mode != "pi":
            notice("Hãy chọn Xe thật trong Kết nối xe.")
            return False
        window.show_page("quan_sat_pi")
        observer.tabs.setCurrentWidget(panel)
        if panel.session.state in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT):
            try:
                panel._return_to_editing()
            except SessionError as exc:
                notice(str(exc))
                return False
        notice("Giữ xe yên để dựng bản đồ C1. Chọn bài thẳng hoặc kéo xe đích vào ô.")
        return True

    def plan(reverse):
        if open_fsd():
            panel.plan_straight(reverse=reverse)
            notice("Xem đường và trạng thái trên FSD 2D.")

    def open_manual():
        if connection.autopark_active:
            notice("Bấm Dừng trên FSD rồi trở lại Lái tay.")
            return
        window.show_page("lai_tay")
        notice("Trên gá · Space tiến, W lùi, Esc tắt lái")

    bar.addAction("Lái tay trên gá", open_manual)
    bar.addAction("FSD 2D", open_fsd)
    bar.addAction("Lập đường tiến 50 cm", lambda: plan(False))
    bar.addAction("Lập đường lùi 50 cm", lambda: plan(True))
    bar.addWidget(message)
    window.show_page("lai_tay")

    def connect_once():
        if not (connection.connected or connection.connecting or connection.requested):
            if not connection.connect_to("pi", host):
                notice("Kiểm IP ở Kết nối xe rồi bấm Kết nối.")
    def show_link_status(line):
        if connection.last_error or connection.lost:
            notice("Kiểm IP ở Kết nối xe · " + (connection.last_error or "Mất kết nối"))
    connection.logged.connect(show_link_status)
    QTimer.singleShot(0, window, connect_once)
    return bar
