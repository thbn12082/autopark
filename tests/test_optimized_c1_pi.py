"""Đối chiếu trên các đoạn C1 xe thật thay bài tạo tải lăn bằng công thức."""
import json
from math import radians
from pathlib import Path

from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose


def readings(stamp, *, simulated_neutral_ack=False):
    path = Path(__file__).with_name("data") / "c1_drive_20261218.json"
    clip = json.loads(path.read_text(encoding="utf8"))[stamp]
    direction = 1 if next(row[7] for row in clip["rows"] if row[7]) > 0 else -1
    ctl = LidarThrottle.parking((direction,))
    previous_t = previous = expiry = zero_sent = None
    for seq, t, now, sent, x, y, yaw, target, speed, left, nominal, request, board, recorded in clip["rows"]:
        angle = ctl.matched_steer(nominal, request, radians(board))
        same = previous_t == t
        aligned = target != 0. and abs(request-radians(board)) <= radians(3)
        # Log không có phản hồi cho gói 0 do luật mới tạo ra.
        # Ca đối chứng mô phỏng bo xác nhận sau một chu kỳ 20 ms.
        neutral = simulated_neutral_ack and zero_sent is not None and now-zero_sent >= .02
        base = ctl.update(target, speed, left, now, stationary=speed == 0.,
                          neutral_feedback=neutral,
                          launch_sample_t=t if aligned else None, speed_sample_t=t,
                          raw_pose=Pose(x, y, radians(yaw)) if aligned and angle else None,
                          turn_steer=angle, scan_pending=aligned and not speed and now-t > ctl.CURVE_ENTRY_AGE_S)
        proposed = ctl.rolling_level(base, previous, same=same)
        base, level, ttl, mode = ctl.packet(base, proposed, t, sent, same=same, deadline=expiry)
        ttl = ctl.wire_ttl(t, sent, sent, ttl, same=same)
        if ttl is None:
            level, mode = base, "base"
        ctl.commit_packet(t, base, level, mode)
        assert abs(base) <= ctl.throttle_cap
        assert level * target >= 0
        if ttl is not None:
            assert left > (ctl.launch_stop_reserve_m if mode == "launch" else ctl.rolling_stop_reserve_m)
            assert 0 < ttl <= .1 and 0. <= sent-t < ctl.LAUNCH_SAMPLE_GAP_S
            if mode == "launch":
                assert speed == 0 and aligned and abs(level) <= ctl.leg_cap
            else:
                assert mode == "curve" and speed*target > 0
                assert abs(level) <= (ctl.CURVE_CAP if direction < 0 else ctl.FORWARD_CURVE_CAP)
            if same:
                assert previous and abs(level) <= abs(previous) and sent+ttl <= expiry+1e-9
            expiry = sent+ttl
        else:
            assert level == base
        if level:
            zero_sent = None
        elif zero_sent is None:
            zero_sent = sent
        previous_t, previous = t, level if ttl else None
        yield seq, (abs(recorded), abs(level), abs(base), ttl)


def test_reverse_gentle_path_with_strong_correction():
    # Góc đường 9,56°, bo xác nhận 18,51°.
    levels = dict(readings("222359"))
    assert levels[398][0] == .52
    assert .52 < levels[398][1] <= .80
    assert levels[439][3] is None


def test_reverse_brake_room():
    levels = dict(readings("222427"))
    assert levels[764][1] > levels[764][0]
    # Ở 19,8 cm xe vẫn đang bò 4,8 cm/s. Kiểm cả phần bù mới lẫn
    # nhịp tắt bù, thay cho giả định cắt cố định theo số thứ tự lệnh.
    assert .52 < levels[789][1] <= .80 and levels[789][3] is not None
    assert levels[792][3] is None


def test_forward_release_then_recovery():
    levels = dict(readings("222659"))
    assert levels[3367][0] < levels[3367][1] <= .52
    assert levels[3395][0] < levels[3395][1] <= .80
    assert levels[3411][3] is None


def test_delayed_start_on_two_recorded_reverse_trials():
    # Tín hiệu bị hạ về 48% ở ca 20:24:27 và 20:24:42. Đối chiếu
    # trên chính mốc ghi, không suy ra bánh đã quay trong lần đo cũ.
    a = dict(readings("202427"))
    b = dict(readings("202442"))
    assert a[8890][0] == .48 and b[9065][0] == .48
    assert a[8890][3] is None and b[9065][3] is None
    assert b[9064][3] is None  # vòng đầu đã 122 ms
    assert b[9066][1] > .52 and b[9066][3] is not None
    assert any(q[3] for seq,q in a.items() if seq > 8890)
    assert all(q[1] == 0. and q[3] is None for seq,q in b.items() if seq > 9088)
    with_ack = dict(readings("202442", simulated_neutral_ack=True))
    assert any(q[3] for seq,q in with_ack.items() if seq > 9088)


