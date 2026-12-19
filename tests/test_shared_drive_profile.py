"""Hồi quy bảng ga và phản hồi lái. Không kết nối thiết bị hay ghi vào hồ sơ xe."""

import json
import math

import pytest

from autopark.control.drive_profile import DriveProfile, DrivePoint, fit_calibration, fit_profile
from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.steering_response import MeasuredTurn
from autopark.domain.types import Pose, Obstacle, Bounds
from autopark.planning import cand_maneuver_arcs as arcs
from autopark.storage.drive_profile import load_profile, record_profile, vehicle_key
from tests.test_fsd_c1_drive import CFG


def signals(gain=1.):
    """Tạo riêng đoạn thẳng, cua hai phía, tốc độ và mức ga khác nhau."""
    scans, frames = [], []
    for d in (1, -1):
        for sector in (0, -1, 1):
            for speed in (.06, .10):
                steer = math.radians(12 * sector)
                yaw_rate = gain * speed * d * math.tan(steer) / CFG.wheelbase
                u = .32 + speed + (.02 if d < 0 else 0) + .02*sector
                scans.append(dict(phase="run", decision="WAIT"))
                for i in range(11):
                    dt = i*.1
                    t = len(scans)*.10
                    yaw = dt*yaw_rate
                    radius = d*speed/yaw_rate if yaw_rate else 0.
                    scans.append(dict(phase="run", decision="OK", t_io_scan=t,
                        vehicle_x=radius*math.sin(yaw) if yaw_rate else dt*d*speed,
                        vehicle_y=radius*(1-math.cos(yaw)), vehicle_yaw_deg=math.degrees(yaw)))
                    for j in range(5):
                        frames.append(dict(t_io=t+.02*j, state="RUNNING", fault="NONE",
                            effort=d*u/4, steer_rad=steer, gyro_z_rad_s=yaw_rate))
    return scans, frames


@pytest.mark.parametrize("gain", [.68, .85, 1., 1.1])
def test_gain_uses_vehicle_wheelbase_and_agreeing_gyro(gain):
    scans, frames = signals(gain)
    measured = fit_profile(scans, frames, wheelbase_m=CFG.wheelbase)
    assert measured.steering_gain == gain
    # Nhật ký thiếu chiều dài cơ sở vẫn khớp ga, không suy đáp ứng lái.
    old = fit_profile(scans, frames)
    assert old.steering_gain is None and old.points == measured.points
    for row in frames:
        if row["steer_rad"] < 0 and row["effort"] < 0:
            row["gyro_z_rad_s"] *= .8
    uncertain = fit_profile(scans, frames, wheelbase_m=CFG.wheelbase)
    assert uncertain.steering_gain is None and uncertain.points == measured.points
    result = fit_calibration(scans, frames, wheelbase_m=CFG.wheelbase)
    assert result.steering_issue == "C1 và BNO085 lệch nhau khi lùi phải"


