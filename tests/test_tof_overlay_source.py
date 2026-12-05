"""Shared real-ToF source and exclusive read-only lifecycle (no network or hardware)."""
from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

import pytest

from autopark.application.sensor_monitor import Reading, Sample, SensorMonitor
from autopark.application.tof_overlay_source import RETRY_S, TofOverlaySource


HOST = "192.0.2.42"
OTHER = "192.0.2.77"
PORT = "/dev/ttyACM0"


class Clock:
    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


def connection(**changes):
    defaults = dict(connected=False, connecting=False, mode="pi", target=HOST, is_sim=False, io=None,
                    sensor_monitor_active=False, sensor_monitor_reader=None, tof_overlay_active=False)
    return SimpleNamespace(**(defaults | changes))


def probe_result(*, busy=None, ports=None, power=0x50000):
    return {"ok": True, "esp32": [PORT] if ports is None else ports,
            "busy": {"/dev/ttyUSB0": "C1", "/dev/video0": "camera"} if busy is None else busy,
            "power_flags": power}


def never(*args):
    raise AssertionError(f"must not probe/open serial: {args}")


class FakeMonitor:
    def __init__(self, host, mode, clock):
        self.host, self.mode, self.clock = host, mode, clock
        self.state, self.error, self.firmware_version = "Đang đọc", "", "1.0"
        self.running = self.stopping = False
        self.starts = self.stops = 0
        self.sample = None

    def start(self):
        self.running = True
        self.starts += 1
        return self

    def latest_sample(self):
        return self.sample

    def snapshot(self):  # UI must not compute 120 s statistics for each overlay paint.
        raise AssertionError("overlay should use latest_sample O(1)")

    def stop(self):
        self.stops += 1
        self.stopping = True

    def finish_close(self):
        self.running = False

    def put(self, values=(100, 210, 300, 400), age=0.0):
        self.sample = Sample(self.clock() - age, 1, tuple(Reading(x, "mm", True) for x in values))


def fresh_frame(frame, count=4):
    assert frame.fresh and frame.valid_count == count
    return frame


def empty(frame):
    assert not frame.fresh and all(not r.arc_xy and r.distance_mm is None for r in frame.readings)
    return frame


def until(predicate, timeout=1.5):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("background operation did not finish")
        time.sleep(0.005)


def test_reuse_existing_drive_telemetry_age_and_health():
    clock = Clock()
    telemetry = SimpleNamespace(stamp=SimpleNamespace(t=99.8, valid=True), tof_m=(.15, .30, .45, .60),
                                tof_healthy=(True, False, True, True))
    io = SimpleNamespace(connected=True, now=clock, latest=lambda: telemetry,
                         hello=SimpleNamespace(firmware_version="1.1"))
    c = connection(connected=True, io=io)
    source = TofOverlaySource(c, clock=clock, monitor_factory=never, probe=never)
    frame = fresh_frame(source.poll(HOST), 3)
    assert "kết nối xe" in frame.source and frame.firmware == "1.1"
    assert frame.age_s == pytest.approx(.2)
    assert not frame.readings[1].valid and frame.readings[1].health is False
    assert not c.tof_overlay_active
    clock.now += 1.0
    empty(source.poll(HOST))
    source.close()
    assert c.io is io and c.connected


@pytest.mark.parametrize("changes", [dict(connected=True, mode="sim", is_sim=True),
                                     dict(connecting=True, target=OTHER), dict(connecting=True)])
def test_existing_sim_other_host_or_unfinished_connection_not_reopened(changes):
    c = connection(**changes)
    source = TofOverlaySource(c, monitor_factory=never, probe=never)
    empty(source.poll(HOST))
    assert not c.tof_overlay_active
    source.close()


def test_share_page_monitor_and_do_not_close_it():
    clock = Clock()
    monitor = FakeMonitor(HOST, "main", clock).start()
    monitor.put(age=.1)
    c = connection(sensor_monitor_active=True, sensor_monitor_reader=monitor)
    source = TofOverlaySource(c, clock=clock, monitor_factory=never, probe=never)
    f = fresh_frame(source.poll(HOST))
    assert "trang Cảm biến" in f.source and f.firmware == "1.0" and f.age_s == pytest.approx(.1)
    assert all(r.health is None for r in f.readings)
    empty(source.poll(OTHER))
    clock.now += .6
    empty(source.poll(HOST))
    monitor.stopping = True
    monitor.put()
    empty(source.poll(HOST))
    source.stop()
    source.close()
    assert monitor.stops == 0 and monitor.running and c.sensor_monitor_active


