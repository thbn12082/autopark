"""Cửa sổ chung AutoPark (autopark.ui.shell): thanh chọn trang, dựng trang khi cần, trang lỗi, đóng cửa sổ."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel, QMainWindow  # noqa: E402

from autopark.ui import shell  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Tool(QMainWindow):
    """Công cụ giả: đếm số lần dựng, cho phép hoặc từ chối đóng."""

    built = 0

    def __init__(self, allow_close=True):
        super().__init__()
        Tool.built += 1
        self.allow_close = allow_close
        self.closed = False
        self.setCentralWidget(QLabel("công cụ"))

    def closeEvent(self, event):
        if self.allow_close:
            self.closed = True
            event.accept()
        else:
            event.ignore()


def fake_pages(fail=None, refuse=None):
    def make(key):
        def factory(opts):
            if fail is not None and fail["on"] and key == "b":
                raise RuntimeError("thiếu thiết bị thử")
            return Tool(allow_close=key != refuse)
        return factory
    return (shell.Page("a", "NHÓM 1", "Trang A", "gợi ý A", make("a")),
            shell.Page("b", "NHÓM 2", "Trang B", "gợi ý B", make("b")))


def test_pages_are_built_lazily_and_embedded(qapp):
    Tool.built = 0
    window = shell.ShellWindow(pages=fake_pages())
    try:
        assert list(window.widgets) == ["a"] and Tool.built == 1          # chỉ trang đầu được dựng
        assert window.buttons["a"].isChecked() and window.hint.text() == "gợi ý A"
        page = window.show_page("b")
        assert isinstance(page, Tool) and Tool.built == 2 and window.stack.currentWidget() is page
        assert not page.isWindow()                                        # nhúng, không phải cửa sổ riêng
        assert window.show_page("b") is page and Tool.built == 2          # lần sau dùng lại
    finally:
        window.close()


def test_failed_page_shows_reason_and_retry_rebuilds(qapp):
    fail = {"on": True}
    window = shell.ShellWindow(pages=fake_pages(fail=fail))
    try:
        page = window.show_page("b")
        assert isinstance(page, shell.ErrorPage) and "thiếu thiết bị thử" in str(page.error)
        fail["on"] = False
        page.retry_button.click()
        assert isinstance(window.widgets["b"], Tool) and window.stack.currentWidget() is window.widgets["b"]
    finally:
        window.close()


def test_missing_package_points_to_train_env(qapp):
    def factory(opts):
        try:
            import khong_co_goi_nay  # noqa: F401
        except ModuleNotFoundError as exc:
            raise RuntimeError("cần gói thử") from exc

    window = shell.ShellWindow(pages=(shell.Page("x", "NHÓM", "Trang X", "", factory),))
    try:
        page = window.widgets["x"]
        assert isinstance(page, shell.ErrorPage)
        text = page.findChildren(QLabel)[1].text()
        assert "cần gói thử" in text and ".venv-train" in text
    finally:
        window.close()


def test_close_closes_every_tool_and_respects_refusal(qapp):
    window = shell.ShellWindow(pages=fake_pages(refuse="b"))
    window.show()
    a, b = window.widgets["a"], window.show_page("b")
    window.show_page("a")
    assert not window.close()                        # B từ chối: cửa sổ giữ nguyên, chuyển tới trang B
    assert window.current == "b" and a.closed
    b.allow_close = True
    assert window.close() and b.closed


def test_real_pages_registered_and_cli(qapp):
    keys = [p.key for p in shell.PAGES]
    assert keys == ["do_xe", "ket_noi_xe", "lai_tay", "cam_bien_esp32", "quan_sat_pi"]   # Bản đồ LiDAR bỏ 07/12
    assert {p.group for p in shell.PAGES} == {"ĐỖ XE", "XE THẬT"}
    args = shell.parse_args(["--page", "quan_sat_pi", "--host", "10.0.0.2"])
    assert args.page == "quan_sat_pi" and args.host == "10.0.0.2"
    with pytest.raises(SystemExit):
        shell.parse_args(["--page", "khong_co"])
    with pytest.raises(SystemExit):
        shell.parse_args(["--page", "noi_tham"])                    # trang đã bỏ khỏi thanh bên


def test_mapping_provider_reuses_observer_without_navigating(qapp):
    class MapTool(Tool):
        def set_observation_provider(self, provider):
            self.provider = provider

    pages = (shell.Page("ban_do_lidar", "X", "Map", "", lambda _: MapTool()),
             shell.Page("quan_sat_pi", "X", "Viewer", "", lambda _: Tool()))
    window = shell.ShellWindow(pages=pages)
    try:
        mapping = window.widgets["ban_do_lidar"]
        assert set(window.widgets) == {"ban_do_lidar"}
        observer = mapping.provider()
        assert observer is window.widgets["quan_sat_pi"] is mapping.provider()
        assert window.stack.currentWidget() is mapping and window.current == "ban_do_lidar"
        assert window.buttons["ban_do_lidar"].isChecked()
    finally:
        window.close()


def test_compact_navigation_and_shared_pages_without_hardware(qapp, tmp_path, monkeypatch):
    """Lời nhắc nằm trong chú giải. Các thao tác chính vẫn có trên từng trang."""
    from PySide6.QtCore import QSettings
    from autopark.bootstrap.desktop import build_window, create_services
    from autopark.ui import main_window

    monkeypatch.setattr(main_window, "list_serial_ports", lambda: [])
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    services = create_services(settings=settings)
    window = build_window(services=services, owns_services=True)
    window.resize(1100, 680)
    window.show()
    try:
        def visible_text():
            return "\n".join(label.text() for label in window.findChildren(QLabel) if label.isVisible())

        connection = window.show_page("ket_noi_xe")
        qapp.processEvents()
        assert connection.host.isVisible() and connection.connect_button.isVisible()
        assert "Bắt đầu tại đây" not in visible_text()
        assert "tự đồng bộ" not in visible_text()
        assert all(button.toolTip() for button in window.buttons.values())
        manual = window.show_page("lai_tay")
        qapp.processEvents()
        assert manual.banner.isVisible() and manual.stop_button.isVisible()
        assert manual.forward_tile.title.text() == "Tiến" and manual.reverse_tile.title.text() == "Lùi"
        assert "Nhả phím" in manual.forward_tile.toolTip() and "Nhả phím" not in visible_text()
        assert "Kết nối xe để bắt đầu" not in visible_text()
        sensors = window.show_page("cam_bien_esp32")
        assert not sensors.live_caption.isVisible() and not sensors.rows["bno085"][3].isVisible()
        sensors.details_button.click()
        assert sensors.pin_labels["bno085"].isVisible() and sensors.rows["bno085"][3].isVisible()
        viewer = window.show_page("quan_sat_pi")
        for index in range(viewer.tabs.count()):
            viewer.tabs.setCurrentIndex(index)
            qapp.processEvents()
            assert not viewer.link_status.isVisible()
            assert "bấm Kết nối" not in visible_text()
            if index >= 2:
                assert visible_text().count("Chờ LiDAR C1") == 1
                assert "Kéo / xoay" not in visible_text()
        assert viewer.link is None and not services.connection.requested
    finally:
        window.close()


def test_parking_and_pi_pages_build_without_devices(qapp):
    """Hai trang chính dựng được mà không mở LiDAR, camera hay kết nối Pi (tắt tự kết nối của Quan sát xe)."""
    window = shell.ShellWindow(shell.ShellOptions(auto_connect=False))
    try:
        parking = window.widgets["do_xe"]
        assert type(parking).__name__ == "SimulationParkingWindow" and not hasattr(parking, "dock")
        assert parking.session.scenario.name
        pi = window.show_page("quan_sat_pi")
        assert type(pi).__name__ == "RemoteSensorWindow" and pi.link is None
        assert pi.fsd_2d.session is not parking.session
        assert pi.fsd_beta.drive_bar.bridge.window is pi.fsd_2d
        assert parking._shared_car_connection is None
        assert next(p for p in shell.PAGES if p.key == "quan_sat_pi").eager     # dựng sớm, chờ yêu cầu kết nối chung
    finally:
        window.close()
