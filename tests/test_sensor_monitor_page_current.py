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
from autopark.transport.vehicle_io import (SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL,
                                           SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)
from autopark.ui.car_connection import CarConnection
from autopark.ui.sensor_monitor import SensorMonitorPage


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _snapshot(source=SPEED_SOURCE_MT6701, *, firmware_version="1.0", age=0.04,
              speed=-123.4, speed_unit="mm/s", state="Đang đọc"):
    readings = (
        Reading(248.0, "mm", True, "Có số đo", True),
        Reading(266.0, "mm", True, "Có số đo", True),
        Reading(182.0, "mm", True, "Có số đo", True),
        Reading(139.0, "mm", True, "Có số đo", True),
        Reading(speed, speed_unit, True, "Số đo thử"),
        Reading(0.2, "°/s", True, "Tốc độ quay"),
    )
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
    for name in ("vl53l1x trước", "giữa đuôi", "góc sau trái", "góc sau phải", "bno085", "tcrt5000"):
        assert name in labels
    assert "gpio41" in labels and "gpio42" in labels
    assert "gpio21" in labels and "gpio2" in labels and "gpio18" in labels and "3v3" in labels
    assert "chưa" in page.rows[SPEED_SOURCE_OPTICAL][3].text().casefold()

    for key in ("tof_front", "tof_rear", "tof_left", "tof_right", "bno085"):
        assert "đã gá" in page.mount_badges[key].text().casefold()
        assert "chưa" in page.rows[key][3].text().casefold(), key
        assert page.rows[key][0].text() == "—"
    assert "chưa" in page.mount_badges[SPEED_SOURCE_OPTICAL].text().casefold()
    rear_history = page.history_labels["tof_rear"].text()
    assert "263" in rear_history and "269" in rear_history and "200" in rear_history


def test_legacy_firmware_does_not_replace_planned_optical_row(page_factory):
    page, connection, made = page_factory(_snapshot())
    original = load_readiness()
    page.toggle()
    assert connection.sensor_monitor_active and len(made) == 1
    assert made[0].mode == "main"
    page.refresh()

    assert "1.0" in page.firmware_text.text()
    assert "mt6701" in page.source_text.text().casefold()
    assert page.rows[SPEED_SOURCE_MT6701][0].text().startswith("-123.4")
    assert page.rows[SPEED_SOURCE_OPTICAL][0].text() == "—"
    assert page.rows[SPEED_SOURCE_OPTICAL][0].isVisible()
    assert "tcrt5000" in _labels(page) and "gpio41" in _labels(page) and "gpio42" in _labels(page)
    assert "chưa" in page.rows[SPEED_SOURCE_OPTICAL][3].text().casefold()

    # Live telemetry values do not constitute physical acceptance or mutate the project profile.
    assert load_readiness() == original
    assert page.rows["tof_rear"][0].text().startswith("266.0")
    assert "200" in page.history_labels["tof_rear"].text()

    # CarConnection's actual exclusion prevents even a simulated driving session.
    assert not connection.connect_to("sim", "sim")
    page.toggle()
    page.refresh()
    assert made[0].stop_calls == 1 and not connection.sensor_monitor_active
    assert page.rows[SPEED_SOURCE_MT6701][0].text() == "—"


