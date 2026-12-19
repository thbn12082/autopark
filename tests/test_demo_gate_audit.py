import math
from types import SimpleNamespace
import pytest

from autopark.lidar.pose_estimator import EstimatorStep, LidarPoseEstimator, TRACKING
from autopark.lidar.pose_config import LocalizerParams
from autopark.safety.c1_guard import Body, blocked_by_c1, check_c1_corridor


def crossing(command, observed, front, rear, neutral=True):
    scan = SimpleNamespace(angles_rad=[0., math.pi], ranges_m=[front, rear])
    out = SimpleNamespace(target_speed=command, target_steer=0., distance_to_end=.5)
    state = SimpleNamespace(speed=observed, steer=0.)
    return blocked_by_c1(scan, SimpleNamespace(as_tuple=lambda:(0., 0., 0.)),
                         Body(-.10,.30,.10,.20), out, state, latency_s=.25, decel_mps2=.6, neutral_feedback=neutral)


@pytest.mark.parametrize("direction", [-1, 1])
def test_separate_coasting_and_commanded_corridors(direction):
    # Vật cách cản 18 cm ở chiều trôi chậm, ngoài vùng dừng 13,53 cm.
    def blocked(near_cmd, near_coast, speed=.02):
        front, rear = ((near_cmd,near_coast) if direction==1 else (near_coast,near_cmd))
        return crossing(direction*.20,-direction*speed,.30+front,.10+rear)
    assert not blocked(1., .18)
    front, rear = ((1.30, .28) if direction == 1 else (.48, 1.10))
    assert crossing(direction*.20, -direction*.02, front, rear, neutral=False)
    assert blocked(1., .12)                 # Vẫn chặn ngay phía đang trôi.
    assert blocked(.18, 1.)                 # Vẫn chặn ở chiều muốn chạy.
    assert blocked(1., .18, speed=.22)       # Trôi nhanh làm tăng quãng dừng.
    assert blocked(math.nan, 1.) and blocked(1., math.nan)


def test_c1_stop_log_distinguishes_coverage_from_obstacles():
    mount = SimpleNamespace(as_tuple=lambda: (0., 0., 0.))
    body = Body(-.10, .30, .10, .20)
    out = SimpleNamespace(target_speed=.20, target_steer=0., distance_to_end=.5)
    observed = SimpleNamespace(speed=0., steer=0.)

    def check(angles, ranges):
        scan = SimpleNamespace(angles_rad=angles, ranges_m=ranges)
        return check_c1_corridor(scan, mount, body, out, observed, latency_s=.25, decel_mps2=.6)

    assert check([], []).code == "C1_SCAN_INVALID"
    missing = check([math.pi], [1.])
    assert missing.code == "C1_SCAN_COVERAGE" and "trước mũi" in missing.message
    ahead = check([0.], [.46])
    assert ahead.code == "C1_LOOKAHEAD" and "x=+46.0" in ahead.message
    inside = check([.01], [.39])
    assert inside.code == "C1_OBSTACLE" and "x=+39.0" in inside.message
    assert check([0.], [.60]) is None


def test_start_latency_after_initialization():
    # Chỉ thử hàm quyết định trên lịch sử xác định và cùng đồng hồ.
    est = object.__new__(LidarPoseEstimator)
    est.state = TRACKING
    est.params = LocalizerParams()
    est.anchor = object()
    est.history = []
    for n in range(8):
        t=n*.1
        warm=n<3
        est.history.append(EstimatorStep(n,t,state=TRACKING, a_window="init" if warm else "track",
              decision="INIT" if n<2 else "OK", check_used=not warm, t_done=t+(.22 if warm else .035)))
    times=[s.t for s in est.history]
    assert any("chậm" in p for p in est.health(.7,times)[0])
    assert not est.health(.7,times,tracking_latency=True)[0]
    # Mất một vòng kiểm chéo thì chưa được bỏ qua độ trễ khởi tạo.
    est.history[-1].check_used = False
    assert any("chậm" in p for p in est.health(.7,times,tracking_latency=True)[0])
    est.history[-1].check_used = True
    valid_done = est.history[-1].t_done
    for invalid in (None, math.nan, est.history[-1].t - .01):
        est.history[-1].t_done = invalid
        assert any("thời gian" in p for p in est.health(.7,times,tracking_latency=True)[0])
    est.history[-1].t_done = valid_done
    # Một vòng tracking bị chậm giữa chuỗi hiện tại vẫn góp vào p95.
    est.history[-2].t_done += .25
    assert any("chậm" in p for p in est.health(.7,times,tracking_latency=True)[0])


def test_coasting_needs_echo_of_current_neutral_commands():
    from collections import deque
    from autopark.application.fsd_vehicle_link import FsdVehicleLink
    tel = SimpleNamespace(last_cmd_seq=65535, speed_ref_mps=0, effort=0, stamp=SimpleNamespace(t=1.0, valid=True))
    link = SimpleNamespace(io=SimpleNamespace(latest=lambda: tel, now=lambda: 1.10),
                           params=SimpleNamespace(max_state_age_s=.25), _neutral_seqs=deque([65535, 0]))
    assert FsdVehicleLink._confirmed_neutral(link)
    tel.stamp.valid = False
    assert not FsdVehicleLink._confirmed_neutral(link)
    tel.stamp.valid = True
    tel.last_cmd_seq = 65534
    assert not FsdVehicleLink._confirmed_neutral(link)
    tel.last_cmd_seq = 0
    tel.stamp.t = .70
    assert not FsdVehicleLink._confirmed_neutral(link)
    tel.stamp.t = 1.0
    link._neutral_seqs.clear()
    assert not FsdVehicleLink._confirmed_neutral(link)