def field_clips():
    # Mỗi lát lưu mã băm log gốc. Cột như readings(), thêm vận tốc
    # dự báo BNO085 đã ghi. Chỉ giữ lệnh đầu mỗi vòng C1 độc lập.
    path = Path(__file__).with_name("data") / "c1_drive_20261219.json"
    return json.loads(path.read_text(encoding="utf8"))


def test_real_approach_and_braking():
    clips = field_clips()
    for key in ("093627", "093647", "093725", "093819", "094054"):
        ctl = LidarThrottle.parking((-1,))
        approach, braking, small = [], [], []
        for row in clips[key]["rows"]:
            seq, stamp, now, sent, x, y, yaw, target, speed, left, nominal, request, board, recorded, imu = row
            angle = ctl.matched_steer(nominal, request, radians(board))
            aligned = target != 0. and abs(request-radians(board)) <= radians(3.)
            pose = Pose(x, y, radians(yaw)) if aligned and (angle or max(abs(request),abs(radians(board))) <= radians(3)) else None
            base = ctl.update(target, speed, left, now, stationary=speed == 0.,
                              launch_sample_t=stamp if aligned else None, speed_sample_t=stamp,
                              turn_steer=angle, raw_pose=pose, predicted_mps=imu,
                              scan_pending=aligned and not speed and now-stamp > ctl.CURVE_ENTRY_AGE_S)
            level = ctl.rolling_level(base, None, same=False) if angle and aligned else base
            base, level, ttl, mode = ctl.packet(base, level, stamp, sent, same=False, deadline=None)
            ttl = ctl.wire_ttl(stamp, sent, sent, ttl, same=False)
            if ttl is None:
                level, mode = base, "base"
            ctl.commit_packet(stamp, base, level, mode)
            assert abs(base) <= .52 and level*target >= 0.
            assert abs(level) <= (.90 if mode == "launch" else .80)
            if abs(level) > .80:
                assert aligned and speed == 0. and left > ctl.launch_stop_reserve_m
                assert 0 < ttl <= .10
            if left <= ctl.rolling_stop_reserve_m:
                assert ttl is None
                braking.append(seq)
            if mode == "curve":
                assert left > ctl.rolling_stop_reserve_m and 0 < ttl <= .10
                assert speed*target > 0. and abs(level) <= .80
                if left < ctl.launch_stop_reserve_m and abs(level) > abs(recorded):
                    approach.append(seq)
                if ctl.curve_raw_mps < .02 and abs(level) > abs(recorded):
                    small.append(seq)
            if ctl.curve_mode == "brake":
                assert level == 0.
            assert mode != "recovery"  # Log cũ thiếu xác nhận riêng về khoảng trống.
        if key in ("093627", "093647", "093725"):
            assert approach
        if key == "093819":
            assert small
        if key in ("093647", "094054"):
            assert braking


def test_direction_from_measured_gyro_and_c1():
    from autopark.control.direction_check import DirectionCheck, RawC1, STOP, WAIT

    def sample(row):
        stamp, x, y, yaw, speed = row
        return RawC1(stamp, Pose(x, y, radians(yaw)), speed)

    clips = field_clips()
    for key in ("093901", "093919"):
        clip = clips[key]
        a, b = sample(clip["a"]), sample(clip["b"])
        args = dict(now=clip["now"], deadline=clip["deadline"], phase="TRACK",
                    moved=True, stationary=False, target_mps=clip["target"],
                    imu_ok=clip["gyro"] is not None, gyro_rad=clip["gyro"])
        state, check = DirectionCheck(1).step(a, b, **args)
        assert state == WAIT and check.until <= clip["deadline"]
        # Lặp mẫu hoặc mất gyro đều không cho phép tiếp tục cấp ga.
        state, again = check.step(a, b, **args)
        assert state == WAIT and check.until == again.until
        assert check.step(a, b, **dict(args, imu_ok=False, gyro_rad=None))[0] == STOP
        assert check.step(a, b, **dict(args, now=check.until))[0] == STOP


def test_last_leg_from_real_cusp():
    from autopark.application.parking_recovery import cusp_continuation
    clips = field_clips()
    for key, expected in (("093708","reverse"), ("093836","forward")):
        proof = clips[key]["proof"]
        pose = Pose.from_dict(clips[key]["stop"])
        assert cusp_continuation(proof, pose, None) == expected
        assert cusp_continuation(dict(proof, disarm_evidence={}), pose, None) is None
        assert cusp_continuation(dict(proof, neutral_confirmed=False), pose, None) is None


