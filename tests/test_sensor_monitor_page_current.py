"""Offscreen, hardware-free regression checks for the current ESP32 monitor UI."""
from __future__ import annotations

from dataclasses import replace
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QLabel

from autopark.application.sensor_monitor import Reading, SensorStats, Snapshot, load_readiness
from autopark.transport.vehicle_io import (SPEED_SOURCE_NONE, SPEED_SOURCE_LEGACY,
                                           SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)
from autopark.ui.car_connection import CarConnection
from autopark.ui.sensor_monitor import SensorMonitorPage


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _snapshot(source=SPEED_SOURCE_LEGACY, *, firmware_version="1.0", age=0.04,
              speed=-123.4, speed_unit="mm/s", state="Đang đọc"):
    readings = (
        Reading(speed, speed_unit, True, "Số đo thử"),
        Reading(0.2, "°/s", True, "Tốc độ quay"),
    )
    if source == SPEED_SOURCE_NONE:
        readings = (readings[-1],)
    sensors = tuple(SensorStats(r, 10, 10, r.value, r.value, 0.0, age) for r in readings)
    return Snapshot(state=state, error="", connected_port="/dev/ttyACM0", total=10,
                    missed=0, malformed=0, resets=0, rate=20.0, max_gap=0.05,
                    age=age, imu_rate=None, board="DISARMED / NONE", sensors=sensors,
                    speed_source=source, firmware_version=firmware_version)


class FakeMonitor:
    """A synchronous display-only fixture, never opens a port or invokes firmware."""

    def __init__(self, host, mode, snapshot):
        self.host, self.mode = host, mode
        self.current = snapshot
        self.running = False
        self.stopping = False
        self.stop_calls = 0

    def start(self):
        self.running = True
        return self

    def stop(self):
        self.stop_calls += 1
        self.stopping = True
        self.running = False

    def join(self, *_):
        pass

    def snapshot(self):
        return self.current


@pytest.fixture
def page_factory(qapp):
    pages = []

    def create(snapshot=None, connection=None, settings=None):
        connection = connection or CarConnection(auto_tick=False)
        made = []

        def factory(host, mode):
            m = FakeMonitor(host, mode, snapshot or _snapshot())
            made.append(m)
            return m

        page = SensorMonitorPage(connection, host="192.0.2.10", settings=settings, monitor_factory=factory)
        page.timer.stop()  # Test explicitly advances refresh; no background Qt tasks.
        page.resize(1180, 780)
        page.show()
        qapp.processEvents()
        pages.append((page, connection))
        return page, connection, made

    yield create
    for page, connection in pages:
        page.close()
        if hasattr(connection, "shutdown"):
            connection.shutdown()


def _labels(page):
    return "\n".join(w.text() for w in page.findChildren(QLabel) if w.isVisible()).casefold()


def test_current_project_layout_and_mount_evidence_when_disconnected(page_factory):
    page, _, made = page_factory()
    assert page.mode.currentData() == "main" and page.monitor is None and not made

    labels = _labels(page)
    for name in ("bno085",):
        assert name in labels
    assert "tof_front" not in page.cards and "vl53l1x trước" not in labels
    assert "gpio8" not in labels and not page.details_button.isChecked()
    page.details_button.click()
    labels = _labels(page)
    assert "gpio8" not in labels and "gpio9" not in labels
    assert "gpio21" not in labels and "spi" in labels

    for key in ("bno085",):
        assert "đã gá" in page.mount_badges[key].text().casefold()
        expected = "Đã kiểm gyro Z" if key == "bno085" else ("Đã nghiệm thu" if load_readiness()[key].ready else "Chưa hiệu chuẩn")
        assert page.rows[key][3].text() == expected, key
        assert page.rows[key][0].text() == "—"


def test_current_no_encoder_board_has_only_one_hardware_card(page_factory):
    page, connection, made = page_factory(_snapshot(SPEED_SOURCE_NONE, firmware_version='1.13'))
    page.toggle(); page.refresh()
    assert connection.sensor_monitor_active and made[0].mode == 'main'
    assert page.rows['bno085'][0].text().startswith('0.2')
    assert not page.cards[SPEED_SOURCE_UNKNOWN].isVisible()
    assert not page.cards[SPEED_SOURCE_SIMULATED].isVisible()
    assert SPEED_SOURCE_LEGACY not in page.cards
    assert '1.13' in page.firmware_text.text()
    assert 'KHÔNG KHỚP' not in page.source_text.text()


