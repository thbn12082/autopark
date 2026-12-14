"""Đảm bảo bài chấm không lẫn gá giả hoặc tái sử dụng cửa sổ kiểm."""
import json
from pathlib import Path
from dataclasses import replace

import numpy as np
import pytest

from autopark.evaluation import c1_ruler as ruler
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.rig.remote_view_sender import Latest


def test_ruler_requires_real_rear_and_full_calibration(monkeypatch):
    camera = ruler.rear_camera()
    assert camera.extrinsics_measured and not camera.synthetic
    assert camera.calibration.extrinsics.translation[2] == pytest.approx(.07265)
    for invalid in (replace(camera, extrinsics_measured=False), replace(camera, direction="front"),
                    replace(camera, synthetic=("ảnh giả",)), replace(camera, acceptance_all_pass=False)):
        monkeypatch.setattr(ruler, "load_rig", lambda **kw: ({"p2": invalid}, None, None))
        with pytest.raises(ValueError):
            ruler.rear_camera()


def test_missing_strip_or_wrong_tick_pair_is_not_a_measurement():
    cal = ruler.rear_camera().calibration
    blank = np.zeros((434, 390, 3), np.uint8)
    for frame, ticks in [(blank, (20, 110, 156)), (blank, (20, 9, 10)), (blank[:250], (20, 120, 160))]:
        with pytest.raises(ValueError):
            ruler.read_mark(frame, ticks, cal)


def test_dv1_measurement_windows():
    cfg = load_lidar_pose_config()
    dv = next(i for i in cfg.prerequisites if i.key == "dinh_vi_tinh_dv1")
    assert dv.met
    report = json.loads((ruler.ROOT / dv.evidence).read_text(encoding="utf8"))
    assert report["result"]["mount_yaw_deg"] == cfg.mount.yaw_deg
    assert len(report["result"]["series"]) == 2
    last = -1
    for result in report["result"]["series"]:
        first, end = result["map_frames"]
        assert first > last
        last = end
        assert len(result["details"]) == 6
        for row in result["details"]:
            assert row["frames"][0] > last and row["accepted"] >= 5
            last = row["frames"][1]
        score = result["score"]
        assert score["outliers"] == 0
        assert score["median_m"] <= .020 and score["max_m"] <= .030
        assert score["median_deg"] <= 1 and score["max_deg"] <= 2


def test_lidar_is_sent_before_pending_jpeg():
    s = Latest(("camera_1", "lidar"))
    s.active = True
    s.offer("camera_1", 1, b"still")
    s.offer("lidar", 2, b"scan")
    assert s.take()[0] == "lidar"
    assert s.take()[0] == "camera_1"
