import pytest

from autopark.control import ControlStop
from autopark.control.lidar_throttle import LidarThrottle


def test_preset_va_gioi_han_ga():
    ctl = LidarThrottle()
    assert ctl.update(0, 0, 0.01, 0, stationary=True) == 0
    assert 0 < ctl.update(1, 0, 1, 0.05, stationary=True) <= 0.52
    assert ctl.update(1, 0.08, 0.06, 0.10, stationary=False) < 0.45


def test_giu_trung_tinh_va_cho_doi_chieu():
    ctl = LidarThrottle()
    assert ctl.update(0.12, 0, 1, 0, stationary=True) > 0
    assert ctl.update(0.12, 0.08, 0.02, 0.05, stationary=False) == 0
    assert ctl.update(0.12, 0.04, 0.04, 0.10, stationary=False) == 0
    assert ctl.update(0, 0, 0.02, 0.15, stationary=True) == 0
    assert ctl.update(-0.12, 0, 1, 0.25, stationary=True) == 0
    assert ctl.update(-0.12, 0, 1, 0.40, stationary=True) < 0
    ctl.reset()
    assert ctl.update(0.12, 0, 1, 0, stationary=True) > 0


def test_doan_ke_tiep_cung_chieu():
    ctl = LidarThrottle()
    ctl.update(0.12, 0, 1, 0, stationary=True)
    ctl.update(0.12, 0.08, 0.02, 0.05, stationary=False)
    assert ctl.update(0.12, 0, 1, 0.10, stationary=True) > 0


@pytest.mark.parametrize("direction", [1, -1])
def test_change_needs_neutral_echo_then_fresh_stationary_scan(direction):
    ctl = LidarThrottle(segment_launch=True)
    ctl.update(.1 * direction, 0., .5, 0., stationary=True)
    ctl.update(.1 * direction, .1 * direction, .2, .1, stationary=False)
    ctl.update(0., 0., .015, .3, stationary=True)
    target = -.1 * direction
    assert ctl.may_restart_launch(target)
    assert ctl.update(target, 0., .4, .51, stationary=True, speed_sample_t=.5) == 0
    assert ctl.update(target, 0., .4, .53, stationary=True, speed_sample_t=.5, neutral_feedback=True) == 0
    assert ctl.update(target, 0., .4, .55, stationary=True, speed_sample_t=.5, neutral_feedback=True) == 0
    assert ctl.update(target, 0., .4, .63, stationary=True, speed_sample_t=.6, neutral_feedback=True,
                      launch_sample_t=.6) * direction < 0
    assert not ctl.may_restart_launch(target)


@pytest.mark.parametrize("direction", [1, -1])
def test_doi_chieu_cho_vong_moi_sau_chinh_lai(direction):
    ctl = LidarThrottle.parking((direction, -direction))
    ctl.update(.1 * direction, 0., .5, 0., stationary=True)
    ctl.update(.1 * direction, .08 * direction, .3, .1, stationary=False)
    ctl.update(0., 0., .02, .2, stationary=True)
    ctl.update(0., 0., .4, .3, stationary=True, speed_sample_t=.29, neutral_feedback=True)

    def shift(t, stamp, speed):
        return ctl.update(-.1 * direction, direction * speed, .4, t, stationary=speed == 0.,
                          speed_sample_t=stamp, neutral_feedback=True, launch_sample_t=stamp)

    # Đã đủ thời gian ở ga 0 nhưng mẫu trước khi đổi chiều chưa đủ.
    assert shift(.56, .5, 0.) == 0
    assert shift(.58, .5, 0.) == 0
    assert shift(.62, .6, .0126) == 0
    assert shift(.72, .7, 0.) == 0
    assert shift(.94, .9, 0.) * direction < 0


def test_missing_neutral_echo_stops_before_reversing():
    ctl = LidarThrottle(segment_launch=True)
    ctl.update(.1, 0., .5, 0., stationary=True)
    ctl.update(0., 0., .02, .1, stationary=True)
    assert ctl.update(-.1, 0., .5, .4, stationary=True, speed_sample_t=.38) == 0
    with pytest.raises(ControlStop) as failure:
        ctl.update(-.1, 0., .5, 1.41, stationary=True, speed_sample_t=1.4)
    assert failure.value.code == "C1_REVERSE_WAIT"


@pytest.mark.parametrize("speed, progress", [(0.0, 0.01), (0.08, 0.0)])
def test_kiem_tra_mat_tien_trien(speed, progress):
    ctl = LidarThrottle()
    for tick in range(20):
        ctl.update(0.12, speed, 1 - tick * progress, tick / 20, stationary=speed == 0)
    with pytest.raises(ValueError):
        ctl.update(0.12, speed, 1 - 20 * progress, 1, stationary=speed == 0)


@pytest.mark.parametrize("speed", [float("nan"), float("inf"), -0.04, 0.30])
def test_tu_choi_van_toc_bat_thuong(speed):
    with pytest.raises(ValueError):
        LidarThrottle().update(0.12, speed, 1, 0, stationary=False)


def _at_rest(ctl, t, sample, *, target=.03, distance=.50):
    return ctl.update(target, 0., distance, t, stationary=True, launch_sample_t=sample)