@pytest.mark.parametrize("firmware_version", ["1.3", "1.6"])
def test_new_firmware_reports_actual_mt_value_and_masks_stale_data(page_factory, firmware_version):
    snap = _snapshot(SPEED_SOURCE_LEGACY, firmware_version=firmware_version, speed=91.2)
    page, connection, made = page_factory(snap)
    page.toggle()
    page.refresh()
    assert firmware_version in page.firmware_text.text()
    assert "nguồn tốc độ cũ" in page.source_text.text().casefold()
    assert page.rows[SPEED_SOURCE_UNKNOWN][0].text().startswith("91.2")
    assert page.cards[SPEED_SOURCE_UNKNOWN].isVisible()
    assert page.rows["bno085"][0].text().startswith("0.2")

    # Binary telemetry older than 0.5 seconds cannot be presented as current/live.
    made[0].current = replace(snap, age=0.75)
    page.refresh()
    assert page.status.text() != "Đang nhận dữ liệu"
    for key in ("bno085", SPEED_SOURCE_UNKNOWN):
        assert page.rows[key][0].text() == "—", key
    assert "13/12" in page.history_labels["bno085"].text()  # dated evidence remains available

    # A connection error likewise cannot leak fresh-looking values.
    made[0].current = replace(snap, error="Mất SSH")
    page.refresh()
    assert "Mất SSH" in page.link_text.text()
    assert page.rows[SPEED_SOURCE_UNKNOWN][0].text() == "—"


def test_existing_driving_connection_is_reused_without_opening_monitor(page_factory):
    shared = FakeMonitor("192.0.2.77", "main", _snapshot(SPEED_SOURCE_LEGACY, firmware_version="1.3")).start()
    connection = SimpleNamespace(connected=True, connecting=False, requested=True, mode="pi", target=shared.host,
                                 sensor_monitor_active=False, shared_sensor_monitor=shared)
    page, _, made = page_factory(connection=connection)
    assert not made and page.monitor is None and not connection.sensor_monitor_active
    assert page.host.text() == shared.host and page.mode.currentData() == "main"
    assert page.status.text() == "Đang dùng chung"
    assert not page.start_button.isEnabled() and "dùng chung" in page.link_text.text().casefold()
    assert page.rows[SPEED_SOURCE_UNKNOWN][0].text().startswith("-123.4")
    assert page.cards[SPEED_SOURCE_UNKNOWN].isVisible() and "1.3" in page.firmware_text.text()
    page.toggle()  # disabled button cannot stop the central reader, even if called directly
    assert not made and shared.stop_calls == 0
    shared.current = replace(shared.current, age=.75)
    page.refresh()
    assert page.rows["bno085"][0].text() == "—" and "quá hạn" in page.status.text().casefold()
    connection.connecting, connection.connected, connection.target = True, False, "192.0.2.88"
    page.refresh()
    assert page.status.text() == "Đang kết nối chung" and page.host.text() == "192.0.2.88"
    assert page.rows["bno085"][0].text() == "—" and not page.start_button.isEnabled()
    connection.connecting = connection.requested = False
    page.refresh()
    assert page.start_button.isEnabled() and page.rows["bno085"][0].text() == "—"
    page.close()
    assert shared.running and shared.stop_calls == 0


def test_old_settings_do_not_restore_ascii_by_default(page_factory, tmp_path):
    settings = QSettings(str(tmp_path / "sensor.ini"), QSettings.Format.IniFormat)
    settings.setValue("sensor_monitor/mode", "diag")  # Old version's original default.
    page, _, made = page_factory(settings=settings)
    assert page.mode.currentData() == "main"
    page.mode.setCurrentIndex(page.mode.findData("diag"))
    page.toggle()
    assert made[0].mode == "diag"  # An intentional explicit selection still works.
    page.toggle()
    page.refresh()
    second_page, _, _ = page_factory(settings=settings)
    assert second_page.mode.currentData() == "diag"


def test_stopping_monitor_masks_values_before_exclusive_port_is_released(page_factory):
    page, connection, made = page_factory()
    page.toggle()
    page.refresh()
    assert page.rows["bno085"][0].text().startswith("0.2")
    # Real monitor teardown is asynchronous; the port remains occupied until its thread exits.
    made[0].stopping = True
    page.refresh()
    assert connection.sensor_monitor_active
    assert not page.start_button.isEnabled()
    assert all(page.rows[key][0].text() == "—" for key in ("bno085", SPEED_SOURCE_UNKNOWN))
    made[0].running = False
    page.refresh()
    assert not connection.sensor_monitor_active
    assert page.start_button.isEnabled()


def test_unknown_firmware_never_presents_speed_as_known_hardware(page_factory):
    page, _, _ = page_factory(_snapshot(SPEED_SOURCE_UNKNOWN, firmware_version='9.0', speed=44.2))
    page.toggle(); page.refresh()
    assert '9.0' in page.firmware_text.text()
    assert 'chưa rõ' in page.source_text.text().casefold()
    assert page.rows[SPEED_SOURCE_UNKNOWN][0].text().startswith('44.2')
    assert SPEED_SOURCE_LEGACY not in page.cards


