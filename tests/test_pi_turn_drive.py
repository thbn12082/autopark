"""Giả lập C1 để kiểm tra nguyên nhân tụt ga, không kết nối thiết bị."""
import pytest

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


@pytest.mark.parametrize("gain", [.0049, .0015])
@pytest.mark.parametrize("stamp,reason", [
    (0., "launch_sample_age"),
    (None, "launch_no_sample"),
    (.16, "launch_sample_gap"),
])
def test_reverse_launch_loss_keeps_progress_deadline(gain, stamp, reason):
    ctl = LidarThrottle.parking((-1,))

    def step(t, sample, left):
        return ctl.update(-.03, 0., left, t, stationary=True,
                          launch_sample_t=sample, speed_sample_t=sample)

    assert step(0., 0., .71) == pytest.approx(-.90)
    assert step(.16, stamp, .71-gain) == pytest.approx(-.48)
    assert ctl.curve_mode == reason
    assert not ctl.launch_available and ctl.launch_extra == 0.
    for n in range(2, 10):
        t = n*.1
        assert step(t, t, .71-gain) == pytest.approx(-.48)
        assert ctl.curve_mode == reason and ctl.launch_extra == 0.
    with pytest.raises(ControlStop) as stop:
        step(ctl.timeout_s, ctl.timeout_s, .71-gain)
    assert stop.value.code == "C1_NO_PROGRESS"
    assert ctl.launch_exit == reason
    ctl.reset()
    assert ctl.launch_exit is None and ctl.curve_mode == "base"


def test_reverse_progress_without_board_confirmation():
    ctl = LidarThrottle.parking((-1,))
    for t, left in [(0., .71), (.1, .704)]:
        value = ctl.update(-.03, 0., left, t, stationary=True,
                           launch_sample_t=t, speed_sample_t=t)
    assert value == pytest.approx(-.48)
    assert ctl.curve_mode == "launch_progress"
    assert ctl.launch_extra == 0. and not ctl.launch_available


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("age,reason", [(.13, "old_scan"), (.16, "curve_sample_age")])
def test_turn_loss_does_not_replay_expired_boost(direction, side, age, reason):
    ctl = LidarThrottle.parking((direction,))
    target, steer = direction*.12, side*.40
    # 10 mm trong 100 ms xác nhận lăn trước khi hụt đà trên cung.
    ctl.update(target, direction*.08, .76, 0., stationary=False, speed_sample_t=0.)

    def step(stamp, delay, x, speed, same=False, previous=None):
        pose = Pose(direction*x, 0., 0.)
        now, left = stamp+delay, .75-x
        speed *= direction
        base = ctl.update(target, speed, left, now, stationary=False,
                          speed_sample_t=stamp, launch_sample_t=stamp,
                          turn_steer=steer, raw_pose=pose)
        value = ctl.rolling_level(base, previous, same=same)
        return base, value

    step(.1, .04, 0., .10)
    base, boosted = step(.2, .04, .004, .06)
    cap = ctl.CURVE_CAP if direction < 0 else ctl.FORWARD_CURVE_CAP
    assert abs(base) <= ctl.throttle_cap < direction*boosted <= cap
    # Quá tuổi vào bù cần lệnh trước hợp lệ. Quá hạn mẫu phải bỏ cả lệnh trước.
    previous = boosted if age >= ctl.LAUNCH_SAMPLE_GAP_S else None
    base, value = step(.2, age, .004, .06, same=True, previous=previous)
    assert value == base and abs(value) <= ctl.throttle_cap
    assert ctl.curve_mode == reason and ctl.turn_extra == 0.


@pytest.mark.parametrize("direction", [-1, 1])
def test_repeated_pose_does_not_end_launch_when_next_scan_is_matching(direction):
    """Vòng mới có thể khôi phục mức đề-pa, không tăng quá 90%."""
    ctl = LidarThrottle.parking((direction,))
    def step(t, stamp, pending=True):
        return direction*ctl.update(direction*.03, 0., .80, t, stationary=True,
                                    speed_sample_t=stamp, launch_sample_t=stamp,
                                    scan_pending=pending)
    level = step(.1, .0)
    assert step(.16, .0) <= ctl.throttle_cap
    assert ctl.launch_available and ctl.curve_mode == "launch_pending"
    assert step(.18, .0) <= ctl.throttle_cap and ctl.launch_extra == 0.
    assert step(.2, .1) <= level
    second = step(.3, .2)
    assert second == level == pytest.approx(.90)
    assert step(.31, .2) == pytest.approx(second)
    assert step(.36, .2, False) <= ctl.throttle_cap
    assert not ctl.launch_available and ctl.launch_exit=="launch_sample_age"


def test_initial_old_pose_does_not_seed_or_reset_ramp():
    ctl = LidarThrottle.parking((-1,))
    def step(t, stamp):
        return ctl.update(-.03, 0., .80, t, stationary=True,
                          speed_sample_t=stamp, launch_sample_t=stamp, scan_pending=True)
    assert abs(step(.16, 0.)) <= .52
    assert ctl.launch_available and ctl._launch_at is None
    assert step(.20, .1)==pytest.approx(-.90)
    assert abs(step(.37, .1)) <= .52
    assert not ctl.launch_available
    with pytest.raises(ControlStop) as err:
        step(1.17, 1.1)
    assert err.value.code=="C1_NO_PROGRESS"


def test_initial_deferred_scan_does_not_hide_a_missing_frame():
    ctl = LidarThrottle.parking((-1,))
    for t, stamp in ((.16, 0.), (.27, .20)):
        value = ctl.update(-.03, 0., .8, t, stationary=True, scan_pending=True,
                           speed_sample_t=stamp, launch_sample_t=stamp)
        assert abs(value) <= ctl.throttle_cap
    assert not ctl.launch_available and ctl.launch_extra == 0.


@pytest.mark.parametrize("direction", [-1,1])
def test_tracking_only_never_adds_effort_or_restarts_launch(direction):
    ctl = LidarThrottle.parking((direction,))
    def base(speed=.08, left=.70, prior=.59, requested=.55):
        return ctl.tracking_only(direction*.12, direction*speed, left,
                                 direction*prior, direction*requested)
    assert base() is None
    ctl.update(direction*.12, direction*.06, .708, 0., stationary=False, speed_sample_t=0.)
    ctl.update(direction*.12, direction*.08, .7, .10, stationary=False, speed_sample_t=.10)
    assert ctl.leg_moved
    assert base() == pytest.approx(direction*.49)
    assert base(prior=.47) == pytest.approx(direction*.47)
    assert base(requested=.45) == pytest.approx(direction*.45)
    assert base(prior=-.55) is None
    for v in (0., -.01, .12, .24, float('nan')):
        assert base(speed=v) is None
    assert base(left=ctl.launch_stop_reserve_m) is None