def test_launch_uses_new_pose_only_and_keeps_timeout():
    # Lượt 50 cm đã ghi: bộ bám tại điểm đầu luôn yêu cầu 0,03 m/s.
    ctl = LidarThrottle(launch_cap=.60)
    efforts = [_at_rest(ctl, i / 50, (i // 5) / 10) for i in range(50)]
    assert efforts == pytest.approx([min(.60, .48 + .02 * (i // 5)) for i in range(50)])
    with pytest.raises(ControlStop) as stop:
        _at_rest(ctl, 1., 1.)
    assert stop.value.code == "C1_NO_PROGRESS"
    assert ctl.launch_extra == 0.
    ctl.reset()
    assert _at_rest(ctl, 2., 1.94) == pytest.approx(.48)
    assert _at_rest(ctl, 2.20, 2.19) == pytest.approx(.50)


@pytest.mark.parametrize("sample", [None, float("nan"), -.3, .1])
def test_unusable_time_never_adds_throttle(sample):
    ctl = LidarThrottle()
    assert _at_rest(ctl, 0., sample) == pytest.approx(.48)
    assert _at_rest(ctl, .1, .1) == pytest.approx(.48)


@pytest.mark.parametrize("target,distance", [(-.03, .5), (.03, .1)])
def test_no_extra_launch_in_reverse_or_near_goal(target, distance):
    ctl = LidarThrottle()
    values = [_at_rest(ctl, i / 10, i / 10, target=target, distance=distance) for i in range(6)]
    assert values == pytest.approx([values[0]] * 6)
    assert ctl.launch_extra == 0.


@pytest.mark.parametrize("reason", ["moved", "distance", "zero", "expired", "interrupted", "reverse"])
def test_launch_never_repeats_on_same_run(reason):
    ctl = LidarThrottle(launch_cap=.60)
    _at_rest(ctl, 0., 0.)
    assert _at_rest(ctl, .1, .1) == pytest.approx(.50)
    if reason == "moved":
        ctl.update(.03, .002, .499, .2, stationary=False, launch_sample_t=.2)
    elif reason == "distance":
        _at_rest(ctl, .2, .2, distance=.494)
    elif reason == "zero":
        assert _at_rest(ctl, .2, .2, target=0.) == 0.
    elif reason == "expired":
        _at_rest(ctl, .4, .1)
    elif reason == "interrupted":
        _at_rest(ctl, .4, .4)
    else:
        assert _at_rest(ctl, .2, .2, target=-.03) == 0.
    assert ctl.launch_extra == 0.
    assert _at_rest(ctl, .5, .5) == pytest.approx(.48)
    assert _at_rest(ctl, .6, .6) == pytest.approx(.48)


@pytest.mark.parametrize("limit", [.51, .61, float("nan"), float("inf")])
def test_invalid_separate_launch_limit(limit):
    with pytest.raises(ValueError):
        LidarThrottle(launch_cap=limit)


def test_ordinary_cap_retained_when_not_explicitly_enabled():
    ctl = LidarThrottle(throttle_cap=.50)
    assert max(_at_rest(ctl, i / 10, i / 10) for i in range(9)) == pytest.approx(.50)


def test_boost_clears_in_first_moving_sample_and_never_returns():
    ctl = LidarThrottle(launch_cap=.60)
    for i in range(7):
        _at_rest(ctl, i / 10, i / 10)
    assert ctl.launch_extra == pytest.approx(.12)
    assert ctl.update(.12, .01, .493, .7, stationary=False, launch_sample_t=.7) == pytest.approx(.52)
    assert not ctl.launch_available and ctl.launch_extra == 0
    assert _at_rest(ctl, .8, .8, distance=.49) == pytest.approx(.48)
    assert _at_rest(ctl, .9, .9, distance=.49) == pytest.approx(.48)


@pytest.mark.parametrize("bad_time", [.08, .30])
def test_reverse_launch_skips_stale_or_missing_scan(bad_time):
    ctl = LidarThrottle(segment_launch=True, launch_cap=.60)
    for t in [0., .10]:
        _at_rest(ctl, t, t, target=-.03)
    assert ctl.launch_extra > 0
    _at_rest(ctl, .31, bad_time, target=-.03)
    assert not ctl.launch_available and ctl.launch_extra == 0


def test_reverse_short_leg_still_has_stop_reserve():
    ctl = LidarThrottle(segment_launch=True, launch_cap=.60)
    for tick in range(9):
        value = _at_rest(ctl, tick/10, tick/10, target=-.03, distance=.18)
        assert -.52 <= value < 0 and ctl.launch_extra == 0


def test_small_reverse_measurement_only_waits_while_board_confirms_neutral():
    ctl = LidarThrottle()
    ctl.update(.03, 0., .45, 0., stationary=True)
    assert ctl.update(0., -.017, .02, .1, stationary=False, neutral_feedback=True) == 0.
    assert ctl.update(0., -.017, .02, .2, stationary=False, neutral_feedback=True) == 0.
    with pytest.raises(ControlStop, match="ngược chiều"):
        ctl.update(0., -.017, .02, .42, stationary=False, neutral_feedback=True)
    for target, neutral, speed in ((.03, True, -.017), (0., False, -.017), (0., True, -.15)):
        ctl.reset()
        ctl.update(.03, 0., .45, 0., stationary=True)
        with pytest.raises(ControlStop, match="ngược chiều"):
            ctl.update(target, speed, .25, .1, stationary=False, neutral_feedback=neutral)


def test_small_motion_before_start_permits_assist_only_after_stationary_evidence():
    ctl = LidarThrottle(segment_launch=True)
    ctl.update(.03, .002, .45, 0., stationary=False, launch_sample_t=0.)
    assert ctl.launch_extra == 0
    for t in (.1, .2, .3):
        ctl.update(.03, 0., .45, t, stationary=True, launch_sample_t=t)
    assert 0 < ctl.launch_extra <= .04
    ctl.reset()
    ctl.update(.03, .002, .45, 0., stationary=False, launch_sample_t=0.)
    for t in (.1, .2, .3):
        ctl.update(.03, 0., .44, t, stationary=True, launch_sample_t=t)
    assert ctl.launch_extra == 0 and not ctl.launch_available
