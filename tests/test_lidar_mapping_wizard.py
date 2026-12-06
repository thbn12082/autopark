"""Wizard one-screen integration using fake shared Pi, no sockets, captures or actuators."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from autopark.application.lidar_mapping import TrackingSnapshot
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.ui.lidar_mapping import LidarMappingPage


class Clock:
    value = 100.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class Link:
    def __init__(self, clock):
        self.clock = clock
        self.status = "live"
        self.scan_at = self.clock()
        self.scan = SimpleNamespace(stamp=SimpleNamespace(valid=True))
        self.record_count = None
        self.stream_generation = 1

    def snapshot(self):
        return SimpleNamespace(status=self.status, detail=self.status, scan=self.scan,
                               scan_at=self.scan_at, scan_seq=100, stream_generation=self.stream_generation)

    def lidar_recording_count(self, **kwargs):
        return self.record_count

    def fresh(self):
        self.scan_at = self.clock()


class Observer:
    def __init__(self, clock):
        self.clock = clock
        self.link = None
        self.link_host = ""
        self.calls = []

    def mapping_connect(self, host):
        self.calls.append(host)
        if self.link is None:
            self.link = Link(self.clock)
            self.link_host = host
        return self.link


class Capture:
    def __init__(self, link, record_root, *, duration_s=15.0, clock, **kwargs):
        self.link, self.root, self.duration, self.clock = link, Path(record_root), duration_s, clock
        self.began = None
        self.path = self.root / f"mock_{clock():.3f}.npz"
        self.terminal = None

    def start(self):
        self.began = self.clock()
        self.link.record_count = 0
        return self

    def poll(self, current_link):
        if self.terminal is not None:
            return self.terminal
        if current_link is not self.link or self.link.status != "live":
            self.terminal = SimpleNamespace(state="error", count=20, remaining_s=0.0,
                                           message="Mất luồng", path=None, accepted=False)
        elif self.clock() - self.began >= self.duration:
            self.path.write_bytes(b"mock npz only for selection test")
            self.terminal = SimpleNamespace(state="done", count=150, remaining_s=0.0,
                                           message="Đã lưu", path=self.path, accepted=True)
        else:
            self.link.record_count = int((self.clock()-self.began)*10)
            return SimpleNamespace(state="recording", count=self.link.record_count,
                                   remaining_s=self.duration-(self.clock()-self.began),
                                   message="Đang ghi", path=self.path, accepted=False)
        self.link.record_count = None
        return self.terminal

    def cancel(self):
        self.link.record_count = None
        self.terminal = SimpleNamespace(state="cancelled", count=2, remaining_s=0.0,
                                       message="Đã hủy", path=None, accepted=False)
        return self.terminal


class Tracker:
    def __init__(self, result):
        self.result = result
        self.stopped = False

    def start(self):
        return self

    def snapshot(self):
        return TrackingSnapshot("Chờ vòng quét")

    def stop(self):
        self.stopped = True


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    clock = Clock()
    observer = Observer(clock)
    calls = []

    def provider():
        calls.append("provider")
        return observer

    w = LidarMappingPage(host="192.168.1.64", record_root=tmp_path,
                         capture_factory=Capture, tracker_factory=Tracker, clock=clock)
    w.set_observation_provider(provider)
    w.refresh()
    try:
        yield w, observer, clock, calls
    finally:
        w.close()
        app.processEvents()


def test_one_screen_connection_capture_and_build_readiness(page):
    w, obs, clock, calls = page
    assert not w.capture_button.isEnabled()
    assert not w.build_button.isEnabled()
    w.connect_button.click()
    w.refresh()
    assert obs.calls == ["192.168.1.64"]
    assert w.capture_button.isEnabled()
    n = len(calls)
    for _ in range(4):
        w.refresh()
    assert len(calls) == n  # don't recreate view by polling
    w.capture_button.click()
    w.refresh()
    assert w.capture is not None
    assert not w.build_button.isEnabled()
    clock.advance(16.0)
    obs.link.fresh()
    w.refresh()
    assert w.capture is None
    assert len(w.paths) == 1 and w.paths[0].is_file()
    assert w.build_button.isEnabled()
    assert w.resolution.currentData() == pytest.approx(.04)


def test_map_auto_follows_central_target_and_drops_old_capture(page):
    w, obs, clock, _ = page
    obs.auto_connect = True
    central = {"requested": True, "target": "192.168.1.65"}
    obs.central_connection_requested = lambda: central["requested"]
    obs.central_target_host = lambda: central["target"] if central["requested"] else ""
    obs.connection_host = obs.central_target_host
    w.refresh()
    assert w.host.text() == "192.168.1.65" and not w.connect_button.isEnabled()
    assert not w.capture_button.isEnabled() and not obs.calls
    obs.link, obs.link_host = Link(clock), central["target"]    # observer đã tự nhận luồng hiện tại
    w.refresh()
    assert w.capture_button.isEnabled() and not obs.calls
    w.capture_button.click()
    assert w.capture is not None
    central["target"] = "192.168.1.66"  # map timer có thể chạy trước observer timer
    w.refresh()
    assert w.capture is None and not w.paths
    assert w.host.text() == "192.168.1.66" and not w.capture_button.isEnabled()
    obs.link, obs.link_host = Link(clock), central["target"]
    w.refresh()
    assert w.capture_button.isEnabled()
    central["requested"] = False
    w.refresh()
    assert not w.capture_button.isEnabled() and w.connect_button.isEnabled() and not obs.calls


def test_map_shows_fresh_shared_scan_without_any_button_or_recording(page):
    w, obs, clock, _ = page
    obs.auto_connect = True
    central = {"requested": True, "target": "192.168.1.65"}
    obs.central_connection_requested = lambda: central["requested"]
    obs.central_target_host = lambda: central["target"] if central["requested"] else ""
    obs.connection_host = obs.central_target_host
    assert w.scan_preview.scan is None
    assert w.preview_stack.currentWidget() is w.preview

    # Observer owns the only C1 stream as soon as central Connect starts it.
    obs.link, obs.link_host = Link(clock), central["target"]
    first = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0., 1.), (1., 2.))
    obs.link.scan = first
    w.refresh()
    assert w.preview_stack.currentWidget() is w.scan_preview_page
    assert w.scan_preview.scan is first and not w.scan_preview.stale
    assert "chưa phải bản đồ" in w.scan_preview_title.text()
    assert w.map_legend.isHidden() and not w.paths and not obs.calls
    assert w.capture is None and obs.link.record_count is None and w.result is None

    clock.advance(0.8)
    w.refresh()
    assert w.scan_preview.scan is None and w.scan_preview.stale
    assert w.preview_stack.currentWidget() is w.preview

    second = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0.,), (2.,))
    obs.link.scan = second
    obs.link.fresh()
    w.refresh()
    assert w.scan_preview.scan is second and not obs.calls
    central["target"] = "192.168.1.66"
    w.refresh()
    assert w.scan_preview.scan is None and not w.capture_button.isEnabled()
    assert w.preview_stack.currentWidget() is w.preview
    obs.link, obs.link_host = Link(clock), central["target"]
    obs.link.scan = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0.,), (3.,))
    w.refresh()
    assert w.scan_preview.scan is obs.link.scan
    central["requested"] = False
    w.refresh()
    assert w.scan_preview.scan is None and w.preview_stack.currentWidget() is w.preview


def test_map_image_takes_precedence_over_live_scan_preview(page):
    from PySide6.QtGui import QPixmap

    w, obs, clock, _ = page
    obs.link, obs.link_host = Link(clock), w.host.text()
    obs.link.scan = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0.,), (1.,))
    w.refresh()
    assert w.preview_stack.currentWidget() is w.scan_preview_page

    # A finished or loaded map must not be replaced by the next received scan.
    w.result = SimpleNamespace(report={"repeatable": True}, image=None)
    w._pixmap = QPixmap(32, 32)
    w._pixmap.fill()
    w.refresh()
    assert w.preview_stack.currentWidget() is w.preview and not w.map_legend.isHidden()
    assert w.scan_preview.scan is None and not w.preview.pixmap().isNull()
    clock.advance(.1)
    obs.link.scan = LidarScan(SourceStamp("pi_lidar", clock(), frame_id="lidar"), (0.,), (5.,))
    obs.link.fresh()
    w.refresh()
    assert w.preview_stack.currentWidget() is w.preview and w.scan_preview.scan is None
    assert not w.preview.pixmap().isNull()


def test_cancel_and_failure_never_add_partial(page):
    w, obs, clock, _ = page
    w.connect_button.click()
    w.refresh()
    w.capture_button.click()
    assert w.capture is not None
    w.capture_button.click()  # cancel before 15 seconds
    w.refresh()
    assert w.capture is None and not w.paths
    w.capture_button.click()
    assert w.capture is not None
    obs.link.status = "error"
    w.refresh()
    assert w.capture is None and not w.paths
    assert not w.build_button.isEnabled()


def test_tracking_requires_fresh_shared_stream_and_stops_on_change(page):
    w, obs, clock, _ = page
    w.result = SimpleNamespace(report={"repeatable": True}, image=None)
    w.refresh()
    assert not w.live_button.isEnabled()
    w.connect_button.click()
    w.refresh()
    assert w.live_button.isEnabled()
    w.live_button.click()
    assert w.live is not None
    tracker = w.live
    obs.link = Link(clock)
    w.refresh()
    assert tracker.stopped and w.live is None
    assert w.result is not None
    clock.advance(2.0)
    w.refresh()
    assert not w.live_button.isEnabled()


def test_advanced_collapsed_and_external_recording_blocks_capture(page):
    w, obs, clock, _ = page
    assert w.advanced_contents.isHidden()
    w.advanced_button.click()
    assert not w.advanced_contents.isHidden()
    w.advanced_button.click()
    assert w.advanced_contents.isHidden()
    w.connect_button.click()
    w.refresh()
    obs.link.record_count = 0  # another page owns recorder even before first scan
    w.refresh()
    assert not w.capture_button.isEnabled()
    obs.link.record_count = None
    w.refresh()
    assert w.capture_button.isEnabled()


def test_tracking_stops_if_same_link_reconnects(page):
    w, obs, clock, _ = page
    w.result = SimpleNamespace(report={"repeatable": True}, image=None)
    w.connect_button.click()
    w.refresh()
    w.live_button.click()
    tracker = w.live
    assert tracker is not None
    obs.link.stream_generation += 1
    obs.link.fresh()
    w.refresh()
    assert tracker.stopped and w.live is None


def test_failed_provider_does_not_retry_on_timer_only_explicit_connect(tmp_path):
    app = QApplication.instance() or QApplication([])
    calls = []
    clock = Clock()
    observer = Observer(clock)

    def provider():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("test provider unavailable")
        return observer

    w = LidarMappingPage(host="192.168.1.64", record_root=tmp_path, clock=clock)
    try:
        w.set_observation_provider(provider)
        for _ in range(5):
            w.refresh()
        assert len(calls) == 1
        w.connect_button.click()
        w.refresh()
        assert len(calls) == 2 and observer.calls == ["192.168.1.64"]
    finally:
        w.close()
        app.processEvents()
