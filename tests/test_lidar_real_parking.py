"""Đỗ xe trên bản đồ dựng từ bản ghi LiDAR C1 (07/12/2026): bản ghi → bản đồ → ô → đường → xe ảo tới đích.

Bản ghi ở đây sinh bằng `SyntheticScanner` trên sa bàn xe đỗ cỡ MN300 (máy này không có bản ghi C1 thật); đường đi qua
đúng các hàm dùng cho bản ghi thật (`split_placement`, `build_static_map`), nên nạp tệp .npz thật chạy cùng một lối.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import time

import numpy as np
import pytest

from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Pose

PROJECT = Path(__file__).resolve().parents[1]
SCENARIO = PROJECT / "scenarios" / "tim_khe_vuong_goc.json"


def record(path: Path, pose: Pose, scans: int = 40) -> Path:
    from autopark.lidar.pose_config import LidarMount, SimLidarParams
    from autopark.lidar.recording import ScanRecorder, default_meta
    from autopark.lidar.synthetic import SyntheticScanner
    from autopark.storage.scenario_store import load_scenario
    scanner = SyntheticScanner(load_scenario(SCENARIO), SimLidarParams(), LidarMount(), rng=np.random.default_rng(3))
    rec = ScanRecorder(path, default_meta("pi_lidar", device="test"))
    for k in range(scans):
        angles, ranges = scanner.scan(pose)
        rec.add(LidarScan(SourceStamp("pi_lidar", 0.1 * k, frame_id="lidar"), tuple(angles), tuple(ranges)))
    rec.close()
    return path


@pytest.fixture(scope="module")
def facing(tmp_path_factory):
    """Xe đứng đối diện dãy khe (một chỗ đặt), đầu xe quay về phía xe đỗ."""
    return record(tmp_path_factory.mktemp("c1") / "doi_dien_khe.npz", Pose(0.6, 0.55, math.pi / 2))


def test_one_facing_placement_finds_the_mn300_slots(facing):
    from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
    from autopark.planning import slot_finder as sf
    from autopark.storage.scenario_store import load_vehicle_config
    cfg = load_vehicle_config(PROJECT / "configs" / "vehicle_measured.json")
    real = build_real_map([facing])
    assert abs(real.start.x) < 0.25 and abs(real.start.y) < 0.1         # gốc bản đồ = tâm C1 ở chỗ đặt
    cands = sf.find_slots(real.states, real.grid, cfg, vehicle_pose=real.start)
    assert cands and all(c.kind == sf.PERPENDICULAR for c in cands)
    widths = sorted(round(c.slack_width_m + c.slot.width, 2) for c in cands)
    assert all(0.22 <= w <= 0.27 for w in widths)                          # khe 24 cm giữa hai xe MN300
    sc = scenario_from_map(real, cfg)
    assert sc.obstacles and sc.bounds.contains_point(real.start.x, real.start.y)


def test_parking_window_loads_recordings_and_parks_in_the_real_map(facing):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from autopark.application.session import SessionState
    from autopark.ui.lidar_app import build_window
    app = QApplication.instance() or QApplication([])
    window, _ = build_window(SCENARIO, port=None, recording=None)
    window._timer.stop()
    try:
        assert window.load_lidar_recordings([facing])
        window.slot_picker.wait(120)
        picker = window.slot_picker
        assert picker.active_real_map() is not None and picker.candidates
        assert window.session.scenario.name.startswith("LiDAR thật")
        assert picker.pick(0)
        window.plan()
        for _ in range(1000):
            window._on_tick()
            app.processEvents()
            if window.session.state != SessionState.PLANNING:
                break
            time.sleep(0.02)
        assert window.session.state == SessionState.READY, window.statusBar().currentMessage()
        window.run()
        for _ in range(3000):
            window.advance_by(0.1)
            if window.session.state not in (SessionState.RUNNING, SessionState.STOPPING):
                break
        assert window.session.state == SessionState.COMPLETED
        assert window.session.report.position_error < 0.03
    finally:
        window.close()
