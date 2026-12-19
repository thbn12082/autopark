"""Các cửa sổ đo trên sàn 18/12/2026. Không dựng xe giả hoặc mở cổng USB."""
from math import radians
from types import SimpleNamespace

import pytest

from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose
from autopark.application.fsd_vehicle_link import FsdVehicleLink


def test_cung_lui_085341_theo_goc_bo_tren_dung_diem_cong():
    # Lượt 08:53:41, góc danh nghĩa 9,17° nhưng bo đã bẻ tới 18,22°.
    ctl = LidarThrottle.parking((1, -1))
    pts = [SimpleNamespace(s=s, steer=radians(angle), direction=d, segment=i)
           for s,angle,d,i in [(0.,0.,1,0),(.245,0.,1,0),(.245,0.,-1,1),
                               (.41,9.173314,-1,1),(.91,0.,-1,1),(1.38,0.,-1,1)]]
    path = SimpleNamespace(points=pts, segments=[(0,1),(2,5)], rolling_turns=True,
                           reverse_corner_reserve_m=.2252)
    legs, points = ctl.reverse_curve_support(path)
    assert legs == {1} and set(points) == {3}
    link = SimpleNamespace(_parking_path=path, _curve_legs=legs, throttle=ctl,
                           _adjustment_points={1: points})
    link._rolling_bend = lambda a: FsdVehicleLink._rolling_bend(link, a)
    out = SimpleNamespace(target_speed=-.1, distance_to_end=.95823,
                          target_steer=radians(18.133416), index=3, segment=1)
    obs = SimpleNamespace(steer=radians(18.220058))
    assert FsdVehicleLink._curve_window(link, out, obs)
    for change in (dict(index=2), dict(index=4), dict(distance_to_end=.18),
                   dict(target_steer=-obs.steer), dict(target_steer=radians(14))):
        assert not FsdVehicleLink._curve_window(link, SimpleNamespace(**{**vars(out), **change}), obs)
    out.target_steer = obs.steer = pts[3].steer
    assert not FsdVehicleLink._curve_window(link, out, obs)
    obs.speed = -.078
    assert FsdVehicleLink._curve_window(link, out, obs)
    obs.speed = -.12
    assert not FsdVehicleLink._curve_window(link, out, obs)


def test_giu_luc_cung_nho_095530():
    ctl = LidarThrottle.parking((-1,))
    ctl.update(-.1,-.08,.74,.04,stationary=False,speed_sample_t=0.)
    levels = []
    for i,(x,v,steer) in enumerate(((0.,-.0808,-9.9),(-.0074,-.0776,-9.1),
                                    (-.0163,-.0791,-9.2),(-.0238,-.0802,-9.3)),1):
        stamp = i/10
        pose = Pose(x,0.,0.)
        base = ctl.update(-.1,v,.652+x,stamp+.04,stationary=False,speed_sample_t=stamp,
                          launch_sample_t=stamp,raw_pose=pose,turn_steer=radians(steer))
        level = ctl.reverse_curve_fraction(base,-.1,v,radians(steer),.652+x,stamp+.04,stamp,
                                            raw_pose=pose,requested_steer=radians(-9.41),
                                            wide=True,rolling_bend=True)
        levels.append(-level)
    assert levels[0] <= ctl.throttle_cap
    assert all(ctl.throttle_cap < value < ctl.WIDE_REFERENCE for value in levels[1:])
    assert ctl.update(0.,0.,.5,.5,stationary=True) == 0.


def test_giam_bu_dan_khi_mot_vong_c1_nhich_qua_toc_do_dat():
    # 08:52:25, khoảng đo cuối đạt 10,1 cm/s trong khi tốc độ lọc 7,8 cm/s.
    rows = [
        (236.656665, .022528, -.029277, -1.683322, -.058207, 17.818987, 17.403495, .940296),
        (236.756832, .015442, -.030339, -1.981894, -.058121, 17.131438, 17.282906, .933588),
        (236.857361, .007907, -.030593, -2.355012, -.063900, 17.818987, 17.919996, .926160),
        (236.957685, -.000064, -.029332, -2.891871, -.069279, 17.704396, 18.039526, .917993),
        (237.058059, -.010229, -.029620, -3.428484, -.077765, 17.876283, 18.228111, .907690),
    ]
    ctl = LidarThrottle.parking((-1,))
    extra = []
    for stamp,x,y,yaw,v,servo,request,left in rows:
        pose = Pose(x,y,radians(yaw))
        base = ctl.update(-.1,v,left,stamp+.05,stationary=False,speed_sample_t=stamp,
                          launch_sample_t=stamp,turn_steer=radians(servo),raw_pose=pose)
        level = ctl.reverse_curve_fraction(base,-.1,v,radians(servo),left,stamp+.05,stamp,
                                           requested_steer=radians(request),raw_pose=pose,
                                           wide=True,rolling_bend=True)
        assert -ctl.CURVE_CAP <= level <= base
        extra.append(ctl.wide_extra)
    assert 0 < extra[-1] < extra[-2]
    assert ctl.update(0., 0., left, stamp+.08, stationary=True) == 0.


