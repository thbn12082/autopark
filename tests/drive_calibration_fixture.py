"""Đo một bảng trên xe giả, dùng nguyên bảng ấy cho mọi bài kiểm ngoại tuyến."""

from dataclasses import replace
import math

from autopark.application.session import SessionState
from autopark.control.drive_profile import fit_profile
from autopark.domain.types import Pose
from autopark.planning import portfolio
from autopark.planning.cand_maneuver_arcs import CALIBRATION_END, CALIBRATION_INTENT
from autopark.planning.slot_finder import wide_limits
from autopark.transport.protocol import State
from tests.test_fsd_c1_drive import Rig


def measured_on_rig(*, rig=None, compact=False, reverse=False):
    rig = rig if rig is not None else Rig(breakaway=126)
    try:
        s = rig.session
        s.scenario.maneuver = wide_limits(s.scenario.bounds)
        if compact:
            # Giới hạn vùng thao tác, giữ nguyên môi trường quét.
            s.scenario.maneuver = replace(s.scenario.maneuver, area_half_extent_m=1.40)
        sign = -1 if reverse else 1
        s.set_goal_pose(Pose(*rig.start.to_world(sign*CALIBRATION_END, 0.), rig.start.yaw))
        s.set_case_requirements(CALIBRATION_INTENT, s.scenario.goal)
        s.planner_params = portfolio.PortfolioParams(prefer_aligned=True, prefer_reverse_corner=True)
        assert s.plan_sync().ok
        assert s.trajectory.source_id == CALIBRATION_INTENT and s.trajectory.n_cusps == 1
        assert [s.trajectory.points[i].direction for i, _ in s.trajectory.segments] == [sign, -sign]
        assert abs(s.trajectory.length - (2.10 if compact else 2.78)) < .001
        rig.link.parking_demo = True
        rig.link._segment_launch = False
        reports = []
        rig.link.on_trial_end = lambda data, *_: reports.append(data)
        s.start_run()
        for tick in range(2400):
            rig.port.advance(20)
            if tick % 5 == 0:
                rig.scan(process=False)
            if tick % 5 == 2:
                rig.source.pump()
            s.advance(.02)
            if not s.simulating:
                break
        rig.port.advance(200)
        assert s.state == SessionState.COMPLETED, s.stop_reason
        assert rig.truth.distance_to(s.scenario.goal.pose) < .05
        assert abs(rig.truth.heading_error_to(s.scenario.goal.pose)) < math.radians(5)
        assert rig.fw.state == State.DISARMED and not rig.fw.effort_permille
        data, = reports
        assert data["calibration_course"] and data["disarm_ack"] and not data["esp32_via_pi"]
        assert not data["profile_loaded"] and data["imu_pose_updates"] > 0
        return fit_profile(data["localization"], data["motor_feedback"], data["control_trace"],
                           wheelbase_m=data["wheelbase_m"])
    finally:
        rig.close()
