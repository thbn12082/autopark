"""Kiểm chặng tiến tới điểm đổi chiều bằng xe giả, không đọc cấu hình hay thiết bị.

Tracker giữ trạng thái bám đường. Xe giả nhận lệnh lái và tốc độ, trả mẫu
C1 và góc quay BNO085. Chấm tư thế thật khi xe dừng trước khi lùi.
"""
from collections import deque
import math
from types import SimpleNamespace

import pytest

from autopark.control.lidar_throttle import LidarThrottle
from autopark.control.tracker import TrackerParams, TrajectoryTracker
from autopark.domain.types import Pose, VehicleState, clamp
from autopark.simulation.vehicle import integrate_bicycle


CFG = SimpleNamespace(wheelbase=.20, width=.16, max_steer=.45,
                      max_steer_rate=math.radians(100.), max_speed=.15, max_decel=.5)
DT = .02
FORWARD = (.49, .65)
REVERSE = (.63, .95)


def _tracker(angle, spans, rolling=False):
    # Dựng đường bằng hình học cung tròn, độc lập với động học xe giả.
    reserve = LidarThrottle().launch_stop_reserve_m
    legs = [(1, spans), (-1, ((.28, -1),))]
    if rolling:
        legs.insert(0, (-1, ((.294, 0),)))
    points, segments = [], []
    pose, s = Pose(0., 0., 0.), 0.
    for direction, pieces in legs:
        first = len(points)
        for length, factor in pieces:
            steer = factor * angle
            count = math.ceil(length / .005)
            ds = direction * length / count
            curvature = math.tan(steer) / CFG.wheelbase
            yaw = curvature * ds
            dx = math.sin(yaw) / curvature if curvature else ds
            dy = (1. - math.cos(yaw)) / curvature if curvature else 0.
            for _ in range(count):
                points.append(SimpleNamespace(pose=pose, s=s, direction=direction, steer=steer, v=.095,
                                              segment=len(segments)))
                pose = Pose(*pose.to_world(dx, dy), pose.yaw + yaw)
                s += abs(ds)
        points.append(SimpleNamespace(pose=pose, s=s, direction=direction, steer=steer, v=0.,
                                      segment=len(segments)))
        segments.append((first, len(points) - 1))

    def segment_points(index):
        a, b = segments[index]
        return points[a:b + 1]

    path = SimpleNamespace(points=points, segments=segments, segment_points=segment_points,
                           n_cusps=len(legs) - 1, rolling_turns=rolling, terminal_brake=None,
                           reverse_corner_reserve_m=reserve if rolling else 0.)
    params = TrackerParams(reverse_load_reserve_m=reserve, stop_distance=.025, hold_final_stop=True)
    return TrajectoryTracker(path, CFG, params)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('calibrated', [True, False], ids=['gain-xe', 'khong-gain'])
@pytest.mark.parametrize('degrees,spans,rolling', [
    (11.57, ((.544, 1),), False),
    (12.09, ((.070, -1), (.816, 1)), False),
    (12.09, ((.080, 0), (.861, 1)), True),
], ids=['cung-deu', 'dao-lai', 'tien-giua-hai-chang-lui'])
def test_forward_cusp(side, calibrated, degrees, spans, rolling):
    tr = _tracker(side * math.radians(degrees), spans, rolling)
    if calibrated:
        tr.forward_gains, tr.reverse_gains = FORWARD, REVERSE
    forward = tr.traj.n_cusps - 1
    cusp = tr.traj.segment_points(forward)[-1].pose
    truth = tr.traj.points[0].pose
    lag = deque([0.] * 5)  # Trễ lái 100 ms.
    speed = steer = 0.
    samples = {}
    braking = False

    def gyro(t0, t1):
        return samples[t0].heading_error_to(samples[t1])

    for i in range(1500):
        t = i * DT
        if i % 5 == 0:
            samples[t] = truth
            tr.turn_sample = (t, truth, speed, steer, gyro)
        out = tr.update(VehicleState(truth, speed, steer, t))
        assert out.phase != 'CUSP_POSE_ERROR', (truth, cusp, out)
        assert abs(out.target_steer) <= CFG.max_steer + 1e-9
        assert abs(out.target_speed) <= .095 + 1e-9
        if out.phase in ('PRESET_STEER', 'STOP_AT_CUSP'):
            assert out.target_speed == 0.
        if out.segment > forward:
            assert braking and speed == out.target_speed == 0.
            assert out.phase == 'STOP_AT_CUSP'
            assert truth.distance_to(cusp) <= tr.p.cusp_xy_tolerance
            assert abs(truth.heading_error_to(cusp)) <= tr.p.cusp_yaw_tolerance
            return
        if out.segment == forward:
            assert out.target_speed >= 0.
            if speed > 0.:
                assert abs(out.target_steer - steer) <= CFG.max_steer_rate * DT + 1e-9
                if out.phase == 'STOP_AT_CUSP':
                    braking = True
            if braking:
                assert out.target_speed == 0.

        steer = out.target_steer
        lag.append(steer)
        delayed = lag.popleft()
        step = CFG.max_decel * DT
        speed += clamp(out.target_speed - speed, -step, step)
        # Xe đối chứng không có bảng hiệu chuẩn đáp ứng đúng góc đặt.
        gains = REVERSE if speed < 0. else FORWARD
        gain = gains[0 if delayed > 0. else 1] if calibrated else 1.
        actual = math.atan(gain * math.tan(delayed))
        truth = integrate_bicycle(truth, speed, actual, DT, CFG.wheelbase)
    pytest.fail('Xe không hoàn tất chặng tiến trước điểm đổi chiều')


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('lateral,yaw', [(.036, 0.), (0., math.radians(6.3))])
def test_forward_cusp_rejects_bad_pose(side, lateral, yaw):
    angle = side * math.radians(11.57)
    tr = _tracker(angle, ((.544, 1),))
    points = tr.traj.segment_points(0)
    for i, point in enumerate(points[:-6]):
        out = tr.update(VehicleState(point.pose, .095, angle, i * .05))
        assert out.segment == 0
    end = points[-1].pose
    bad = Pose(*end.to_world(0., side * lateral), end.yaw + side * yaw)
    t = len(points) * .05
    stop = tr.update(VehicleState(bad, .001, angle, t))
    assert stop.phase == 'STOP_AT_CUSP' and stop.target_speed == 0.
    for stamp in (t + DT, t + 2 * DT):
        out = tr.update(VehicleState(bad, 0., angle, stamp))
        assert out.phase == 'CUSP_POSE_ERROR' and out.segment == 0
        assert out.target_speed == out.target_steer == 0. and not out.done

def test_mirror_weak_gain(monkeypatch):
    """Đổi bên có đáp ứng yếu, giữ cả độ trễ và tốc độ quay của servo."""
    monkeypatch.setitem(globals(), 'FORWARD', FORWARD[::-1])
    monkeypatch.setitem(globals(), 'REVERSE', REVERSE[::-1])
    test_forward_cusp(-1, True, 12.09, ((.080, 0), (.861, 1)), True)
