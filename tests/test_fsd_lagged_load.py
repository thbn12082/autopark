"""Hồi quy ngoại tuyến cho tải truyền động có trễ và kẹt lại."""
from dataclasses import dataclass
import math

import pytest

from autopark.application import fsd_vehicle_link
from autopark.application.session import SessionState
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import ParkingGoal, Pose
from autopark.planning import cand_maneuver_arcs as arcs
from autopark.planning.slot_finder import wide_limits
from autopark.planning.trajectory import build_trajectory
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.firmware_model import FirmwareInputs
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import CFG, Rig


@dataclass
class Motor:
    # Ngưỡng và tải quy đổi về đơn vị effort ‰ của bo giả.
    static: float
    rolling: float
    corner: float = 0.
    torque: float = 0.
    v: float = 0.
    starts: int = 0
    stalls: int = 0

    def step(self, effort, steer=0.):
        # Bước 10 ms. Lực kéo và vận tốc có hai độ trễ riêng.
        self.torque += .10 * (abs(effort) - self.torque)
        weight = min(1., max(0., (abs(math.degrees(steer))-15.)/7.))
        drag = self.corner * weight
        if self.v == 0.:
            if self.torque < self.static + drag:
                return 0.
            self.starts += 1
        # Lực cản lớn hơn lực kéo làm mất đà hữu hạn.
        # Khi vận tốc về 0 phải thắng lại ma sát tĩnh.
        equilibrium = (self.torque - self.rolling - drag) / 1000
        self.v = max(0., self.v + .07 * (equilibrium - self.v))
        if self.v == 0.:
            self.stalls += 1
        return self.v


class LoadRig(Rig):
    def __init__(self, motor):
        self.motor = motor
        self.history = []
        super().__init__(-.50, scan_seed=0)
        self.link.parking_demo = True

    def _tick(self, ms):
        u = self.fw.effort_permille
        a = self.fw.steer_ref_mrad / 1000
        assert -175 <= u <= 0  # Chỉ kiểm chặng lùi.
        self.peak = max(self.peak, abs(u))
        self.efforts.append(u)
        self.velocity = -self.motor.step(u, a)
        gyro = 0
        if self.truth is not None:
            yaw = self.truth.yaw
            self.truth = integrate_bicycle(
                self.truth, self.velocity, a, .01, CFG.wheelbase)
            gyro = round(math.remainder(self.truth.yaw-yaw, math.tau)*100000)
            self.x += self.velocity*.01
        if u or self.history:
            self.history.append((u, a, -self.x, -self.velocity))
        return FirmwareInputs(steer_valid=True, steer_mrad=self.fw.steer_ref_mrad,
                              speed_valid=False, imu_valid=True, gyro_z_mrad_s=gyro)


