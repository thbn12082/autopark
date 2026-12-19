import pytest

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


@pytest.mark.parametrize('sign', [1, -1])
@pytest.mark.parametrize('wait', [False, True])
def test_opposite_curve_keeps_interlock_until_aligned_fresh_scan(sign, wait):
    ctl = LidarThrottle.parking((sign, -sign))

    def tick(t, d, v=0., left=.50, *, stamp=None, aligned=True):
        stamp = t if stamp is None else stamp
        return ctl.update(.10*d, v, left, t, stationary=v == 0.,
                          neutral_feedback=t >= .40, speed_sample_t=stamp,
                          launch_sample_t=stamp if d and aligned else None,
                          turn_steer=.30*d if aligned else 0.)

    tick(.10, sign, .06*sign, .056)
    tick(.20, sign, .06*sign, .050)
    assert ctl.leg_moved
    assert tick(.30, 0, left=0.) == 0.
    assert tick(.40, -sign, aligned=False) == 0.
    if wait:
        ctl.pause_launch(.45)
    stamp = .50 if wait else .63
    assert tick(.63, -sign, stamp=stamp, aligned=wait) == 0.
    assert ctl.leg_moved
    assert tick(.65, -sign, stamp=stamp) == 0.
    assert tick(.73, -sign) == pytest.approx(-sign * (ctl.REVERSE_START if sign > 0 else ctl.FORWARD_START))

@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("issue", [None, "clearance", "stale", "moving", "steer", "neutral"])
def test_repeated_scan_during_stall(sign, issue):
    """Phát lại tuổi mẫu 56, 156 và 80 ms khi xe hụt đà trên cung."""
    ctl = LidarThrottle.parking((sign, -sign))

    def tick(stamp, left, speed=0., age=.056, fault=None):
        t = stamp + age
        effort = ctl.update(
            sign*.1, sign*speed, left, t, stationary=speed == 0.,
            launch_sample_t=stamp, speed_sample_t=stamp, progress_m=left,
            raw_pose=Pose(sign*(.50-left), 0., 0.),
            turn_steer=.31 if fault == "steer" else .27,
            confirmed_clear=fault != "clearance", neutral_feedback=fault == "neutral",
            applied_fraction=.50)
        packet = ctl.packet(effort, effort, stamp, t, same=age > .12, deadline=t+.05)
        ctl.commit_packet(stamp, packet[0], packet[1], packet[3])
        return packet

    for args in [(0., .5, 0.), (.1, .49, .10), (.2, .48, .10),
                 (.3, .475, .05), (.4, .472, .03), (.5, .471, .006)]:
        tick(*args)
    assert tick(.6, .471)[3] == "base"
    assert tick(.6, .471, age=.156)[3] == "base"
    base, level, ttl, mode = tick(.7, .467 if issue == "moving" else .471,
                                  age=.176 if issue == "stale" else .080, fault=issue)
    if issue:
        assert mode == "base" and abs(level) <= ctl.throttle_cap
        return
    assert mode == "recovery" and 0 < ttl <= .10
    assert 0 < sign*base < sign*level <= ctl.TRACKING_CAP
    assert tick(.7, .471, age=.156)[3] == "base"
    # Không lăn sau lần bù duy nhất, chốt dừng theo vòng thứ ba.
    with pytest.raises(ControlStop) as error:
        tick(.8, .471, age=.08)
    assert error.value.code == "C1_NO_PROGRESS"


def test_approach_does_not_compound_a_repeated_speed_sample():
    ctl = LidarThrottle.parking((-1, 1))
    for i in range(3):
        ctl.update(-.1, -.1, .42 - .01*i, .1*i, stationary=False,
                   speed_sample_t=.1*i, launch_sample_t=.1*i)
    assert ctl.leg_moved
    first = ctl._approach_level(.5, .16, .12, .06, .5, .3)
    assert first == pytest.approx(.4)
    assert ctl._approach_level(.5, .15, .12, .06, .4, .3) == first
    assert ctl._approach_level(.5, .14, .12, .06, .4, .4) == first
    assert ctl._approach_level(.5, .13, .12, .06, .4, .5) == pytest.approx(.3)
