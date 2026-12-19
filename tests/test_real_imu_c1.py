"""Hai chiều đẩy tay ngày 13/12/2026, C1 và BNO085 cùng đồng hồ ghi."""
from pathlib import Path
from math import isfinite
import numpy as np

from autopark.control.imu_motion import LongitudinalMotion
from autopark.control.lidar_motion import LidarMotion
from autopark.domain.types import Pose


def measured_windows():
    path = Path(__file__).with_name("data") / "rail2_imu_c1.npz"
    with np.load(path, allow_pickle=False) as record:
        telemetry, scans = record["telemetry"], record["scans"]
    motion = LongitudinalMotion()
    lidar = LidarMotion()
    i = 0
    last = None
    for t, x, y, yaw in scans:
        while i < len(telemetry) and telemetry[i][0] <= t:
            rx, ms, ax, ay = telemetry[i]
            i += 1
            motion.add(rx, int(ms), ay, at_rest=rx < 49.)
        # Hai dòng lưu cùng mốc 95,703 s. Không tạo dấu giờ mới.
        if last is not None and t <= last:
            continue
        pose = Pose(x, y, yaw)
        last = t
        speed = lidar.update(pose, t)
        if t < 49.:
            continue
        motion.observe(t, speed, pose)
        if i < len(telemetry) and telemetry[i][0] < t+.10:
            rx, ms, ax, ay = telemetry[i]
            motion.add(rx, int(ms), ay)
            i += 1
            value = motion.predict(t, speed, rx)
            yield motion, t, rx, speed, value


def test_rail_feedback():
    signs = set()
    for motion, t, rx, speed, value in measured_windows():
        assert motion.predict(t, speed, t+.151) is None
        if value is not None:
            assert motion.votes >= 2 and motion.bias is not None
            assert isfinite(value) and speed*value > 0.
            assert abs(value-speed) <= .015001
            if abs(value-speed) > .0001:
                signs.add(value > 0.)
    assert signs == {False, True}