def test_095013_nha_ga_dan_khi_gan_dat_toc_do_trong_cung():
    # Độ dời C1 gốc, tốc độ lọc và góc bo lúc nhả ga 57,4% xuống 51%.
    rows = [
        (53.651802, -.295511, -.035445, 7.472138, -.075282, -13.464508, -13.628604, .673769),
        (53.752104, -.303748, -.036697, 7.995821, -.078537, -13.636396, -13.772286, .666032),
        (53.852569, -.313133, -.037377, 8.485263, -.082424, -13.750987, -13.973702, .656032),
        (53.953110, -.322884, -.039247, 9.027797, -.087865, -14.152058, -14.328397, .646263),
        (54.051030, -.332164, -.040337, 9.645297, -.091085, -14.381241, -14.559847, .636165),
        (54.151447, -.342065, -.040129, 10.292489, -.093405, -14.553128, -14.780686, .626321),
        (54.251616, -.353246, -.041560, 10.981395, -.095698, -15.011494, -15.352306, .615652),
    ]
    ctl = LidarThrottle.parking((-1,))
    # Cửa sổ bắt đầu khi xe đã ở giữa cung, sau pha lấy đà.
    ctl.update(-.1,-.07,.69,53.60,stationary=False,speed_sample_t=53.55)
    values = []
    for stamp,x,y,yaw,v,servo,request,left in rows:
        pose = Pose(x,y,radians(yaw))
        for age in (.05,.07,.09):
            base = ctl.update(-.1,v,left,stamp+age,stationary=False,speed_sample_t=stamp,
                              launch_sample_t=stamp,turn_steer=radians(servo),raw_pose=pose)
            u = ctl.reverse_curve_fraction(base,-.1,v,radians(servo),left,stamp+age,stamp,
                                           requested_steer=radians(request),raw_pose=pose,
                                           wide=True,rolling_bend=True)
            if age == .05:
                values.append(-u)
            assert -u == pytest.approx(values[-1])
    assert .52 < values[5] < values[4] <= ctl.CURVE_CAP
    assert values[6] <= ctl.throttle_cap


def test_lui_cua_phai_phat_hien_hut_da_truoc_khi_qua_15_do():
    # 071341_537c1921, các lệnh 2559, 2564, 2570 và 2571.
    # Giờ vòng C1, giờ lệnh, tâm trục sau, hướng, vận tốc, góc bo, góc đặt, quãng còn lại.
    rows = [
        (309.107903, 309.141042, -.408662, -.043178, 10.2092, -.095883, -14.0375, -14.3593, .328480),
        (309.208283, 309.246741, -.417475, -.043930, 10.5699, -.094058, -14.3812, -14.7014, .319169),
        (309.306291, 309.363244, -.423391, -.044295, 10.9442, -.088633, -14.7250, -15.0723, .311349),
        (309.306291, 309.383999, -.423391, -.044295, 10.9442, -.088633, -14.7250, -15.0728, .309466),
    ]
    ctl = LidarThrottle.parking((-1,))
    levels = []
    for stamp, now, x, y, yaw, v, servo, request, left in rows:
        pose = Pose(x, y, radians(yaw))
        base = ctl.update(-.1, v, left, now, stationary=False, speed_sample_t=stamp,
                          launch_sample_t=stamp, raw_pose=pose, turn_steer=radians(servo))
        level = ctl.reverse_curve_fraction(base, -.1, v, radians(servo), left, now, stamp,
                                           requested_steer=radians(request), raw_pose=pose,
                                           wide=True, rolling_bend=True)
        levels.append(abs(level))
    assert max(levels[:2]) <= ctl.throttle_cap
    assert ctl.throttle_cap < levels[2] <= ctl.WIDE_REFERENCE
    assert levels[3] == pytest.approx(levels[2])  # cùng vòng C1 không được tích lũy thêm