def test_new_firmware_reports_actual_optical_value_and_masks_stale_data(page_factory):
    snap = _snapshot(SPEED_SOURCE_OPTICAL, firmware_version="1.2", speed=91.2)
    page, connection, made = page_factory(snap)
    page.toggle()
    page.refresh()
    assert "1.2" in page.firmware_text.text()
    assert "tcrt5000" in page.source_text.text().casefold()
    assert page.rows[SPEED_SOURCE_OPTICAL][0].text().startswith("91.2")
    assert page.rows[SPEED_SOURCE_MT6701][0].text() == "—"
    assert page.rows["tof_front"][0].text().startswith("248.0")
    assert "chưa" in page.rows[SPEED_SOURCE_OPTICAL][3].text().casefold()

    # Binary telemetry older than 0.5 seconds cannot be presented as current/live.
    made[0].current = replace(snap, age=0.75)
    page.refresh()
    assert page.status.text() != "Đang nhận dữ liệu"
    for key in ("tof_front", "tof_rear", "tof_left", "tof_right", "bno085", SPEED_SOURCE_OPTICAL):
        assert page.rows[key][0].text() == "—", key
    assert "263" in page.history_labels["tof_rear"].text()  # dated evidence remains available

    # A connection error likewise cannot leak fresh-looking values.
    made[0].current = replace(snap, error="Mất SSH")
    page.refresh()
    assert "Mất SSH" in page.link_text.text()
    assert page.rows[SPEED_SOURCE_OPTICAL][0].text() == "—"


def test_existing_driving_connection_blocks_tab_without_opening_monitor(page_factory):
    connection = SimpleNamespace(connected=True, connecting=False, sensor_monitor_active=False)
    page, _, made = page_factory(connection=connection)
    page.toggle()
    assert not made and page.monitor is None and not connection.sensor_monitor_active
    assert "ngắt" in page.link_text.text().casefold()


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
    assert page.rows["tof_front"][0].text().startswith("248.0")
    # Real monitor teardown is asynchronous; the port remains occupied until its thread exits.
    made[0].stopping = True
    page.refresh()
    assert connection.sensor_monitor_active
    assert not page.start_button.isEnabled()
    assert all(page.rows[key][0].text() == "—" for key in ("tof_front", SPEED_SOURCE_MT6701))
    made[0].running = False
    page.refresh()
    assert not connection.sensor_monitor_active
    assert page.start_button.isEnabled()


def test_unknown_firmware_never_presents_speed_as_known_hardware(page_factory):
    snap = _snapshot(SPEED_SOURCE_UNKNOWN, firmware_version="9.0", speed=44.2)
    page, _, _ = page_factory(snap)
    page.toggle()
    page.refresh()
    assert "9.0" in page.firmware_text.text()
    assert "chưa rõ" in page.source_text.text().casefold() or "chưa biết" in page.source_text.text().casefold()
    assert page.rows[SPEED_SOURCE_OPTICAL][0].text() == "—"
    assert page.rows[SPEED_SOURCE_MT6701][0].text() == "—"
    assert "chưa" in page.rows[SPEED_SOURCE_OPTICAL][3].text().casefold()


def test_tof_health_is_not_inferred_from_mount_or_sample_validity(page_factory):
    snap = _snapshot()
    first = replace(snap.sensors[0], reading=Reading(248.0, "mm", True, "Có số đo", None))
    rear = replace(snap.sensors[1], reading=Reading(None, "mm", False, "Mất phản hồi", False),
                   valid=0, minimum=None, maximum=None, deviation=None, age=None)
    snap = replace(snap, sensors=(first, rear, *snap.sensors[2:]))
    page, _, _ = page_factory(snap)
    page.toggle()
    page.refresh()
    assert "chưa biết" in page.health_badges["tof_front"].text().casefold()
    assert "mất" in page.health_badges["tof_rear"].text().casefold()
    assert page.rows["tof_front"][0].text().startswith("248.0")
    assert page.rows["tof_rear"][0].text() == "—"
    assert "đã gá" in page.mount_badges["tof_rear"].text().casefold()
    assert "chưa" in page.rows["tof_rear"][3].text().casefold()


@pytest.mark.parametrize("mode,source,fw,unit", [
    ("diag", SPEED_SOURCE_MT6701, "", "°"),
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
        assert page.rows["tof_front"][3].text().casefold().startswith("mô phỏng")
    else:
        assert "ascii" in page.firmware_text.text().casefold()
        assert page.rows[SPEED_SOURCE_MT6701][0].text().startswith("-123.4")
        assert page.rows[SPEED_SOURCE_OPTICAL][0].text() == "—"
