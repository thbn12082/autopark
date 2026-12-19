"""Kiểm thử ngoại tuyến C1 + BNO085, chỉ dùng bo giả."""
from itertools import groupby
from types import SimpleNamespace
import math

import numpy as np
import pytest

from autopark.application import fsd_vehicle_link
from autopark.application.session import SessionState
from autopark.control import ControlStop
from autopark.domain.types import ParkingGoal, VehicleState
from autopark.control.tracker import TrajectoryTracker
from autopark.planning.trajectory import build_trajectory
from autopark.simulation.vehicle import integrate_bicycle
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fsd_c1_drive import Rig, CFG


@pytest.mark.parametrize("sign", [-1, 1])
def test_no_second_start_after_projected_pose_enters_stop_band(sign):
    # 04:36:20, C1 thấy còn 23 mm lúc xe trôi rồi 30,3 mm khi đứng yên.
    rig = Rig(sign * .30)
    try:
        params = rig.session.effective_tracker_params()
        assert params.hold_final_stop
        track = TrajectoryTracker(rig.session.trajectory, CFG, params)
        def sample(remaining, v):
            state = VehicleState(integrate_bicycle(rig.start, sign*(.30-remaining), 0., 1., CFG.wheelbase),
                                 sign*v, 0., 0.)
            return track.update(state)

        # Bộ bám tìm điểm gần nhất trong cửa sổ tiến dần.
        for d in [.30, .20, .10, .04]:
            assert sign * sample(d, .08).target_speed > 0.
        for d, v in [(.023, .072), (.0256, .033), (.0289, .006)]:
            out = sample(d, v)
            assert out.target_speed == 0 and not out.done
        end = sample(.0303, 0.)
        assert end.done and end.target_speed == 0
        assert sample(.04, 0.).target_speed == 0
    finally:
        rig.close()


class DragRig(Rig):
    jam = False

    def _tick(self, ms):
        # Ma sát tĩnh khác nhau theo chiều, không giả lập encoder.
        self.breakaway = 176 if self.jam else (
            175 if self.fw.effort_permille < 0 else 150)
        return super()._tick(ms)


@pytest.fixture
def rig(monkeypatch):
    # Giữ bo giả, bỏ nhánh ưu đãi dành riêng cho loopback.
    monkeypatch.setattr(fsd_vehicle_link, 'FirmwareSerialLoopback', (),
                        raising=False)
    r = DragRig(.30)
    r.link.parking_demo = True
    try:
        yield r
    finally:
        r.close()


def drive(r, legs, fault=None):
    p, path = r.start, []
    for cm, steer in legs:
        d = 1 if cm > 0 else -1
        path.extend((integrate_bicycle(p, d*.1, steer, i/10,
                     CFG.wheelbase), d, steer) for i in range(abs(cm)+1))
        p = path[-1][0]
    s = r.session
    s.scenario.goal = ParkingGoal(p)
    s.trajectory = build_trajectory(path, p, CFG, .10, .07)
    r.jam = fault is not None
    assert r.fw.state == State.DISARMED and r.peak == 0
    s.start_run()
    assert not r.link.reverse_trial and r.link.throttle.adaptive_parking
    for i in range(600):
        r.port.advance(20)
        if i == 26 and fault == 'obstacle':
            r.scanner.extra_segments = np.array([[
                *r.start.to_world(-.205, -.09),
                *r.start.to_world(-.205, .09)]])
        if i % 5 == 0 and not (fault == 'silent' and i >= 26):
            r.scan()
        s.advance(.02)
        if not s.simulating:
            break
    else:
        pytest.fail('Không kết thúc phiên')
    r.port.advance(200)
    assert r.fw.state == State.DISARMED
    assert r.fw.effort_permille == 0
    assert r.io.latest().speed_mps is None
    packets = FrameParser().feed(b''.join(r.port.written))
    sent = {m.sequence: m for m in packets
            if isinstance(m, Command) and m.enable}
    rows = [a for a in r.link.command_rows if a['sent']]
    commands = []
    for a in rows:
        if a['kind'] != 'TRACK':
            continue
        m = sent[a['seq']]
        u = m.speed_mm_s
        commands.append(u)
        assert -175 <= u <= 150
        if abs(u) > 130:
            assert a['phase'] == 'TRACK'
            assert a['obs_speed_mps'] == 0
            assert u*a['target_speed_mps'] > 0
            assert 0 < m.validity_ms <= 100
        if 'chuyển sang' in a['note']:
            assert m.validity_ms <= 100
    assert commands
    return rows, commands