def test_frozen_first_second_0848():
    # Dốc đầu và mốc đạt 175‰ xấp xỉ nhật ký 08:48.
    # Chạy cùng một chuỗi effort để tách tải khỏi bộ điều khiển.
    light = Motor(145, 30)
    heavy = Motor(174, 150)
    blocked = Motor(176, 150)
    distances = []
    for m in (light, heavy, blocked):
        x = 0.
        trace = []
        for i in range(100):
            u = min(30*(i+1), 150 + 5*min(5, max(0, (i-4)//10)))
            x += .01*m.step(-u)
            trace.append(x)
        distances.append(trace)
    easy, late, jam = distances
    assert easy[-1] > .070
    assert late[-1] == pytest.approx(.00392, abs=.0008)
    assert late[-1]-late[89] == pytest.approx(.00198, abs=.0004)
    assert late[-1] < .005 and heavy.starts == 1
    assert jam == [0.]*100 and blocked.starts == 0


@pytest.mark.parametrize('static,rolling,corner,expected', [
    (145, 25, 0, 'complete'),
    (165, 40, 0, 'complete'),
    (165, 138, 0, 'restall'),
    (176, 40, 0, 'blocked'),
    (145, 25, 35, 'complete'),
    (145, 25, 165, 'restall'),
])
def test_reverse_load_envelope(monkeypatch, static, rolling, corner, expected):
    # Giữ bo giả và dùng nhánh điều khiển đỗ thích nghi.
    monkeypatch.setattr(fsd_vehicle_link, 'FirmwareSerialLoopback', (),
                        raising=False)
    m = Motor(static, rolling, corner)
    r = LoadRig(m)
    try:
        s = r.session
        if corner:
            # Đủ đoạn thẳng để xác nhận lăn trước khi vào cung.
            p = r.start
            path = [(p, -1, 0.)]
            for i in range(55):
                a = math.radians(23) if i >= 16 else 0.
                p = integrate_bicycle(p, -.1, a, .1, CFG.wheelbase)
                path.append((p, -1, a))
            s.scenario.goal = ParkingGoal(p)
            s.trajectory = build_trajectory(path, p, CFG, .12, .08)
        r.run()  # Bao gồm kiểm gói, TTL, IMU giả và DISARM.
        assert r.link.throttle.adaptive_parking
        rows = [a for a in r.link.command_rows if a['sent']]
        packets = FrameParser().feed(b''.join(r.port.written))
        sent = {p.sequence: p for p in packets if isinstance(p, Command) and p.enable}
        rolling_seen = False
        for a in rows:
            if a['kind'] != 'TRACK':
                continue
            u = sent[a['seq']].speed_mm_s
            assert -175 <= u <= 0
            if a['obs_speed_mps'] < -.01:
                rolling_seen = True
            if rolling_seen:
                assert 'khởi hành' not in a['note']
                assert u >= (-165 if corner else -130)
        if corner:
            assert any(abs(a) >= math.radians(21) and x > .10
                       for _, a, x, _ in r.history)
        if expected == 'complete':
            assert s.state == SessionState.COMPLETED, s.stop_reason
            assert r.truth.distance_to(s.scenario.goal.pose) < .05
            assert m.starts == 1
        else:
            assert s.state == SessionState.STOPPED, s.stop_reason
            assert 'C1_NO_PROGRESS' in {e.code for e in s.safety_events}
            k = next(i for i, a in enumerate(rows) if a['kind'] == 'STOP')
            assert not any(a['kind'] == 'TRACK' for a in rows[k:])
            if expected == 'blocked':
                assert r.peak == 175 and r.x == 0. and m.starts == 0
                assert rows[k]['t_session'] <= 1.02
            else:
                assert m.starts == 1 and m.stalls == 1
                assert -r.x > .005 and m.v == 0.
                assert any(u < 0 and v == 0. and x > .005
                           for u, _, x, v in r.history)
    finally:
        r.close()


@pytest.mark.parametrize("entry,static,rolling,passes", [
    (False, 174.5, 90, False),   # Đối chứng nấc 2 điểm như trước.
    (True, 174.5, 90, True),
    (True, 174, 150, False),     # Đã nhích nhưng không đủ tốc độ duy trì.
    (True, 176, 55, False),      # Kẹt cứng phải dừng trong hạn cũ.
])
def test_late_start_on_real_goal(entry, static, rolling, passes):
    # Đích 08:48. C1 tổng hợp 10 Hz, trễ 40 ms. Không lấy vị trí thật để bám.
    rig = LoadRig(Motor(static, rolling))
    try:
        session, link = rig.session, rig.link
        link._segment_launch = False
        goal = Pose(*rig.start.to_world(-.53289, .423549), rig.start.yaw - math.radians(85.239))
        session.scenario.goal = ParkingGoal(goal)
        session.scenario.maneuver = wide_limits(session.scenario.bounds)
        params = arcs.ArcParams("reverse_entry", min_leg_m=LidarThrottle().launch_stop_reserve_m)
        session.trajectory = arcs.plan_reverse_adjustment(
            rig.start, goal, CFG, [], session.scenario.bounds, params).trajectory
        link.on_trial_end = lambda *_: None
        session.start_run()
        if not entry:
            link.throttle._entry_open = False
        for i in range(200):
            rig.port.advance(20)
            if i % 5 == 0:
                rig.scan(process=False)
            if i % 5 == 2:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating or -rig.x >= .10:
                break
        trace = link._control_trace
        assert [round(-r["fraction"], 2) for r in trace if r.get("entry_step")] == (
            [.66, .70] if entry else [])
        assert all(-.70 <= r['fraction'] <= 0. for r in trace)
        assert all(0 < r['validity_ms'] <= 100 for r in trace if r['fraction'] < -.52)
        if passes:
            assert session.simulating and -rig.x >= .10
            assert rig.motor.starts == 1 and rig.motor.stalls == 0
            session.request_stop()
            for i in range(55):
                rig.port.advance(20)
                if i % 5 == 0:
                    rig.scan()
                session.advance(.02)
                if not session.simulating:
                    break
        else:
            assert session.state == SessionState.STOPPED and i <= 51
            assert 'C1_NO_PROGRESS' in {e.code for e in session.safety_events}
            assert -rig.x < .01
            if static > 175:
                assert rig.x == 0 and rig.motor.starts == 0
        rig.port.advance(180)
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
    finally:
        rig.close()