def test_overlay_own_main_probe_and_async_close_release_with_no_further_polling():
    clock, c = Clock(), connection()
    probes, monitors = [], []

    def probe(host):
        probes.append(host)
        return probe_result()  # Camera and C1 busy must not block ESP32 when ESP32 is free.

    def factory(host, mode):
        m = FakeMonitor(host, mode, clock)
        monitors.append(m)
        return m

    source = TofOverlaySource(c, clock=clock, monitor_factory=factory, probe=probe)
    empty(source.poll(HOST))
    assert c.tof_overlay_active and not c.sensor_monitor_active
    until(lambda: (source.poll(HOST), monitors)[1])
    m = monitors[0]
    assert probes == [HOST] and len(monitors) == 1 and m.mode == "main" and m.starts == 1
    m.put()
    fresh_frame(source.poll(HOST))
    source.close()
    assert m.stops == 1 and c.tof_overlay_active  # stop requested, port not yet released
    m.finish_close()
    until(lambda: not c.tof_overlay_active)  # no poll or event loop required after close
    assert c.sensor_monitor_active is False
    empty(source.poll(HOST))
    assert m.stops == 1


@pytest.mark.parametrize("result", [probe_result(busy={PORT: "other"}), probe_result(ports=[]),
                                    probe_result(ports=[PORT, "/dev/ttyACM1"]), {"ok": False},
                                    {"ok": True, "esp32": [PORT]}, probe_result(power=0x50001),
                                    probe_result(power=None)])
def test_probe_ambiguity_or_busy_fails_closed_and_backs_off(result):
    c, clock = connection(), Clock()
    probes = []

    def probe(host):
        probes.append(host)
        return result

    source = TofOverlaySource(c, clock=clock, monitor_factory=never, probe=probe)
    try:
        empty(source.poll(HOST))
        until(lambda: (source.poll(HOST), not c.tof_overlay_active)[1])
        for _ in range(10):
            empty(source.poll(HOST))
        assert probes == [HOST]
        clock.now += RETRY_S + .1
        source.poll(HOST)
        until(lambda: len(probes) == 2)
    finally:
        source.close()
        assert not c.tof_overlay_active


def test_probe_worker_exception_releases_reservation():
    c, clock = connection(), Clock()
    def probe(host):
        raise RuntimeError("SSH unavailable")
    source = TofOverlaySource(c, clock=clock, monitor_factory=never, probe=probe)
    try:
        source.poll(HOST)
        until(lambda: (source.poll(HOST), not c.tof_overlay_active)[1])
        assert "SSH unavailable" in source.poll(HOST).status
    finally:
        source.close()


def test_cancel_pending_probe_on_host_change_never_opens_old_host():
    c, clock = connection(), Clock()
    entered, release = threading.Event(), threading.Event()
    probes, monitors = [], []

    def probe(host):
        probes.append(host)
        if host == HOST:
            entered.set()
            assert release.wait(2)
        return probe_result()

    def factory(host, mode):
        m = FakeMonitor(host, mode, clock)
        monitors.append(m)
        return m

    source = TofOverlaySource(c, clock=clock, monitor_factory=factory, probe=probe)
    try:
        source.poll(HOST)
        assert entered.wait(.5) and c.tof_overlay_active
        source.poll(OTHER)
        assert not c.tof_overlay_active and not monitors
        release.set()
        until(lambda: (source.poll(OTHER), monitors)[1])
        assert probes == [HOST, OTHER]
        assert len(monitors) == 1 and monitors[0].host == OTHER
    finally:
        release.set()
        source.close()
        for m in monitors:
            m.finish_close()
        until(lambda: not c.tof_overlay_active)


def test_latest_sample_is_const_time_and_does_not_compute_snapshot():
    m = SensorMonitor(HOST, "main")  # constructor only; don't start hardware thread.
    assert m.latest_sample() is None
    samples = [Sample(1.0, i, ()) for i in (1, 2)]
    m._record(samples)
    assert m.latest_sample() is samples[-1]


def test_ui_reservation_blocks_open_and_sensor_page_registers_existing_monitor():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.ui.car_connection import CarConnection
    from autopark.ui.sensor_monitor import SensorMonitorPage

    app = QApplication.instance() or QApplication([])
    c = CarConnection(auto_tick=False, connector_factory=never)
    clock, made = Clock(), []

    def factory(host, mode):
        class PageMonitor(FakeMonitor):
            def snapshot(self):
                # Reuse shape from the real empty monitor without opening it.
                return SensorMonitor(host, mode).snapshot()
            def join(self, timeout=4):
                self.finish_close()
        m = PageMonitor(host, mode, clock)
        made.append(m)
        return m

    page = SensorMonitorPage(c, host=HOST, monitor_factory=factory)
    page.timer.stop()
    try:
        owner = object()
        assert c.reserve_tof_overlay(owner) and c.tof_overlay_active
        assert not c.connect_to("pi", HOST)
        page.toggle()
        assert not made
        c.release_tof_overlay(object())
        assert c.tof_overlay_active
        c.release_tof_overlay(owner)
        assert not c.tof_overlay_active
        page.toggle()
        assert c.sensor_monitor_reader is made[0] and c.sensor_monitor_active
        assert not c.reserve_tof_overlay(object())
        page.close()
        assert c.sensor_monitor_reader is None and not c.sensor_monitor_active
    finally:
        page.close()
        c.shutdown()
