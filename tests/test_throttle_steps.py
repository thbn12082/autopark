"""Verify the actual ESP32 packets in a closed loop with synthetic C1."""
import math
import pytest

from autopark.application.session import SessionState
from autopark.control.drive_math import throttle_step
from autopark.control.lidar_throttle import LidarThrottle
from autopark.domain.types import Pose
from autopark.transport.protocol import Command, FrameParser, State
from tests.test_fixed_map_legs import path_for
from tests.test_fsd_c1_drive import Rig


def test_command_quantization_preserves_bounds_and_sign():
    for i in range(-1000,1001):
        f = i/1000
        level = throttle_step(f)
        assert level == (1 if i >= 0 else -1)*((abs(i)+99)//100)/10
        assert abs(f) <= abs(level) < abs(f)+.10
        assert throttle_step(level) == level
    for invalid in (math.nan, math.inf, -math.inf, 1.01, -1.01):
        with pytest.raises(ValueError):
            throttle_step(invalid)
    for sign in (1,-1):
        assert throttle_step(sign*(.1+.2)) == sign*.3
        assert throttle_step(sign*.300001) == sign*.4
        assert throttle_step(sign*1e-10) == sign*.1


@pytest.mark.parametrize('direction', [1,-1])
def test_boost_only_for_fresh_stopped_pose_and_sufficient_room(direction):
    for left, stamp in ((.05,1.),(.8,.7),(.8,None)):
        ctl = LidarThrottle.parking((direction,))
        v = ctl.update(direction*.03,0.,left,1.,stationary=True,
                       launch_sample_t=stamp,speed_sample_t=stamp)
        base,level,ttl,mode = ctl.packet(v,v,stamp,1.,same=False,deadline=None)
        assert mode == "base" and ttl is None and abs(level) <= ctl.throttle_cap
        assert base == level and abs(throttle_step(level)) <= .6


@pytest.mark.parametrize("sign", [1,-1])
@pytest.mark.parametrize("count", [2,3])
@pytest.mark.parametrize("breakaway", [0,145,150,180,200,225])
def test_launch_90_and_10_percent_steps(sign,count,breakaway):
    rig = Rig((.05 if count==2 else .42)*sign, breakaway=breakaway)
    try:
        link,s = rig.link,rig.session
        link.local_pi = link.parking_demo = True
        link.start_permitted = lambda:True
        link.on_trial_end = lambda *_:None
        s.trajectory = path_for(rig,sign,count)
        s.start_run()
        for i in range(850):
            rig.port.advance(20)
            if i%5 == 0:
                rig.scan()
            s.advance(.02)
            if not s.simulating:
                break
        rig.port.advance(200)
        assert s.state == SessionState.COMPLETED, s.stop_reason
        assert rig.truth.distance_to(s.scenario.goal.pose) <= s.scenario.goal.tolerance_xy
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        assert max(rig.efforts) <= 225 and min(rig.efforts) >= -225
        if breakaway == 225:
            assert max(rig.efforts) == 225 and min(rig.efforts) == -225
        sent = {p.sequence:p for p in FrameParser().feed(b"".join(rig.port.written))
                if isinstance(p,Command) and p.enable}
        assert sent and all(p.speed_mm_s%25 == 0 for p in sent.values())
        starts = {}
        for row in link._control_trace:
            msg = sent[row["seq"]]
            assert msg.speed_mm_s == round(row["fraction"]*250)
            assert abs(msg.speed_mm_s) <= 225
            if abs(msg.speed_mm_s) > 125:
                assert 0 < msg.validity_ms <= 100
            if abs(msg.speed_mm_s) > 200:
                assert row["throttle_mode"] == "launch"
                assert not row["confirmed_rolling"] and row["sample_age_ms"] < 150
            if row["confirmed_rolling"] or row["throttle_mode"] != "launch":
                assert abs(msg.speed_mm_s) <= 200
            if row.get("curve_mode") in ("brake", "coast", "wait_fresh"):
                assert msg.speed_mm_s == 0
            if msg.speed_mm_s and row["segment"] not in starts:
                assert row["throttle_mode"] == "launch" and not row["confirmed_rolling"]
                starts.setdefault(row["segment"],msg.speed_mm_s)
        assert starts == {i:sign*(-1)**i*225 for i in range(count)}
    finally:
        rig.close()


@pytest.mark.parametrize("sign", [1,-1])
@pytest.mark.parametrize("steer", [0.,.28,-.28])
def test_tracking_reaches_80_only_with_confirmed_speed_deficit(sign, steer):
    ctl = LidarThrottle.parking((sign,))
    levels = []
    for i in range(8):
        stamp = .1*i
        left = .8 - .004*i
        speed = .04 if i < 6 else .12
        v = ctl.update(sign*.12,sign*speed,left,stamp,stationary=False,
                       launch_sample_t=stamp,speed_sample_t=stamp,turn_steer=steer,
                       raw_pose=Pose(sign*(.80-left),0.,0.),progress_m=left,applied_fraction=.5)
        proposed = ctl.rolling_level(v,None,same=False)
        base,level,ttl,mode = ctl.packet(v,proposed,stamp,stamp+.01,same=False,deadline=None)
        level = throttle_step(level)
        levels.append(sign*level)
        if abs(level) > .6:
            assert ctl.leg_moved and speed < .12 and mode == "curve" and 0. < ttl <= .1
        ctl.commit_packet(stamp,throttle_step(base),level,mode)
    assert max(levels[:2]) <= .6
    assert max(levels) == .8 and max(levels[6:]) <= .6
    assert ctl.update(sign*.03,sign*.12,.026,.8,stationary=False,
                      speed_sample_t=.8,launch_sample_t=.8,turn_steer=steer) == 0.


@pytest.mark.parametrize("sign",[1,-1])
def test_heavy_rolling_load_reaches_80_on_wire_without_a_second_launch(sign):
    class LoadedRig(Rig):
        def _tick(self,ms):
            # Thêm cản cho xe giả, giữ nguyên thời gian và số đo C1.
            self.velocity *= .70
            return super()._tick(ms)

    r = LoadedRig(sign*.5)
    try:
        link,session = r.link,r.session
        link.local_pi = link.parking_demo = True
        link.start_permitted = lambda:True
        link.on_trial_end = lambda *_:None
        session.start_run()
        for i in range(180):
            r.port.advance(20)
            if i%5 == 0:
                r.scan()
            session.advance(.02)
            assert session.state == SessionState.RUNNING, session.stop_reason
        sent = {m.sequence:m for m in FrameParser().feed(b"".join(r.port.written))
                if isinstance(m,Command) and m.enable}
        rolling = [row for row in link._control_trace if row.get("confirmed_rolling")]
        assert rolling
        full = set()
        for row in rolling:
            msg = sent[row["seq"]]
            assert row["throttle_mode"] != "launch"
            assert 0 < sign*msg.speed_mm_s <= 200
            if sign*msg.speed_mm_s == 200:
                assert 0 < msg.validity_ms <= 100 and row["curve_eligible"]
                full.add(row["sample_t_io"])
        assert len(full) >= 3
    finally:
        r.close()


@pytest.mark.parametrize("sign",[1,-1])
def test_no_motion_at_90_still_stops(sign):
    r = Rig(sign*.5,breakaway=226)
    try:
        r.link.local_pi = r.link.parking_demo = True
        r.link.start_permitted = lambda:True
        r.run()
        assert r.session.state == SessionState.STOPPED
        assert "C1_NO_PROGRESS" in {e.code for e in r.session.safety_events}
        assert r.peak == 225 and r.x == 0.
        assert r.fw.state == State.DISARMED and r.fw.effort_permille == 0
    finally:
        r.close()
