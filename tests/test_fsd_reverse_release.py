"""Độ dời lúc lấy đà từ hai lần đo thật, không dùng mô hình motor."""
import math

from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


def test_recorded_dispatch_times_and_raw_poses():
    # Lượt 08:22. Đơn vị µs cho dấu giờ và µm cho quãng còn lại.
    # Mỗi hàng là một vòng C1 thật và các lần bộ bám đọc lại nó.
    groups = [
        (-48984, -.178962356, -.033927514, 1.16973, 853122, [-177, 21593, 26896, 50515, 73802, 87982]),
        (51406, -.178839006, -.033966237, 1.12881, 853245, [106970, 139457, 155964, 173000]),
        (151839, -.179218214, -.034007619, 1.15561, 852865, [188850, 211835, 235579, 253187, 271760]),
        (252136, -.180794947, -.033599715, 1.13573, 851296, [299181, 315173, 331952, 348458, 379254]),
        (352514, -.183576828, -.033907413, 1.14526, 848509, [401964, 410652, 429361, 446265, 474968]),
        (452979, -.184818169, -.033697035, 1.14974, 847272, [491852, 508886, 526316, 554632, 576327]),
    ]
    ctl = LidarThrottle.parking((-1, 1, -1))
    for j, (stamp, x, y, yaw, remaining, calls) in enumerate(groups):
        levels = []
        for t in calls:
            level = ctl.update(-.10 if j == 5 else -.03, 0., remaining/1e6, t/1e6,
                               stationary=True, speed_sample_t=stamp/1e6,
                               launch_sample_t=stamp/1e6, raw_pose=Pose(x, y, math.radians(yaw)))
            levels.append(-level)
            assert 0. <= -level <= ctl.REVERSE_LOAD_MAX
            if (t-stamp)/1e6 > ctl.LAUNCH_SAMPLE_GAP_S:
                assert -level <= ctl.throttle_cap
        assert all(b <= a for a, b in zip(levels, levels[1:]))
    # Đã dịch hơn 5 mm nhưng tốc độ lọc còn bằng 0. Không cho lấy đà
    # lần hai hoặc cấp dư ga chỉ vì phản hồi cũ của ESC còn cao.
    assert not ctl.launch_available
    assert max(levels) <= ctl.throttle_cap and ctl.turn_extra == 0.


def test_reverse_091612():
    rows = [(.0, -.1790331, -.0337395, 1.1140194, .648365),
            (.100622, -.1794272, -.0337393, 1.1103095, .648365),
            (.200850, -.1798442, -.0340154, 1.0814750, .647548),
            (.301193, -.1818344, -.0339411, 1.1077885, .645560),
            (.401541, -.1848660, -.0338279, 1.1433558, .642531)]
    ctl = LidarThrottle.parking((-1,))
    for t, x, y, yaw, left in rows:
        level = ctl.update(-.03, 0., left, t+.04, stationary=True, speed_sample_t=t,
                           launch_sample_t=t, raw_pose=Pose(x, y, math.radians(yaw)))
        assert -ctl.REVERSE_LOAD_MAX <= level < 0.
    assert not ctl.launch_available
    assert -level <= ctl.throttle_cap and ctl.turn_extra == 0.
