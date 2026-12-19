"""Các lần chờ và nhả ga trên xe thật, ngày 19/12. Không mở cổng bo."""
import json
import math
from pathlib import Path

from autopark.control.direction_check import BrakeSettle, RawC1, neutral_scan_deadline
from autopark.control.imu_motion import GyroMotion
from autopark.control.lidar_motion import LidarMotion
from autopark.domain.types import Pose


def recording():
    return json.loads((Path(__file__).parent / "data/c1_neutral_20261219.json").read_text("utf8"))


def test_zero_packet_covers_recorded_publication_jitter():
    missed = []
    for item in recording()["waits"]:
        assert item["fraction"] == 0.
        expiry = item["previous_sent"] + item["previous_ttl_ms"] / 1000.
        deadline = neutral_scan_deadline(item["stamp"], .250, expiry, local_pi=True)
        assert deadline <= expiry
        sent = item["sent"]
        old = sent + item["ttl_ms"] / 1000.
        available = item["next_stamp"] + item["latency_ms"] / 1000.
        if available + .020 > old:
            missed.append(item["seq"])
        # Sau công bố còn ít nhất một chu kỳ điều khiển để kiểm lại.
        assert available + .020 < sent + math.floor((deadline-sent)*1000.) / 1000.
    assert missed == [2901, 3458]


def test_brake_settle_measured_gyro_and_positions():
    clip = recording()["brake"]
    gyro, motion = GyroMotion(), LidarMotion()
    for t, device, rate, effort in clip["gyro"]:
        gyro.add(t, device, rate)
        if t >= clip["failure"]["t"] - .1:
            assert effort == 0.
    previous = check = None
    for t, x, y, yaw, latency in clip["scans"]:
        p = Pose(x, y, math.radians(yaw))
        v = motion.update(p, t)
        current = RawC1(t, p, v)
        if check is None and v is not None and v < -.01:
            assert abs(v - clip["failure"]["v"]) < .001
            check = BrakeSettle(previous, previous, clip["failure"]["t"] + .650)
        if check is not None:
            now = t + latency / 1000.
            delta = gyro.angle(previous.stamp, t)
            assert check.observe(current, None, now) is None
            assert check.observe(current, delta, check.until) is None
            check = check.observe(current, delta, now)
            assert check is not None
        previous = current
    assert check is not None and check.last.speed == 0.
    assert clip["remaining_mm"] > 30.  # Xe vẫn chưa tới nút đổi chiều.
