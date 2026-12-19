"""Nhịp thật trên bo giả, kể cả khi Qt không được phục vụ trong 135 ms."""
import math
from threading import Event, get_ident
from time import sleep

import pytest

from autopark.application.fsd_control import FsdControlLoop
from autopark.application.session import SessionState
from autopark.domain.types import ParkingGoal, Pose
from autopark.planning import portfolio
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import Action, Command, FrameParser, Request, State
from tests.test_fsd_c1_drive import Rig
from tests.test_reverse_load_1039 import EarlyLoadRig


def check_end_stop(rig, data):
    """Đối chiếu STOP và DISARM với gói đã ghi ra cổng, cả khi kết thúc bằng DONE."""
    parser = FrameParser()
    frames = parser.feed(b"".join(rig.port.written[-2:]))
    stop, disarm = frames
    assert isinstance(stop, Command) and not stop.enable and stop.speed_mm_s == 0
    assert stop.sequence == data["end_stop_seq"]
    assert isinstance(disarm, Request) and disarm.action == Action.DISARM
    assert disarm.sequence == data["disarm_evidence"]["ack_seq"]


@pytest.mark.parametrize("case", ["paused_ui", "lost_ui", "error", "pause_control"])
def test_control_loop_independent_of_qt(case):
    rig = Rig(.5)
    loop = None
    try:
        session, link = rig.session, rig.link
        link.parking_demo = True
        link._segment_launch = False
        reports, workers = [], set()
        owner = get_ident()
        link.on_trial_end = lambda report, *_: reports.append((get_ident(), report))
        session.start_run()
        advance = session.advance
        started = Event()
        ticks = 0

        def step(dt):
            nonlocal ticks
            workers.add(get_ident())
            ticks += 1
            rig.port.advance(135 if case == "pause_control" and ticks == 13 else 5)
            if ticks % 20 == 0:
                rig.scan()
            if ticks == 14 and case == "error":
                raise RuntimeError("mất vòng điều khiển")
            result = advance(dt)
            if ticks == 10:
                started.set()
            return result

        session.advance = step
        loop = FsdControlLoop(session)
        loop.start()
        assert started.wait(2.)
        loop.pulse()
        sleep(.135 if case != "lost_ui" else .33)
        if case == "paused_ui":
            assert session.state == SessionState.RUNNING
            assert len(link._control_trace) >= 5
            assert rig.fw.state == State.RUNNING
        loop.finish()
        loop.finish()
        assert len(workers) == 1 and owner not in workers
        assert len(reports) == 1 and reports[0][0] == owner
        data = reports[0][1]
        assert not loop.running and data["disarm_ack"]
        check_end_stop(rig, data)
        # Bo giả vẫn phải chạy thêm các nhịp PWM để hạ ga sau ACK.
        rig.port.advance(200)
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        if case == "paused_ui":
            assert 0 < data["control_loop"]["max_send_gap_ms"] < 100
        elif case == "lost_ui":
            assert "không còn phản hồi" in session.stop_reason
        elif case == "error":
            assert session.state == SessionState.FAULT and "mất vòng" in session.stop_reason
        else:
            assert any("COMMAND_TIMEOUT" in row["message"] for row in link.event_rows)
        with pytest.raises(RuntimeError):
            loop.start()
    finally:
        if loop is not None and loop.running:
            loop.finish()
        rig.close()


@pytest.fixture(scope="module")
def fitted_for_turn():
    from tests.drive_calibration_fixture import measured_on_rig
    return measured_on_rig(rig=EarlyLoadRig(.12), compact=True)


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("delay_ticks", [2, 3], ids=["40ms", "60ms"])
def test_reverse_perpendicular_after_calibration(side, fitted_for_turn, request, delay_ticks):
    _perpendicular(side, fitted_for_turn, request, delay_ticks=delay_ticks)


@pytest.mark.parametrize("side", [-1, 1])
def test_reverse_perpendicular_one_cusp(side, request):
    _perpendicular(side, None, request)


def _perpendicular(side, profile, request, *, delay_ticks=2):
    rig = EarlyLoadRig(.12)
    try:
        session = rig.session
        goal = Pose(*rig.start.to_world(.45, side*.65), rig.start.yaw - side*math.pi/2)
        scene = session.scenario
        scene.maneuver = wide_limits(scene.bounds)
        scene.goal = ParkingGoal(goal)
        session.planner_params = portfolio.PortfolioParams(prefer_reverse_corner=True)
        session.set_case_requirements("reverse_entry", scene.goal)
        result = session.plan_sync()
        assert result.ok, result.message
        path = session.trajectory
        assert [path.points[a].direction for a, _ in path.segments] == [1, -1]
        assert path.end_pose.distance_to(goal) < 1e-5
        assert abs(path.end_pose.heading_error_to(goal)) < 1e-5
        rig.link._segment_launch = False
        rig.link.parking_demo = True
        rig.link.drive_profile = profile
        reports = []
        rig.link.on_trial_end = lambda report, *_: reports.append(report)
        session.start_run()
        for n in range(2600):
            rig.port.advance(20)
            if n % 5 == 0:
                rig.scan(process=False)
            if n % 5 == delay_ticks:
                rig.source.pump()
            session.advance(.02)
            if not session.simulating:
                break
        rig.port.advance(200)
        assert session.state == SessionState.COMPLETED, session.stop_reason
        assert rig.truth.distance_to(goal) <= scene.goal.tolerance_xy
        assert abs(rig.truth.heading_error_to(goal)) <= scene.goal.tolerance_yaw
        request.node.user_properties.extend([
            ("xy_cm", round(100*rig.truth.distance_to(goal), 3)),
            ("heading_deg", round(abs(math.degrees(rig.truth.heading_error_to(goal))), 3)),
        ])
        assert len(reports) == 1 and reports[0]["disarm_ack"]
        if profile is not None:
            assert reports[0]["profile_loaded"]
            trace = reports[0]["control_trace"]
            hits = [r for r in trace if r["profile_level"] is not None]
            changes = [r for r in trace if r["profile_trim"]]
            assert hits and changes
            assert all(r["sample_age_ms"] <= 120.000001 for r in hits)
            assert all(r["validity_ms"] <= 100 for r in changes if r["profile_trim"] > 0)
            if delay_ticks == 3:
                # Trước khi có vòng mới, nhịp cuối của vòng cũ đã khoảng 140 ms.
                # Bảng ga chỉ được dùng lại sau khi đã nhận số đo tiếp theo.
                assert any(a["sample_age_ms"] > 120 and b["profile_level"] is not None
                           and b["sample_t_io"] > a["sample_t_io"] for a, b in zip(trace, trace[1:]))
            request.node.user_properties.extend([("hits", len(hits)), ("changes", len(changes))])
        check_end_stop(rig, reports[0])
        assert rig.fw.state == State.DISARMED and rig.fw.effort_permille == 0
        for item in reports[0]["control_trace"]:
            assert -.70 <= item["fraction"] <= .60
            if item["curve"] != "off":
                assert item["fraction"] >= -.66 and item["validity_ms"] <= 100
    finally:
        rig.close()