def test_real_approach_before_neutral():
    # Giữ cả các nhịp lặp trong lượt 10:22 vì tốc độ lọc vừa tới
    # ngưỡng hãm khi quãng còn lại được dự báo từ cùng vòng C1.
    ctl = LidarThrottle.parking((-1, 1, -1, 1, -1))
    weights = {}
    for row in field_clips()["102200"]["rows"]:
        seq, stamp, now, sent, x, y, yaw, target, speed, left, nominal, request, board, actual, imu = row
        steer = ctl.matched_steer(nominal, request, radians(board))
        aligned = target != 0. and abs(request-radians(board)) <= radians(3)
        pose = Pose(x, y, radians(yaw)) if aligned and steer else None
        base = ctl.update(target, speed, left, now, stationary=speed == 0.,
                          launch_sample_t=stamp if aligned else None, speed_sample_t=stamp,
                          turn_steer=steer, raw_pose=pose, predicted_mps=imu)
        if ctl.approach_weight < 1.:
            assert ctl.turn_extra == 0. and abs(base) <= .52
            weights[seq] = (ctl.approach_weight, abs(base))
        if 6080 <= seq <= 6101:
            assert base == 0. and ctl.curve_mode == "brake"
    assert 0. < weights[6073][0] < weights[6068][0] < 1.
    assert .45 <= weights[6073][1] < weights[6068][1] <= .52


def test_field_v4_brake_and_progress():
    # Dữ liệu lượt 10:22 ngày 19/12, chỉ dùng phản hồi bo đã ghi.
    from types import SimpleNamespace
    from autopark.control.parking_progress import raw_remaining
    from autopark.storage.drive_profile import load_rolling
    clip = field_clips()["102200"]
    ctl = LidarThrottle.parking((-1,1,-1,1,-1))
    ctl.rolling_map = load_rolling(clip["key"])
    assert ctl.rolling_map is not None
    points = [SimpleNamespace(s=x["s_m"], segment=x["segment"], direction=x["direction"],
              pose=Pose(x["x_m"], x["y_m"], x["yaw_rad"])) for x in clip["path"]]
    old_stamp = deadline = prev_level = None
    progress = {}
    actual_neutral = set()
    records = {}
    for row in clip["rows"]:
        seq, stamp, now, sent, x, y, yaw, target, speed, left, nominal, request, board, recorded, imu = row
        pose = Pose(x,y,radians(yaw))
        raw = raw_remaining(points,clip["index"][str(seq)],0,points[-1].s,pose) if target else None
        angle = ctl.matched_steer(nominal,request,radians(board))
        aligned = target and abs(request-radians(board)) <= radians(3.)
        last = next((q for q in reversed(clip["echo"]) if q[0] <= now), None)
        echo = bool(last and last[1] in actual_neutral and last[2]==0.)
        same = stamp == old_stamp
        base = ctl.update(target,speed,left,now,stationary=speed==0.,progress_m=raw,
                          speed_sample_t=stamp,launch_sample_t=stamp if aligned else None,
                          turn_steer=angle,raw_pose=pose if aligned and angle else None,
                          neutral_feedback=echo,predicted_mps=imu,
                          applied_fraction=4*abs(last[2]) if last else None)
        if same and target and stamp in progress:
            assert progress[stamp] == ctl._progress_at
        if target:
            progress[stamp] = ctl._progress_at
        requested = ctl.rolling_level(base,prev_level,same=same) if angle else base
        base,level,ttl,mode = ctl.packet(base,requested,stamp,sent,same=same,deadline=deadline)
        ttl = ctl.wire_ttl(stamp,sent,sent,ttl,same=same)
        if ttl is None:
            level,mode=base,"base"
        else:
            assert 0 < ttl <= .1
            if same:
                assert sent+ttl <= deadline+1e-9 and abs(level) <= abs(prev_level)
            deadline = sent+ttl
        ctl.commit_packet(stamp,base,level,mode)
        prev_level,old_stamp = level if ttl else None, stamp
        if recorded == level == 0:
            actual_neutral.add(seq)
        else:
            actual_neutral.clear()
        records[seq] = (mode, level, raw, ctl.curve_mode)
    assert records[6093][2] > .060 and records[6141][2] < .051
    assert all(records[i][1] == 0 for i in range(6080,6142))
    assert records[6103][3] == "coast"
    assert any(mode=="curve" and .61 < abs(level) <= .80 for mode,level,_,_ in records.values())


