"""Giữ đúng dấu thời gian, vị trí C1 và phản hồi ESP32 của lượt lùi 12:04:38."""
import json
from math import radians
from pathlib import Path

from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


def test_wait_for_scan_then_keep_rolling():
    clip = json.loads((Path(__file__).parent / "data/c1_v6_wait_20261219.json").read_text("utf8"))
    ctl = LidarThrottle.parking(tuple(clip["directions"]))
    levels = {}
    last_wait = None
    for seq, stamp, t, *data in clip["rows"]:
        if not data:
            assert ctl.leg_moved
            last_wait = t
            ctl.pause_launch(t)
            continue
        x, y, yaw, target, speed, left, guard, progress, nominal, req, echo, imu, applied, clear = data
        aligned = abs(req - radians(echo)) <= radians(3)
        angle = ctl.matched_steer(nominal, req, radians(echo))
        levels[seq] = ctl.update(
            target, speed, left - guard, t, stationary=speed == 0.,
            speed_sample_t=stamp, launch_sample_t=stamp if aligned else None,
            turn_steer=angle, progress_m=progress, predicted_mps=imu,
            confirmed_clear=clear, applied_fraction=applied,
            raw_pose=Pose(x, y, radians(yaw)) if aligned and angle else None,
        )
        if last_wait is not None and stamp <= last_wait:
            assert levels[seq] == 0. and not ctl.turn_extra and not ctl.launch_extra
    # Vòng mới đã xác nhận lăn. Ở lệnh 4384 servo còn lệch 3,04°.
    # Không mở bù hay mất hẳn ga nền chỉ vì góc đang thay đổi.
    assert levels[4379] == 0.
    assert all(levels[n] == -ctl.throttle_cap for n in range(4383, 4389))