def test_lui_gan_dich_chi_nha_phan_bu_sau_hai_khoang_do():
    # 071418_d3897437, các lệnh 2895 đến 2930 lúc tiếp cận đích.
    # Giờ vòng C1, giờ lệnh, tâm trục sau, hướng, vận tốc, quãng còn lại, ga đã phát.
    rows = [
        (345.775650, 345.802504, -.333687, -.037665, 4.0394, -.067392, .152561, -.502608),
        (345.875944, 345.904340, -.343334, -.037371, 4.1952, -.074444, .143066, -.495556),
        (345.976474, 346.025140, -.353207, -.037715, 4.4534, -.082567, .131144, -.487433),
        (346.076812, 346.123211, -.364404, -.037697, 4.7819, -.091423, .119861, -.478577),
        (346.174779, 346.204547, -.376859, -.039387, 5.0831, -.099572, .108841, -.470428),
        (346.275162, 346.323036, -.389943, -.041522, 5.5168, -.110099, .093245, -.459901),
        (346.375593, 346.423722, -.402751, -.039941, 5.6907, -.117485, .079910, -.413694),
        (346.473551, 346.502423, -.412008, -.039732, 5.8706, -.119009, .071823, -.393541),
    ]
    ctl = LidarThrottle.parking((-1,))
    for i, (stamp, now, x, y, yaw, speed, remaining, sent) in enumerate(rows):
        level = ctl.update(-.07, speed, remaining, now, stationary=False, speed_sample_t=stamp,
                           launch_sample_t=stamp, raw_pose=Pose(x, y, radians(yaw)))
        if i == 0:
            continue  # cửa sổ bắt đầu khi xe đã lăn
        assert 0 <= ctl.approach_trim <= ctl.REVERSE_ROLL_BIAS
        assert level == pytest.approx(sent + ctl.approach_trim, abs=2e-6)
        assert (ctl.approach_trim > 0.) == (3 <= i <= 5)


@pytest.mark.parametrize("side", [-1, 1])
def test_mat_da_khi_vua_vao_cung_lui_100325(side):
    # Dấu mốc C1, thời điểm gửi, x, y, hướng, tốc độ lọc, góc bo, góc đặt, quãng còn lại.
    # Dòng thứ ba và thứ năm là các nhịp đọc lại cùng vòng, không phải mẫu mới.
    rows = [
        (293.833811, 293.909465, .312970, -.040617, .937890, -.126414, -11.917522, -11.766052, 1.706953),
        (293.934297, 293.985241, .304425, -.040359, 1.384934, -.115320, -11.688339, -12.321197, 1.701273),
        (293.934297, 294.085207, .304425, -.040359, 1.384934, -.115320, -12.204001, -12.109487, 1.689767),
        (294.034611, 294.106789, .294983, -.039305, 1.793967, -.104952, -12.146705, -12.108779, 1.690543),
        (294.034611, 294.165281, .294983, -.039305, 1.793967, -.104952, -12.948846, -13.188928, 1.684245),
        (294.135169, 294.188355, .288579, -.039219, 2.129551, -.094444, -13.235325, -13.097367, 1.686214),
        (294.135169, 294.270052, .288579, -.039219, 2.129551, -.094444, -13.006142, -13.036114, 1.678516),
        (294.135169, 294.289287, .288579, -.039219, 2.129551, -.094444, -13.063438, -14.148686, 1.676501),
        (294.235410, 294.309241, .284536, -.039107, 2.473216, -.051955, -13.063438, -13.933970, 1.682929),
    ]
    ctl = LidarThrottle.parking((-1,))
    ctl.update(-.1, -.12, 1.76, 293.79, stationary=False, speed_sample_t=293.74)
    values = []
    for stamp, now, x, y, yaw, v, servo, request, left in rows:
        pose = Pose(x, side*y, radians(side*yaw))
        angle = radians(side*servo)
        base = ctl.update(-.1, v, left, now, stationary=False, speed_sample_t=stamp,
                          launch_sample_t=stamp, raw_pose=pose, turn_steer=angle)
        sent = ctl.reverse_curve_fraction(base, -.1, v, angle, left, now, stamp,
                                          previous=-values[-1] if values else None, raw_pose=pose,
                                          requested_steer=radians(side*request), wide=True, rolling_bend=True)
        values.append(-sent)
    assert max(values[:5]) <= ctl.throttle_cap
    assert ctl.throttle_cap < values[5] <= ctl.WIDE_REFERENCE
    assert values[6] <= values[5]
    assert values[7] <= ctl.throttle_cap
    assert ctl.throttle_cap < values[8] <= ctl.WIDE_REFERENCE
