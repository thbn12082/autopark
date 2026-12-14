"""Điều khiển từ C1 trên bo vòng lặp, không mở cổng vật lý."""
from types import SimpleNamespace
import math

import pytest

from autopark.application.sensor_monitor import SENSOR_KEYS
from autopark.safety.c1_guard import Body, blocked_by_c1
from autopark.lidar.pose_config import load_lidar_pose_config
from tests.test_fsd_c1_drive import CFG, Rig


def test_current_board_has_no_ranging_input():
    assert SENSOR_KEYS == ("bno085",)
    rig = Rig()
    try:
        assert rig.io.hello.firmware_version == "1.13"
        assert rig.io.latest().tof_m == (None,) * 4
        assert rig.io.latest().tof_healthy is None
    finally:
        rig.close()


@pytest.mark.parametrize("direction", [-1, 1])
def test_unknown_and_obstacle_in_both_directions(direction):
    config = load_lidar_pose_config()
    body = Body.from_vehicle(CFG)
    out = SimpleNamespace(target_speed=.1 * direction, target_steer=0., distance_to_end=.5)
    obs = SimpleNamespace(speed=.1 * direction, steer=0.)
    def blocked(a, b):
        return blocked_by_c1(SimpleNamespace(angles_rad=a, ranges_m=b), config.mount, body, out, obs,
                             latency_s=.25, decel_mps2=.6)
    yaw = math.radians(config.mount.yaw_deg)
    bearings = (-yaw, math.pi - yaw)
    assert blocked([], [])
    assert blocked([0., math.pi], [1.])
    assert blocked([math.nan], [1.])
    assert blocked([math.pi - yaw if direction == 1 else -yaw], [1.])
    invalid = SimpleNamespace(stamp=SimpleNamespace(valid=False), angles_rad=bearings, ranges_m=[1., 1.])
    assert blocked_by_c1(invalid, config.mount, body, out, obs, latency_s=.25, decel_mps2=.6)
    assert blocked(bearings, [math.nan, math.nan])
    assert not blocked(bearings, [1., 1.])
    near = [.12, 1.] if direction == 1 else [1., .28]
    assert blocked(bearings, near)
    out.target_speed *= -1
    assert blocked(bearings, near)