@pytest.mark.parametrize('legs', [
    [(30, 0)], [(-30, 0)], [(27, .12)], [(-28, -.12)],
    [(30, 0), (-25, 0)], [(-30, 0), (25, 0)],
])
def test_drag(rig, legs):
    _, cmd = drive(rig, legs)
    s = rig.session
    assert s.state == SessionState.COMPLETED, s.stop_reason
    goal = s.scenario.goal.pose
    assert rig.truth.distance_to(goal) < .05
    assert abs(rig.truth.heading_error_to(goal)) <= math.radians(5)
    if legs[0][0] > 0:
        assert max(cmd) == 150
    if legs[-1][0] < 0:
        ramp = [-u for u, _ in groupby(cmd) if u < -130]
        assert ramp == list(range(150, 176, 5))
    if len(legs) > 1:
        e = rig.efforts
        k = next(i for i, v in enumerate(e) if v * legs[0][0] < 0)
        assert k >= 20 and e[k-20:k] == [0]*20
        assert max(map(abs, e[:k])) == (150 if legs[0][0]>0 else 175)


@pytest.mark.parametrize('fault', ['stall', 'silent', 'obstacle'])
def test_fail_closed(rig, fault):
    rows, cmd = drive(rig, [(-30, 0)], fault)
    k = next(i for i, a in enumerate(rows) if a['kind'] == 'STOP')
    assert not any(a['kind'] == 'TRACK' for a in rows[k:])
    assert rig.x == 0 and min(cmd) < -130
    assert rig.session.state != SessionState.COMPLETED
    t = rows[k]['t_session']
    if fault == 'stall':
        assert t <= 1.02  # Sai số tối đa một nhịp điều khiển.
        assert 'C1_NO_PROGRESS' in {e.code for e in rig.session.safety_events}
    else:
        assert t <= (.78 if fault == 'silent' else .62)
        assert ('cũ' if fault == 'silent' else 'vật cản') in rig.session.stop_reason


@pytest.mark.parametrize('gap', [False, True])
def test_deadline_and_path_guard(rig, gap):
    r = rig
    r.jam = True
    r.session.start_run()
    for i in range(45):
        r.port.advance(20)
        if i % 5 == 0:
            r.scan()
        r.session.advance(.02)
        if r.fw.effort_permille > 130:
            break
    assert r.fw.effort_permille > 130
    assert r.fw.cmd_validity_ms <= 100
    count = r.io.stats.commands_sent
    if gap:
        r.port.advance(110)
        assert r.fw.state != State.RUNNING
    out = SimpleNamespace(lateral_error=0 if gap else .07, heading_error=0.)
    with pytest.raises(ControlStop, match='gián đoạn' if gap else 'lệch đường'):
        r.link._send_target(0, out, None)
    assert r.io.stats.commands_sent == count
    r.port.advance(550)
    assert r.fw.state == State.DISARMED and r.x == 0


@pytest.mark.parametrize("lost", [False, True])
def test_done_needs_actual_zero_effort_before_session_success(rig, monkeypatch, lost):
    # C1 báo đứng yên sớm. Giữ phản hồi trung tính một vài nhịp hoặc
    # làm mất hẳn để kiểm tra cả trường hợp hết hạn xác nhận.
    link = rig.link
    neutral = link._confirmed_neutral
    blocked = []

    def delayed():
        if link._finish_requested_at is not None:
            age = rig.clock() - link._finish_requested_at
            if lost or age < .08:
                blocked.append(age)
                return False
        return neutral()

    monkeypatch.setattr(link, "_confirmed_neutral", delayed)
    rig.session.start_run()
    for i in range(600):
        rig.port.advance(20)
        if i % 5 == 0:
            rig.scan()
        rig.session.advance(.02)
        if not rig.session.simulating:
            break
    assert blocked and not rig.session.simulating
    assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
    assert link._end_disarmed
    assert all(row["fraction"] == 0 for row in link._control_trace
               if row["t_io"] >= link._finish_requested_at)
    if lost:
        assert rig.session.state != SessionState.COMPLETED
        assert "STOP_NOT_CONFIRMED" in {e.code for e in rig.session.safety_events}
    else:
        assert rig.session.state == SessionState.COMPLETED
        assert rig.clock() >= link._finish_requested_at + .08
