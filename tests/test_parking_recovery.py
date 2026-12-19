"""Tính lại đường từ tư thế đã dừng, tuyệt đối không tự cấp ga."""
from dataclasses import replace
import math
from types import SimpleNamespace

import pytest

from autopark.application.parking_recovery import ReplanTicket
from autopark.application.vehicle_link import PoseSample
from autopark.domain.types import Pose, VehicleState, ParkingGoal, ParkingSlot
from autopark.transport.protocol import State


def make(**changes):
    board = SimpleNamespace(hello=SimpleNamespace(boot_id=1), now=lambda: 10.)
    stop = Pose(.3, -.1, math.pi/2)
    opts = dict(result=dict(outcome="STOPPED", disarm_ack=True, adaptive_parking=True,
                            leg_directions=(-1,)), events=[dict(action="STOP", code="C1_NO_PROGRESS")],
                context=("pi", 1), board=board, start=Pose(0,0,0),
                end=VehicleState(stop, 0., 0., 9.9), goal=ParkingGoal(Pose(.3,-.6,-math.pi/2),.03,.05),
                slot=ParkingSlot(.3, -.7, -math.pi/2, .45, .32), intent="reverse_entry")
    return ReplanTicket.from_stop(**dict(opts, **changes)), board


@pytest.mark.parametrize("overrides", [
    dict(straight=True), dict(context=None), dict(end=None), dict(start=Pose(.3,-.1,0)),
    dict(result=dict(outcome="STOPPED",disarm_ack=False,adaptive_parking=True)),
    dict(events=[dict(action="STOP",code="USER_STOP")]),
    dict(events=[dict(action="STOP",code="C1_OBSTACLE")]),
    dict(events=[dict(action="STOP",code="C1_NO_PROGRESS"),dict(action="STOP",code="STALE_POSE")]),
])
def test_no_replan_on_intervention_or_uncertain_stop(overrides):
    assert make(**overrides)[0] is None


def test_slot_and_goal_rotate_together():
    t, _ = make()
    goal, slot = t.translated(Pose(0, 0, 0))
    assert goal.pose.x == pytest.approx(-.5)
    assert abs(goal.pose.yaw) == pytest.approx(math.pi)
    assert goal.tolerance_xy == .03 and goal.tolerance_yaw == .05
    assert t.intent == "reverse_entry"
    assert slot.cx == pytest.approx(-.6) and abs(slot.cy) < 1e-9
    assert abs(slot.yaw) == pytest.approx(math.pi) and slot.length == t.slot.length


def test_only_same_stationary_session():
    ticket, board = make()
    board.telemetry_fresh = lambda **_: True
    tel = SimpleNamespace(state=State.DISARMED, fault=0, speed_ref_mps=0, effort=0)
    board.latest = lambda: tel
    conn = SimpleNamespace(connected=True, mode="pi", io=board, driving_allowed=False, autopark_active=False)
    assert ticket.connected(conn, ticket.context)
    assert not ticket.connected(conn, ("pi", 2))
    board.hello.boot_id += 1
    assert not ticket.connected(conn, ticket.context)
    board.hello.boot_id -= 1
    tel.effort = .01
    assert not ticket.connected(conn, ticket.context)
    tel.effort = 0.
    board.now = lambda: 26.
    assert not ticket.connected(conn, ticket.context)
    current = PoseSample(ticket.stop, 11., "lidar_c1_localize", False, longitudinal_mps=0.)
    assert ticket.at_capture(current, 11.1, .25)
    for change in [dict(status="LOST"), dict(simulated=True), dict(t=9.), dict(t=11.2),
                   dict(longitudinal_mps=.03),dict(pose=Pose(.35, -.1, math.pi/2))]:
        assert not ticket.at_capture(replace(current, **change), 11.1, .25)
