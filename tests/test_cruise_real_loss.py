"""Cửa sổ C1 thật từ 20261218_141101_3c49062a, trước khi lùi trái bị khựng."""
from math import radians
import pytest
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose

# Giờ bo, x, y, hướng, tốc độ đặt và lọc, đường còn lại, lái bo và yêu cầu.
ROWS = (
    (142.670519, -.367660, -.036106, -2.22784, -.103890, -.119714, .317355, 16.272, 16.5),
    (142.770967, -.378722, -.035816, -2.76904, -.100000, -.119747, .306141, 16.387, 16.5),
    (142.871532, -.386837, -.036251, -3.05884, -.096678, -.109956, .296826, 16.501, 16.9),
    (142.968950, -.391290, -.036146, -3.37010, -.096678, -.097862, .291665, 17.303, 17.252),
    (143.069394, -.393169, -.035590, -3.48470, -.091998, -.047039, .291324, 17.533, 17.552),
)


def replay(rows):
    ctl = LidarThrottle.parking((-1,))
    last = None
    ctl.update(-.1, -.11, .35, 142.60, stationary=False, speed_sample_t=142.56)
    for t, x, y, yaw, target, speed, room, wheel, req in rows:
        pose = Pose(x, y, radians(yaw))
        angle = ctl.matched_steer(radians(ROWS[0][7]), radians(req), radians(wheel))
        for age in (.035, .055, .075, .095):
            base = ctl.update(target, speed, room, t+age, stationary=False,
                              launch_sample_t=t, speed_sample_t=t, raw_pose=pose, turn_steer=angle)
            same = age > .035
            command = ctl.rolling_level(base, last, same=same)
            last = command if command != base else None
            yield ctl.curve_mode, base, command
    assert ctl.update(0., 0., .27, t+.12, stationary=True) == 0.


def test_compensate_only_after_two_c1_intervals_and_never_stack():
    trace = list(replay(ROWS))
    assert all(b == c for _, b, c in trace[:12])
    # Tốc độ lọc còn trên mục tiêu. Bước cuối ngắn hơn 2 mm, không được tăng ga.
    assert all(b == c for _, b, c in trace[12:16])
    assert all(abs(c) <= .52 for _, _, c in trace[16:])


@pytest.mark.parametrize("index,value", [(1, -.387), (1, -.399), (2, -.044),
                                         (5, -.12), (5, -.108), (6, .19), (8, -17.)])
def test_no_compensation_without_reliable_deceleration(index, value):
    last = list(ROWS[3])
    last[index] = value
    trace = list(replay(ROWS[:3]+(last,)))
    assert all(b == c for _, b, c in trace)
