"""Bản đồ thử và kiểm định vị độc lập với các vòng tham gia dựng. Không dùng phần cứng."""
from __future__ import annotations

import json
import math
from pathlib import Path
import os
import time

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from autopark.application.lidar_mapping import build_preview, split_placement, recordings_in, PreviewTracker, LivePreviewTracker
from autopark.application.preflight import map_problem
from autopark.lidar.map_builder import MapBuildConfig, SENSOR_FRAME, read_map_build
from tests.lidar_fakes import static_slice, write_recording, scan_at, scan_obj


CFG = MapBuildConfig(skip_seconds=0, resolution=0.05)
A = (0.62, 1.07, 0.2)
B = (1.53, 1.41, 1.1)


@pytest.fixture(scope="module")
def captures(tmp_path_factory):
    root = tmp_path_factory.mktemp("lidar_preview")
    rng = np.random.default_rng(71)
    return [write_recording(root / f"chỗ {k}", static_slice(pose, 3, rng)) for k, pose in enumerate((A, B), 1)]


def test_preview_holdout_not_used_to_build_and_never_ready(captures, tmp_path):
    split = split_placement(captures[0], CFG)
    assert set(split.train).isdisjoint(split.holdout)
    assert split.train[-1] < split.holdout[0]
    result = build_preview(captures[:1], tmp_path / "preview", config=CFG)
    assert result.map_result.ok and result.image is not None
    assert result.map_result.frame == SENSOR_FRAME and not result.map_result.session_ready
    assert not result.report["session_ready"] and result.report["repeatable"]
    p = result.report["placements"][0]
    assert p["train_scans"] == result.map_result.placements[0].scans == len(split.train)
    assert p["holdout_scans"] == len(split.holdout)
    assert all(r["index"] in split.holdout for r in p["holdout"]["rows"])
    assert p["holdout"]["ok"] == p["holdout"]["tested"]
    assert p["holdout"]["max_deviation_m"] < 0.05
    assert map_problem(result.out)  # preflight không nhận map này
    assert read_map_build(result.out)["session_ready"] is False
    assert json.loads((result.out / "preview_report.json").read_text(encoding="utf-8"))["repeatable"]


def test_preview_multiple_placements(captures, tmp_path):
    result = build_preview(captures, tmp_path / "multi", config=CFG)
    assert result.map_result.ok, result.report
    assert len(result.report["placements"]) == 2 and result.report["repeatable"]
    pose = result.report["placements"][1]["relative_pose"]
    dx, dy = B[0]-A[0], B[1]-A[1]
    x = math.cos(A[2])*dx + math.sin(A[2])*dy
    y = -math.sin(A[2])*dx + math.cos(A[2])*dy
    assert math.hypot(pose[0]-x, pose[1]-y) < 0.06


def test_relative_tracking_follows_small_motion_and_drops_stale_pose(captures, tmp_path):
    result = build_preview(captures[:1], tmp_path / "tracking", config=CFG)
    track = PreviewTracker(result)
    rng = np.random.default_rng(73)
    stationary = scan_obj(*scan_at(A, rng), 1.0)
    first = track.update(stationary, 1.03)
    assert first.pose is not None and math.hypot(*first.pose[:2]) < 0.05
    # Dời cảm biến 10 cm theo hướng +x của bản đồ gốc.
    moved = (A[0]+0.1*math.cos(A[2]), A[1]+0.1*math.sin(A[2]), A[2])
    second = track.update(scan_obj(*scan_at(moved, rng), 1.1), 1.15)
    assert second.pose is not None and second.pose[0] == pytest.approx(0.1, abs=0.04)
    stale = track.update(stationary, 2.0)
    assert stale.pose is None and stale.status == "Dữ liệu quá hạn"


def test_live_tracker_uses_only_provided_scan_source(captures, tmp_path):
    result = build_preview(captures[:1], tmp_path / "live", config=CFG)
    scan = scan_obj(*scan_at(A, np.random.default_rng(74)), 0.1)

    class Source:
        def __init__(self):
            self.started = self.closed = False
            self.mirror = None

        def start(self):
            self.started = True

        def read(self):
            time.sleep(0.02)
            return scan

        def now(self):
            return 0.15

        def close(self):
            self.closed = True

    source = Source()
    live = LivePreviewTracker(result, source_factory=lambda: source).start()
    try:
        end = time.monotonic() + 5
        while live.snapshot().pose is None and time.monotonic() < end:
            time.sleep(0.02)
        assert source.started and source.mirror is False
        assert live.snapshot().pose is not None
    finally:
        live.stop()
    assert source.closed and live.snapshot().pose is None


def test_invalid_inputs_and_no_overwrite(captures, tmp_path):
    assert set(recordings_in(captures[0].parent)) == set(captures)
    with pytest.raises(ValueError, match="khác nhau"):
        build_preview([captures[0], captures[0]], tmp_path / "duplicate", config=CFG)
    occupied = tmp_path / "already"
    occupied.mkdir()
    with pytest.raises(ValueError, match="tồn tại"):
        build_preview(captures[:1], occupied, config=CFG)
    short = write_recording(tmp_path / "short", static_slice(A, 0.8, np.random.default_rng(72)))
    with pytest.raises(ValueError, match="ghi ít nhất"):
        split_placement(short, CFG)


def test_lidar_mapping_page_builds_without_hardware(captures, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.ui.lidar_mapping import LidarMappingPage
    app = QApplication.instance() or QApplication([])
    page = LidarMappingPage(record_root=captures[0].parent,
                            build=lambda paths: build_preview(paths, tmp_path / "ui", config=CFG))
    try:
        assert not page.build_button.isEnabled()
        page.add_paths([captures[0], captures[0]])
        assert len(page.paths) == 1 and page.build_button.isEnabled()
        page.start_build()
        end = time.monotonic() + 30
        while page.result is None and page._worker is not None and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.05)
        page.refresh()
        assert page.result and page.result.report["repeatable"]
        assert "session_ready=False" in page.output.text()
        assert "Khớp:" in page.report.toPlainText()
    finally:
        page.close()
