"""Kiểm chuyển tiếp khởi hành bằng mẫu C1 giả, không có I/O thiết bị."""
import pytest

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle


@pytest.mark.parametrize("direction", [-1, 1])
def test_late_launch_scan_requires_two_fresh_samples(direction):
    ctl = LidarThrottle.parking((direction,))

    def step(t, stamp, pending=False):
        return direction * ctl.update(direction*.03, 0., .80, t, stationary=True,
                                      speed_sample_t=stamp, launch_sample_t=stamp,
                                      scan_pending=pending)

    initial = step(0., 0.)
    assert step(.10, .10) == pytest.approx(initial + ctl.LAUNCH_STEP)
    assert step(.20, .20) > initial
    ctl.pause_launch(.45)
    # Vòng mới 220 ms đến trong lúc đang chờ, sau đó hụt một vòng.
    for t, stamp in ((.52, .30), (.54, .30)):
        assert step(t, stamp, True) <= ctl.throttle_cap
        assert ctl.launch_available and ctl.curve_mode == "launch_recovering"
        assert ctl.launch_extra == 0. and ctl._launch_at == 0.
    for t in (.58, .60, .62):
        assert step(t, .50) <= ctl.throttle_cap
        assert ctl.launch_extra == 0. and ctl.launch_available
    first = ctl.throttle_cap + ctl.LAUNCH_STEP
    assert step(.68, .60) == pytest.approx(first)
    assert step(.70, .60) == pytest.approx(first)
    assert ctl._launch_level == pytest.approx(first) and ctl._launch_at == 0.
    assert step(.78, .70) == pytest.approx(first + ctl.LAUNCH_STEP)
    assert step(.88, .80) == pytest.approx(first + 2*ctl.LAUNCH_STEP)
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
                           scan_pending=pending)

    step(0., 0.)
    step(.16, 0., True)
    ctl.pause_launch(.26)
    step(.32, .10, True)
    for t, stamp in ((.38, .30), (.58, .50), (.60, .50)):
        assert step(t, stamp) <= ctl.throttle_cap
        assert ctl.launch_available and ctl.launch_extra == 0.
    assert step(.68, .60) == pytest.approx(ctl.throttle_cap + ctl.LAUNCH_STEP)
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
                   launch_sample_t=sample, speed_sample_t=sample)
    assert ctl.launch_available and ctl.launch_extra == 0.
    value = ctl.update(-.03, 0., left, .42, stationary=still,
                       launch_sample_t=stamp, speed_sample_t=speed_stamp)
    assert abs(value) <= ctl.throttle_cap
    assert not ctl.launch_available and ctl.launch_extra == 0.
