"""Actual page + overlay source handoff, using two fake monitors and no I/O."""
from __future__ import annotations

import os
import time

import pytest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from autopark.application.sensor_monitor import Sample
from autopark.application.tof_overlay_source import TofOverlaySource
from autopark.ui.car_connection import CarConnection
from autopark.ui.sensor_monitor import SensorMonitorPage
from tests.test_tof_overlay_source import FakeMonitor as OverlayMonitor, Clock, HOST, probe_result, until
from tests.test_sensor_monitor_page_current import FakeMonitor as PageMonitor, _snapshot


def test_sensor_page_takes_overlay_port_without_starting_twice():
    app = QApplication.instance() or QApplication([])
    c = CarConnection(auto_tick=False)
    clock = Clock()
    overlay_made, page_made = [], []

    def overlay_factory(host, mode):
        result = OverlayMonitor(host, mode, clock)
        overlay_made.append(result)
        return result

    def page_factory(host, mode):
        result = PageMonitor(host, mode, _snapshot())
        result.clock = clock
        result.firmware_version = "1.0"
        result.latest_sample = lambda: Sample(clock(), 1, tuple(s.reading for s in result.current.sensors))
        page_made.append(result)
        return result

    source = TofOverlaySource(c, clock=clock, monitor_factory=overlay_factory, probe=lambda _: probe_result())
    page = SensorMonitorPage(c, host=HOST, monitor_factory=page_factory)
    page.timer.stop()
    try:
        def started():
            source.poll(HOST)
            return bool(overlay_made and overlay_made[0].running)
        until(started)
        overlay = overlay_made[0]
        assert c.tof_overlay_active
        page.toggle()
        assert c.sensor_monitor_pending and overlay.stops == 1 and not page_made
        for _ in range(4):
            source.poll(HOST)
            page.refresh()
        assert c.tof_overlay_active and not page_made and len(overlay_made) == 1
        overlay.finish_close()
        until(lambda: not c.tof_overlay_active)
        page.refresh()
        assert not c.sensor_monitor_pending and len(page_made) == 1 and page_made[0].running
        assert c.sensor_monitor_reader is page_made[0]
        frame = source.poll(HOST)
        assert frame.fresh and frame.valid_count == 4 and "trang Cảm biến" in frame.source
        assert len(overlay_made) == 1  # overlay consumes the page source instead of reopening
    finally:
        if overlay_made:
            overlay_made[0].finish_close()
        page.close()
        source.close()
        c.shutdown()
        app.processEvents()
