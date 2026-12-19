"""Kiểm chuyển tiếp khởi hành bằng mẫu C1 giả, không có I/O thiết bị."""
import pytest

from autopark.control import ControlStop
from autopark.domain.types import Pose
from autopark.control.lidar_throttle import LidarThrottle


@pytest.mark.parametrize("direction", [-1, 1])
def test_late_launch_scan_requires_two_fresh_samples(direction):
    ctl = LidarThrottle.parking((direction,))

    def step(t, stamp, pending=False):
        return direction * ctl.update(direction*.03, 0., .80, t, stationary=True,
                                      speed_sample_t=stamp, launch_sample_t=stamp,
                                      scan_pending=pending, raw_pose=Pose(0., 0., 0.),
                                      neutral_feedback=.45 <= t <= .68)

    initial = step(0., 0.)
    # Mức khởi hành cố định đã là trần của chiều này.
    assert initial == ctl.leg_cap
    assert step(.10, .10) == step(.20, .20) == initial
    ctl.pause_launch(.45)
    # Vòng mới 220 ms đến trong lúc đang chờ, sau đó hụt một vòng.
    for t, stamp in ((.52, .30), (.54, .30)):
        assert step(t, stamp, True) == 0.
        assert ctl.launch_available and ctl.curve_mode == "wait_fresh"
        assert ctl.launch_extra == 0. and ctl._launch_at == 0.
    for t in (.58, .60, .62):
        assert step(t, .50) == 0.
        assert ctl.launch_extra == 0. and ctl.launch_available
    first = initial
    assert step(.68, .60) == pytest.approx(first)
    assert step(.70, .60) == pytest.approx(first)
    assert ctl._launch_level == pytest.approx(first) and ctl._launch_at == 0.
    assert step(.78, .70) == pytest.approx(first)
    assert step(.88, .80) == pytest.approx(first)
    assert step(.96, .80, True) <= ctl.throttle_cap
    with pytest.raises(ControlStop) as stop:
        step(ctl.timeout_s, .80, True)
    assert stop.value.code == "C1_NO_PROGRESS"
    assert not ctl.launch_available


def test_another_gap_replaces_first_fresh_sample():
    ctl = LidarThrottle.parking((-1,))

    def step(t, stamp, pending=False):
        return -ctl.update(-.03, 0., .80, t, stationary=True,
                           speed_sample_t=stamp, launch_sample_t=stamp,
                           scan_pending=pending, raw_pose=Pose(0., 0., 0.), neutral_feedback=t>.26)

    step(0., 0.)
    step(.16, 0., True)
    ctl.pause_launch(.26)
    step(.32, .10, True)
    for t, stamp in ((.38, .30), (.58, .50), (.60, .50)):
        assert step(t, stamp) == 0.
        assert ctl.launch_available and ctl.launch_extra == 0.
    assert step(.68, .60) == pytest.approx(ctl.leg_cap)
    assert ctl._launch_at == 0.


@pytest.mark.parametrize("stamp,speed_stamp,still,left", [
    (.40, .41, True, .80),
    (.29, .29, True, .80),
    (.40, .40, False, .80),
    (.40, .40, True, .10),
])
def test_unsafe_second_sample_closes_launch(stamp, speed_stamp, still, left):
    ctl = LidarThrottle.parking((-1,))
    for t, sample, pending in ((0., 0., False), (.16, 0., True),
                               (.32, .10, True), (.38, .30, False)):
        if t == .32:
            ctl.pause_launch(.26)
        ctl.update(-.03, 0., .80, t, stationary=True, scan_pending=pending,
                   launch_sample_t=sample, speed_sample_t=sample,
                   raw_pose=Pose(0., 0., 0.), neutral_feedback=t>.26)
    assert ctl.launch_available and ctl.launch_extra == 0.
    value = ctl.update(-.03, 0., left, .42, stationary=still,
                       launch_sample_t=stamp, speed_sample_t=speed_stamp,
                       raw_pose=Pose(0., 0., 0.), neutral_feedback=True)
    assert value == 0.
    assert not ctl.launch_available and ctl.launch_extra == 0.

def test_missing_neutral_discards_pending_pair():
    ctl = LidarThrottle.parking((1,))

    def send(t, neutral):
        return ctl.update(.03, 0., .8, t, stationary=True, speed_sample_t=t,
                          launch_sample_t=t, neutral_feedback=neutral, raw_pose=Pose(0., 0., 0.))

    assert send(0., False) == ctl.FORWARD_START
    ctl.pause_launch(.15)
    assert send(.2, True) == 0.
    assert send(.3, False) == 0.
    assert send(.4, True) == 0.
    assert send(.5, True) == ctl.FORWARD_START