@pytest.mark.parametrize("mode,source,fw,unit", [
    ("diag", SPEED_SOURCE_NONE, "", "°"),
    ("sim", SPEED_SOURCE_SIMULATED, "", "mm/s"),
])
def test_legacy_ascii_and_simulation_are_explicitly_selectable(page_factory, mode, source, fw, unit):
    page, connection, made = page_factory(_snapshot(source, firmware_version=fw, speed_unit=unit))
    page.mode.setCurrentIndex(page.mode.findData(mode))
    assert page.host.isEnabled() == (mode != "sim")
    page.toggle()
    page.refresh()
    assert made[0].mode == mode and connection.sensor_monitor_active
    if mode == "sim":
        assert "mô phỏng" in page.firmware_text.text().casefold() or "mô phỏng" in page.source_text.text().casefold()
        assert page.rows["bno085"][3].text().casefold().startswith("mô phỏng")
        assert page.cards[SPEED_SOURCE_SIMULATED].isVisible() and not page.cards[SPEED_SOURCE_UNKNOWN].isVisible()
    else:
        assert "ascii" in page.firmware_text.text().casefold()
        assert page.rows["bno085"][0].text().startswith("0.2")
        assert not page.cards[SPEED_SOURCE_UNKNOWN].isVisible()


def test_ip_follows_saved_host_change_but_keeps_explicit_user_edit(page_factory, tmp_path, qapp):
    settings = QSettings(str(tmp_path / "sensor.ini"), QSettings.Format.IniFormat)
    settings.setValue("ket_noi_xe/host", "192.0.2.10")
    settings.sync()
    page, _, made = page_factory(settings=settings)
    assert page.host.text() == "192.0.2.10"
    settings_other = QSettings(str(tmp_path / "sensor.ini"), QSettings.Format.IniFormat)
    page.hide()
    settings_other.setValue("ket_noi_xe/host", "192.0.2.11")
    settings_other.sync()
    page.show()
    qapp.processEvents()
    assert page.host.text() == "192.0.2.11"

    # QLineEdit.setText alone is not a user edit. Simulate textEdited as Qt emits for typed text.
    page.host.setText("192.0.2.20")
    page.host.textEdited.emit("192.0.2.20")
    page.hide()
    settings_other.setValue("ket_noi_xe/host", "192.0.2.12")
    settings_other.sync()
    page.show()
    qapp.processEvents()
    assert page.host.text() == "192.0.2.20"
    page.toggle()
    assert made[0].host == "192.0.2.20"


def test_start_uses_new_saved_host_even_without_hide_show(page_factory, tmp_path):
    settings = QSettings(str(tmp_path / "sensor.ini"), QSettings.Format.IniFormat)
    settings.setValue("ket_noi_xe/host", "192.0.2.10")
    page, _, made = page_factory(settings=settings)
    settings.setValue("ket_noi_xe/host", "192.0.2.11")
    page.toggle()
    assert page.host.text() == "192.0.2.11" and made[0].host == "192.0.2.11"


def test_shared_simulation_is_shown_automatically_and_uses_no_private_monitor(page_factory):
    shared = FakeMonitor("sim", "sim", _snapshot(SPEED_SOURCE_SIMULATED, firmware_version="")).start()
    connection = SimpleNamespace(connected=True, connecting=False, requested=True, mode="sim", target="sim",
                                 sensor_monitor_active=False, shared_sensor_monitor=shared)
    page, _, made = page_factory(connection=connection)
    page.refresh()
    assert page.mode.currentData() == "sim" and not page.host.isEnabled()
    assert "mô phỏng" in page.firmware_text.text().casefold()
    assert page.rows[SPEED_SOURCE_SIMULATED][0].text().startswith("-123.4")
    assert page.rows[SPEED_SOURCE_UNKNOWN][0].text() == "—" and not made
    page.close()
    assert shared.running and shared.stop_calls == 0


def test_central_sim_connect_once_hands_off_private_monitor_and_sensor_tab_follows(page_factory):
    from autopark.ui.car_connection import Connector
    from autopark.transport.protocol import State

    class SyncConnector(Connector):
        def start(self):
            self.run_now()
            return self

    t = [0.0]
    conn = CarConnection(connector_factory=SyncConnector, clock=lambda: t[0], auto_tick=False)
    page, _, made = page_factory(connection=conn)
    # Start an optional private reader then ask the central tab to connect: no extra
    # click on the sensor tab is needed, and the old reader must release first.
    page.mode.setCurrentIndex(page.mode.findData("sim"))
    page.toggle()
    assert len(made) == 1 and made[0].running
    assert conn.connect_to("sim", "sim")
    assert not made[0].running and made[0].stop_calls == 1
    for _ in range(40):
        t[0] += .02
        conn.tick()
        page.refresh()
    assert conn.connected and not conn.can_drive() and conn.io.latest().state == State.DISARMED
    assert conn.shared_sensor_monitor.snapshot().total > 2
    assert page.status.text() == "Đang dùng chung" and not page.start_button.isEnabled()
    assert page.mode.currentData() == "sim" and page.rows[SPEED_SOURCE_SIMULATED][0].text() != "—"
    assert len(made) == 1 and conn.sensor_monitor_reader is None and not conn.sensor_monitor_active
    assert conn.io.stats.commands_sent == 0
    page.close()
    assert conn.connected and conn.shared_sensor_monitor.running  # closing a consumer doesn't own the connection
    conn.disconnect()
    page.refresh()
    assert page.rows[SPEED_SOURCE_SIMULATED][0].text() == "—"
