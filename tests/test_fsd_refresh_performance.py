"""Regression checks for event-driven FSD UI updates; no live equipment or GPU."""
from __future__ import annotations

import os
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from autopark.domain.sensors import LidarScan, SourceStamp  # noqa: E402
from autopark.perception import places as pl  # noqa: E402
from autopark.ui.fsd_beta_panel import FsdBetaPanel  # noqa: E402


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    now = [10.0]
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: now[0])
    try:
        yield panel, now
    finally:
        panel.shutdown()
        panel.close()
        app.processEvents()


def test_schematic_ticks_skip_unchanged_scene_and_still_expire_data(panel, monkeypatch):
    fsd, now = panel
    refresh = Mock(wraps=fsd._refresh_scene)
    monkeypatch.setattr(fsd, "_refresh_scene", refresh)
    for _ in range(8):
        fsd._tick()
    assert refresh.call_count == 0

    fsd.set_camera_count(2)
    fsd._tick()
    assert refresh.call_count == 1 and "2/4" in fsd.hint.text()
    fsd._tick()
    assert refresh.call_count == 1

    scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.0,), (.6,))
    fsd.submit(scan, received_at=now[0])
    assert fsd.schematic.evidence is not None and refresh.call_count == 2
    now[0] += .3
    fsd._tick()
    assert refresh.call_count == 2

    now[0] += .5
    fsd._tick()
    assert fsd.schematic.evidence is None
    assert "quá hạn" in fsd.notice.text() and refresh.call_count == 3
    fsd._tick()
    assert refresh.call_count == 3


def test_repeated_clear_scan_never_repaints_empty_geometry(panel, monkeypatch):
    fsd, now = panel
    set_evidence = Mock(wraps=fsd.schematic.set_evidence)
    monkeypatch.setattr(fsd.schematic, "set_evidence", set_evidence)
    fsd.clear_scan("Chờ kết nối")
    assert set_evidence.call_count == 0 and "Chờ kết nối" in fsd.notice.text()

    scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.0,), (.7,))
    fsd.submit(scan, received_at=now[0])
    assert set_evidence.call_count == 1
    generation = fsd._generation
    fsd.clear_scan("Mất vòng quét")
    assert set_evidence.call_count == 2 and fsd._generation == generation + 1
    for _ in range(10):
        fsd.clear_scan("Mất vòng quét")
    assert set_evidence.call_count == 2
    assert fsd.schematic.evidence is None and fsd._generation == generation + 1
    assert fsd.state.status == pl.SEARCHING and fsd.sensor_pose_now() is None

    fsd.clear_scan("Đã ngắt kết nối")
    assert set_evidence.call_count == 2 and "Đã ngắt kết nối" in fsd.notice.text()


def test_refresh_scene_avoids_redundant_widget_and_label_writes(panel, monkeypatch):
    fsd, now = panel
    shared = [
        (fsd.notice, "setText"),
        (fsd.hint, "setText"),
        (fsd.stack, "setCurrentWidget"),
    ]
    mocks = []
    for target, name in shared:
        spy = Mock(wraps=getattr(target, name))
        monkeypatch.setattr(target, name, spy)
        mocks.append(spy)
    for _ in range(5):
        fsd._refresh_scene()
    assert [spy.call_count for spy in mocks] == [0, 0, 0]
    fsd.set_camera_count(4)
    fsd._refresh_scene()
    assert [spy.call_count for spy in mocks] == [0, 1, 0]
    fsd._refresh_scene()
    assert [spy.call_count for spy in mocks] == [0, 1, 0]


def test_detailed_frame_cache_reuses_idle_pixels_but_expires_live_geometry(panel, monkeypatch):
    fsd, now = panel
    canvas = fsd.schematic
    scan = LidarScan(SourceStamp("pi_lidar", now[0], frame_id="lidar"), (0.0,), (.6,))
    fsd.submit(scan, received_at=now[0])
    canvas.resize(800, 500)
    canvas.grab()
    draw = Mock(wraps=canvas._poly)
    monkeypatch.setattr(canvas, "_poly", draw)
    canvas.grab()
    assert draw.call_count == 0
    canvas.use_preset("tren")
    canvas.grab()
    assert draw.call_count > 0
    draw.reset_mock()
    canvas.grab()
    assert draw.call_count == 0
    now[0] += 1.0
    fsd._tick()
    canvas.grab()
    assert canvas.evidence is None and draw.call_count > 0
    assert canvas._frame_refs[0] is None