def test_real_load_cells_and_vehicle_identity():
    from autopark.storage.drive_profile import load_rolling
    key=field_clips()["102200"]["key"]
    assert load_rolling(None) is None
    model=load_rolling(key)
    assert all(p.count>=3 for p in model.points)
    for angle in (0.,radians(14.),-radians(14.)):
        assert model.lookup(1,.10,angle) < model.lookup(-1,.10,angle)
    # Không lấy quãng trôi lùi thẳng để dùng cho lùi cua lớn.
    assert model.coast_distance(-1,.12,radians(14.),.52) is None


def _v4_launch(clip):
    """Chỉ tính lại lệnh cho dữ liệu đã ghi. Không tạo mẫu bo hay dự báo bánh quay."""
    from autopark.storage.drive_profile import load_rolling
    ctl = LidarThrottle.parking(tuple(clip["path"]))
    ctl.rolling_map = load_rolling(clip["key"])
    stamp0 = last = deadline = None
    for row in clip["rows"]:
        seq, stamp, now, sent, x, y, yaw, target, speed, left, nominal, request, board, old, imu, raw, clear, applied = row
        if now-clip["rows"][0][2] > 2.1:
            break
        steer=ctl.matched_steer(nominal,request,radians(board))
        same = stamp == stamp0
        aligned = target and abs(request-radians(board))<=radians(3)
        base = ctl.update(target,speed,left,now,stationary=speed==0.,progress_m=raw,
                          raw_pose=Pose(x,y,radians(yaw)) if aligned and steer else None,
                          turn_steer=steer,speed_sample_t=stamp,launch_sample_t=stamp if aligned else None,
                          scan_pending=aligned and speed==0. and now-stamp>ctl.CURVE_ENTRY_AGE_S,
                          predicted_mps=imu,confirmed_clear=clear,applied_fraction=applied)
        proposed = ctl.rolling_level(base,last,same=same) if steer and aligned else base
        base,level,ttl,mode=ctl.packet(base,proposed,stamp,sent,same=same,deadline=deadline)
        ttl=ctl.wire_ttl(stamp,sent,sent,ttl,same=same)
        if ttl is None:
            level,mode=base,"base"
        else:
            assert 0.<ttl<=.1
            assert not same or (last is not None and abs(level)<=abs(last) and sent+ttl<=deadline+1e-9)
            deadline=sent+ttl
        assert abs(level) <= (.90 if mode == "launch" else .80) and target*level>=0.
        if abs(level) > .80:
            assert aligned and speed == 0. and not ctl.leg_moved and 0 < ttl <= .1
        ctl.commit_packet(stamp,base,level,mode)
        stamp0,last=stamp,level if ttl else None
        yield seq,(level,ctl.leg_moved,mode,stamp)


def test_reverse_launch_confirmed_twice():
    import pytest
    from autopark.control import ControlStop
    data = field_clips()
    # Dữ liệu đã ghi vẫn đứng yên ở vòng C1 thứ ba. Sau một lần
    # bù hụt đà phải chốt dừng, không phát thêm một lần khởi hành.
    a = {}
    with pytest.raises(ControlStop) as stop:
        a.update(_v4_launch(data["111903"]))
    assert stop.value.code == "C1_NO_PROGRESS" and max(a) == 1944
    assert a[1941][:3] == (-.80, True, "recovery")
    assert not a[1908][1] and not a[1921][1] and a[1926][1]
    assert abs(a[1908][0]) <= .52
    recovery={stamp for _,_,mode,stamp in a.values() if mode=="recovery"}
    assert len(recovery)==1
    b=dict(_v4_launch(data["111950"]))
    assert not any(v[1] for v in b.values())
    assert b[2680][:3] == (-.90, False, "launch")
    assert .60<=abs(b[2682][0])<=abs(b[2681][0])<=abs(b[2680][0])
    assert abs(b[2684][0])<=abs(b[2683][0])<=.52


def test_decelerating_projection():
    from types import SimpleNamespace
    from autopark.control.imu_motion import decel_speed
    rows = {r[0]:r for r in field_clips()["111923"]["rows"]}
    def obs(seq):
        row=rows[seq]
        return SimpleNamespace(t=row[1],pose=Pose(row[4],row[5],radians(row[6])),longitudinal_mps=row[8])
    a,b=obs(2362),obs(2372)
    result=decel_speed(a,b,b.longitudinal_mps,rows[2372][2]-b.t)
    assert b.longitudinal_mps < result < 0.
    assert decel_speed(b,b,b.longitudinal_mps,.1)==b.longitudinal_mps