def _crossings(delay, *, mirror=1, reverse_delay=None):
    """Tạo hai lần qua tâm lái, khung bo 20 ms nhận theo nhóm 4 khung."""
    rows = []
    for sign, lag in ((1, delay), (-1, delay if reverse_delay is None else reverse_delay)):
        for tick in range(-20, 31):
            t = tick * 20
            angle = -sign * mirror * math.radians(max(-20, min(20, t*.08)))
            rate = -mirror * max(-.08, min(.08, (t-lag)*.00045))
            index = len(rows)
            rows.append(dict(t_io=20 + .08*(index//4), device_time_ms=1500 + index*20,
                             state="RUNNING", fault="NONE", effort=.11*sign,
                             gyro_z_rad_s=rate, steer_rad=angle))
    return rows


@pytest.mark.parametrize("delay", [0, 40, 80, 100, 140, 160])
@pytest.mark.parametrize("mirror", [-1, 1])
def test_delay_measured_on_both_sweeps(delay, mirror):
    from autopark.control.drive_profile import _frame_times, _steering_delay_ms
    rows = _crossings(delay, mirror=mirror)
    assert _steering_delay_ms(_frame_times(rows), rows) == delay


@pytest.mark.parametrize("bad", ["gap", "glitch", "stopped", "fault", "missing", "one_side",
                                 "flip", "mismatch", "too_long", "no_reverse"])
def test_ambiguous_delay_is_not_used(bad):
    from autopark.control.drive_profile import _frame_times, _steering_delay_ms
    rows = _crossings(100)
    if bad == "gap":
        del rows[20:24]
    elif bad == "glitch":
        rows[22]["gyro_z_rad_s"] = -.04
    elif bad == "stopped":
        rows[22]["effort"] = 0.
    elif bad == "fault":
        rows[22]["fault"] = "LINK"
    elif bad == "missing":
        rows[22]["gyro_z_rad_s"] = ""
    elif bad == "one_side":
        for row in rows[51:]:
            row["steer_rad"] *= -1
            row["gyro_z_rad_s"] *= -1
    elif bad == "flip":
        for row in rows:
            row["gyro_z_rad_s"] *= -1
    elif bad == "mismatch":
        rows = _crossings(100, reverse_delay=40)
    elif bad == "too_long":
        rows = _crossings(180)
    else:
        rows = rows[:51]
    assert _steering_delay_ms(_frame_times(rows), rows) is None


def test_failed_coverage_names_the_missing_leg():
    scans, frames = signals()
    for row in frames:
        if row["effort"] < 0 and row["steer_rad"] > 0:
            row["gyro_z_rad_s"] = None
    with pytest.raises(ValueError, match="Thiếu mẫu ga ổn định · lùi trái$"):
        fit_profile(scans, frames, wheelbase_m=CFG.wheelbase)


@pytest.mark.parametrize("gain", [True, False, "0.7", .64, 1.16, math.nan, math.inf])
def test_reject_invalid_gain(gain):
    with pytest.raises(ValueError):
        DriveProfile(fit_profile(*signals()).points, gain)


@pytest.mark.parametrize("start_ms", [31415, 0xffffff00])
def test_six_frames_arrive_together_without_changing_fit(start_ms):
    # Lượt 11:26 có sáu khung chung giờ nhận dù bo vẫn lấy mẫu mỗi 20 ms.
    scans, frames = signals()
    reference = fit_profile(scans, frames)
    stamped = [dict(row, device_time_ms=(start_ms + round(1000*row["t_io"])) & 0xffffffff)
               for row in frames]
    buffered = []
    for at in range(0, len(stamped), 6):
        batch = stamped[at:at+6]
        buffered.extend(dict(row, t_io=batch[-1]["t_io"]) for row in batch)
    assert fit_profile(scans, buffered) == reference
    # Tách thời gian chỉ phục vụ hiệu chuẩn, giữ nguyên giờ nhận của nhật ký.
    assert buffered[0]["t_io"] == buffered[5]["t_io"]


@pytest.mark.parametrize("defect", ["missing", "duplicate", "reboot", "disagree", "lost"])
def test_packet_delay_cannot_manufacture_board_evidence(defect):
    scans, frames = signals()
    for row in frames:
        row["device_time_ms"] = 2000 + round(row["t_io"]*1000)
    if defect == "missing":
        del frames[8]["device_time_ms"]
    elif defect == "duplicate":
        frames[8]["device_time_ms"] = frames[7]["device_time_ms"]
    elif defect == "reboot":
        frames[8]["device_time_ms"] = 0
    elif defect == "disagree":
        for row in frames[8:]:
            row["t_io"] += .5
    else:
        frames = frames[::5]
    with pytest.raises(ValueError):
        fit_profile(scans, frames)


def test_fit_direction_speed_signed_turn_and_bounds():
    scans, frames = signals()
    profile = fit_profile(scans, frames)
    assert len(profile.points) == 12
    for direction in (1, -1):
        base = .40 if direction == 1 else .42
        for steer in (-1, 0, 1):
            # Dây cung giữa hai lần đo ngắn hơn một chút so với cung tròn.
            assert profile.lookup(direction, .08, math.radians(12*steer)) == pytest.approx(base+.02*steer, abs=1e-5)
    assert profile.lookup(1, .16, 0.) is None
    assert profile.lookup(1, .08, math.radians(25)) is None
    assert profile.lookup(1, math.nan, 0.) is None
    assert fit_profile([row for scan in scans for row in (scan, scan)], frames) == profile
    with pytest.raises(ValueError):
        DriveProfile(tuple(reversed(profile.points)))


@pytest.mark.parametrize("kind", ("stuck", "reverse", "gap", "gyro", "fault", "age", "over", "launch", "missing"))
def test_bad_feedback_does_not_teach(kind):
    scans, frames = signals()
    for row in frames:
        if kind == "fault":
            row["fault"] = "LINK"
        if kind == "reverse":
            row["effort"] *= -1
        if kind == "gyro":
            row["gyro_z_rad_s"] = 0.
        if kind == "launch":
            row["effort"] = math.copysign(.17, row["effort"])
    if kind == "missing":
        frames = frames[:25]
    if kind == "age":
        frames[10]["t_io"] = -1.
    for scan in scans:
        if scan["decision"] == "OK":
            if kind == "stuck":
                scan["vehicle_x"] = 0.
            if kind == "over":
                scan["vehicle_x"] *= 10
            if kind == "gap":
                scan["t_io_scan"] *= 2
    with pytest.raises(ValueError):
        fit_profile(scans, frames)


def test_wide_reverse_does_not_borrow_load_from_tighter_steering():
    points = tuple(DrivePoint(d, math.radians(angle), .040, .44, 8)
                   for d in (1, -1) for angle in (0, 21, -21))
    wide = DrivePoint(-1, math.radians(-10.43), .056, .52, 4)
    bend = DrivePoint(-1, math.radians(-13.84), .040, .64, 12)
    profile = DriveProfile(points + (bend, wide))
    assert profile.lookup(-1, .056, math.radians(-10.5)) == .52
    assert profile.lookup(-1, .040, math.radians(-14)) == .64
    assert profile.lookup(-1, .040, math.radians(-10.5)) is None
    with pytest.raises(ValueError, match="không đơn điệu"):
        DriveProfile(points + (bend, DrivePoint(-1, math.radians(-13.), .056, .52, 6)))


def test_save_only_after_proven_stop(tmp_path):
    scans, frames = signals()
    key = vehicle_key(CFG, "test", "1.13")
    path = tmp_path/"fixture.json"
    data = dict(calibration_course=True, transport="SshSerialPort", esp32_via_pi=True, firmware="1.13",
                vehicle_key=key, outcome="COMPLETED", leg_directions=[1,-1],
                final_estimate=dict(within_goal_and_stopped=True), profile_loaded=False,
                neutral_confirmed=True, disarm_ack=True, end_stop_seq=95,
                disarm_evidence=dict(ack=True, ack_t=15., telemetry_t=15.04, board_state="DISARMED",
                                     fault=0, effort=0., sequences=[96], ack_seq=96, deadline=15.2),
                localization=scans, motor_feedback=frames,
                commands=[dict(kind="TRACK", pose_simulated=0, sent=1, target_speed_mps=v) for v in (.1, -.1)])
    assert record_profile(path, data) == 12
    with pytest.raises(ValueError):
        record_profile(path, {**data, "leg_directions": [-1, 1]})
    expected = fit_profile(scans,frames)
    assert load_profile(tmp_path, key) == expected
    assert load_profile(tmp_path, vehicle_key(CFG, "other", "1.13")) is None
    for edit in (dict(outcome="STOPPED"), dict(neutral_confirmed=False), dict(disarm_ack=False),
                 dict(end_stop_seq=None), dict(transport="FirmwareSerialLoopback"), dict(profile_loaded=True),
                 dict(commands=[dict(kind="TRACK", pose_simulated=1)]), dict(motor_feedback=[])):
        with pytest.raises(ValueError):
            record_profile(path, {**data, **edit})
        assert load_profile(tmp_path, key) == expected
    file = tmp_path/"hieu_chuan"/"bang_ga.json"
    doc = json.loads(file.read_text())
    doc.pop("steering_gain")
    file.write_text(json.dumps(doc))
    assert load_profile(tmp_path, key) == expected
    assert record_profile(path, {**data, "wheelbase_m": CFG.wheelbase}) == 12
    assert load_profile(tmp_path, key).steering_gain == 1.
    doc["steering_gain"] = .2
    file.write_text(json.dumps(doc))
    assert load_profile(tmp_path, key) is None
    doc["steering_gain"] = 1.
    doc["points"][0]["fraction"] = 1.
    file.write_text(json.dumps(doc))
    assert load_profile(tmp_path, key) is None
    file.write_text("bad")
    assert load_profile(tmp_path, key) is None


@pytest.mark.parametrize("direction", [1, -1])
def test_rolling_gain_limited_and_no_duplicate_learning(direction):
    table = fit_profile(*signals())
    drive = LidarThrottle.parking((direction,))
    def tick(t,stamp,x,remaining):
        return drive.update(.10*direction,.11*direction,remaining,t,stationary=False,
                            speed_sample_t=stamp,raw_pose=Pose(x*direction,0.,0.),profile=table)
    tick(0.,0.,0.,.9)
    tick(.1,.1,.011,.889)
    base = tick(.2,.2,.022,.878)
    assert -.020001 <= drive.profile_trim < 0 and 0 < direction*base <= .52
    assert tick(.22,.2,.022,.878) == base
    tick(.35,.2,.022,.878)
    assert drive.profile_level is None and drive.profile_trim == 0.
    tick(.4,.4,.035,.11)
    assert drive.profile_level is None
    assert drive.update(0.,0.,0.,.5,stationary=True,speed_sample_t=.5,profile=table) == 0.


def test_profile_only_on_confirmed_advance():
    profile = DriveProfile(tuple(DrivePoint(direction, math.radians(angle), .1, .51, 10)
                                 for direction in (-1,1) for angle in (-12,0,12)))
    drive = LidarThrottle.parking((1,))
    def tick(t, x):
        return drive.update(.10,.085,1-x,t,stationary=False,speed_sample_t=t,
                            raw_pose=Pose(x,0.,0.),profile=profile)
    tick(.1,0.)
    tick(.2,.008)
    assert tick(.3,.016) <= .52 and 0 < drive.profile_trim <= .02
    tick(.4,.016)
    assert drive.profile_trim == 0.


def test_rolling_table_ignores_transient_crossing():
    # Cua hẹp: một vòng C1 tăng từ khoảng 87 lên 153 mm/s khi vừa lấy đà.
    profile = DriveProfile(tuple(DrivePoint(d, math.radians(a), .12, .44, 10)
                                 for d in (-1, 1) for a in (-21, 0, 21)))
    drive = LidarThrottle.parking((1,))
    for stamp, x, speed in ((0., 0., .08), (.1, .009, .087), (.2, .024, .1532)):
        drive.update(.12, speed, .328-x, stamp, stationary=False, speed_sample_t=stamp,
                     raw_pose=Pose(x, 0., 0.), turn_steer=.36, profile=profile)
    assert drive.profile_trim == 0. and drive.profile_level is None


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("delay_ms", [39, 41, 49, 59])
def test_profile_compares_consecutive_scans_despite_late_last_tick(direction, delay_ms):
    # C1 10 Hz, điều khiển 50 Hz. Lượt 12:04 có các vòng khớp sau 41–49 ms.
    # Ở nhịp thứ năm, tuổi mẫu vượt 120 ms dù không hề mất vòng quét.
    profile = DriveProfile(tuple(DrivePoint(d, math.radians(a), .10, .51, 10)
                                 for d in (-1, 1) for a in (-12, 0, 12)))
    ctl = LidarThrottle.parking((direction,))
    for i in range(8):
        stamp, x = i / 10., .008 * i
        for tick in range(5):
            age = (delay_ms + tick * 20) / 1000
            effort = ctl.update(direction*.10, direction*.08, 1-x, stamp+age,
                                stationary=False, speed_sample_t=stamp, profile=profile,
                                raw_pose=Pose(direction*x, 0., 0.), turn_steer=math.radians(12))
            assert 0 < effort * direction <= .52
            if age > .120 or not i:
                assert ctl.profile_level is None and ctl.profile_trim == 0.
            else:
                assert ctl.profile_level == .51
                if direction > 0:
                    assert 0 < ctl.profile_trim <= .02


@pytest.mark.parametrize("defect", ["gap", "different_pose", "slower_target", "steer", "neutral", "stop"])
def test_late_tick_cannot_bridge_a_broken_pair(defect):
    profile = fit_profile(*signals())
    ctl = LidarThrottle.parking((1,))

    def tick(t, stamp, x, *, demand=.10, steer=0., neutral=False):
        ctl.update(demand, .08, 1-x, t, stationary=False, speed_sample_t=stamp, profile=profile,
                   raw_pose=Pose(x, 0., 0.), turn_steer=steer, neutral_feedback=neutral)

    tick(.05, 0., 0.)
    tick(.07, 0., 0.)
    tick(.15, .10, .008)
    assert ctl.profile_level is not None
    tick(.23, .10, .009 if defect == "different_pose" else .008,
         demand={"slower_target": .07, "stop": 0.}.get(defect, .10),
         steer=math.radians(12) if defect == "steer" else 0., neutral=defect == "neutral")
    assert ctl.profile_level is None and ctl.profile_trim == 0.
    stamp = .30 if defect == "gap" else .20
    tick(stamp+.05, stamp, stamp*.08)
    assert ctl.profile_level is None and ctl.profile_trim == 0.


@pytest.mark.parametrize("direction", (-1,1))
def test_agreement_before_steer_trim(direction):
    control = MeasuredTurn(CFG.wheelbase)
    nominal = math.radians(12)
    yaw_per_m = .68*math.tan(nominal)/CFG.wheelbase
    def angle(a,b):
        return direction*.10*(b-a)*yaw_per_m
    for i in range(10):
        t = i/10
        pose = Pose(.1*t*direction,0.,angle(0,t))
        data = t,pose,direction*.1,nominal,angle
        result = control.correct(data,nominal,direction)
        assert control.correct(data,nominal,direction) == result
    assert nominal < result <= nominal + math.radians(2)
    assert control.correct((1.,pose,.10*direction,nominal,lambda *a: None),nominal,direction) == nominal
    assert control.correct(None,nominal,direction) == nominal


def test_calibration_course_cannot_take_shortcut():
    start = Pose(0.,0.,0.)
    goal = Pose(.10,0.,0.)
    bounds = Bounds(-2.,-2.,2.,2.)
    args = arcs.ArcParams(arcs.CALIBRATION_INTENT)
    obstacle = Obstacle("vách chắn điểm đổi chiều", .95, 0., .05, 1.2, 0.)
    assert not arcs.plan_calibration(start,goal,CFG,[obstacle],bounds,args).ok
    result = arcs.plan_calibration(start,goal,CFG,[],bounds,args)
    assert result.ok and result.trajectory.length == pytest.approx(2.78,abs=.001)
    compact = arcs.plan_calibration(start,goal,CFG,[],Bounds(-1.,-1.,1.40,1.),args)
    assert compact.ok and compact.trajectory.length == pytest.approx(2.10, abs=.001)
    assert not arcs.plan_calibration(start,Pose(.12,0.,0.),CFG,[],bounds,args).ok


@pytest.mark.parametrize("reverse", [False, True], ids=["advance_first", "reverse_first"])
@pytest.mark.parametrize("compact", [False, True])
def test_measured_course_with_steering_drag(compact, reverse):
    from tests.drive_calibration_fixture import measured_on_rig
    from tests.test_reverse_load_1039 import EarlyLoadRig
    profile = measured_on_rig(rig=EarlyLoadRig(.12), compact=compact, reverse=reverse)
    # Hệ số xuất đến hai chữ số thập phân. So trên đơn vị phần trăm
    # để 0,67 và 0,69 cách 0,68 đúng một đơn vị, không vướng số thực.
    assert abs(round(100 * profile.steering_gain) - 68) <= 1
    for sign in (-1, 1):
        assert any(p.steer * sign > math.radians(9) and p.direction == -1 for p in profile.points)
    assert all(p.fraction <= (.52 if p.direction > 0 else .66) for p in profile.points)
