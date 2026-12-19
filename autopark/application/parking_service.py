"""Ca sử dụng đỗ xe: chọn đích, quyền thao tác và thứ tự chuyển lệnh.

Session sở hữu trạng thái, kế hoạch và chốt an toàn. Dịch vụ này quyết định
thao tác nào được yêu cầu từ một bản đồ C1; cổng không gian làm việc thực hiện
giao tiếp với bộ chọn ô và luồng điều khiển cũ. Không phụ thuộc Qt hay UI.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Literal

from autopark.application.parking_ports import (
    ManualParkingGoal, ParkingCommand, ParkingContext, ParkingEditToken,
    ParkingWorkspacePort, ParkingWorkspaceState,
)
from autopark.application.c1_cases import resolve_case
from autopark.application.session import EDITABLE_STATES, Session, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.domain.sensors import LidarScan
from autopark.domain.types import ParkingMode, Pose, wrap_angle


AFTER_RUN_STATES = (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT)
STOPPABLE_STATES = (SessionState.PLANNING, SessionState.PREPARING_PREVIEW, SessionState.PREVIEW,
                    SessionState.RUNNING, SessionState.STOPPING, SessionState.MANUAL)
MOTION_STATES = (SessionState.RUNNING, SessionState.STOPPING, *AFTER_RUN_STATES)


@dataclass(frozen=True)
class ParkingSelection:
    chosen: int | None = None
    mode: ParkingMode | None = None
    modes: tuple[ParkingMode, ...] = ()
    source: Literal["slot", "manual"] | None = None
    goal: Pose | None = None


@dataclass(frozen=True)
class ParkingPermissions:
    can_find: bool
    can_edit: bool
    can_plan: bool
    can_preview: bool
    can_run: bool
    can_stop: bool
    can_prepare: bool


@dataclass(frozen=True)
class ParkingStatus:
    state: SessionState
    drive_mode: DriveMode
    workspace: ParkingWorkspaceState
    selection: ParkingSelection
    permissions: ParkingPermissions
    sensor_pose: Pose
    simulated_vehicle: Pose | None


class ParkingService:
    """Điều phối một Session và một cổng; mỗi lệnh đều đọc lại quyền hiện tại."""

    def __init__(self, session: Session, workspace: ParkingWorkspacePort):
        self.session = session
        self.workspace = workspace
        self._goal_context: ParkingContext | None = None
        self._observed_goal: Pose | None = None
        self._case_token = None
        self._case_label = ""
        self._case_key = None

    def _selection(self, state: ParkingWorkspaceState) -> ParkingSelection:
        goal = self.session.scenario.goal.pose
        index = state.chosen if state.context is not None else None
        mode, modes = None, ()
        if index is not None and 0 <= index < len(state.candidates):
            candidate = state.candidates[index]
            modes = candidate.modes
            if modes:
                mode = modes[state.mode_index % len(modes)]
                expected = candidate.slot.goal_pose(self.session.cfg, mode, self.session.scenario.start.yaw)
                if goal != expected:
                    index, mode, modes = None, None, ()
            else:
                index = None
        else:
            index = None
        marker = state.manual_goal
        if (state.context is not None and state.context == self._goal_context
                and goal != self._observed_goal and index is None):
            marker = ManualParkingGoal(state.context, goal)
            self.workspace.remember_manual_goal(marker)
        self._goal_context, self._observed_goal = state.context, goal
        manual = marker is not None and state.context is not None and marker.context == state.context and marker.pose == goal
        if index is not None:
            self.workspace.remember_manual_goal(None)
        source = "slot" if index is not None else "manual" if manual else None
        return ParkingSelection(index, mode, modes, source, goal if source else None)

    def sensor_pose(self) -> Pose:
        """Điểm LiDAR vẫn thuộc xe tham chiếu khi xe ảo chạy hoặc xem trước."""
        session = self.session
        if session.drive_mode == DriveMode.SIM or session.state == SessionState.PREVIEW:
            return session.scenario.start
        if session.state in MOTION_STATES and session.world is not None:
            return session.world.state.pose
        return session.scenario.start

    def simulated_vehicle(self, preview_index: int) -> Pose | None:
        session, preview = self.session, self.session.preview
        if session.state == SessionState.PREVIEW and preview is not None and preview.states:
            return preview.states[min(preview_index, len(preview.states) - 1)].pose
        if session.drive_mode == DriveMode.SIM and session.world is not None and session.state in MOTION_STATES:
            return session.world.state.pose
        return None

    def status(self) -> ParkingStatus:
        state = self.workspace.read()
        selection = self._selection(state)
        st = self.session.state
        mapped = state.context is not None
        editable = st in EDITABLE_STATES
        can_edit = editable and not state.busy and mapped
        ready = st == SessionState.READY and not state.busy and mapped
        permissions = ParkingPermissions(
            can_find=(editable or st in AFTER_RUN_STATES) and not state.busy,
            can_edit=can_edit, can_plan=can_edit and selection.source is not None,
            can_preview=ready, can_run=ready, can_stop=st in STOPPABLE_STATES,
            can_prepare=can_edit and state.supports_prepare,
        )
        return ParkingStatus(st, self.session.drive_mode, state, selection, permissions,
                             self.sensor_pose(), self.simulated_vehicle(state.preview_index) if mapped else None)

    def route_token(self):
        """Gắn thao tác chạy với đúng phiên, bản đồ, đích và đường vừa vẽ."""
        session = self.session
        path = session.trajectory
        if (session.state != SessionState.READY or path is None or not path.valid
                or session.path_invalidated or getattr(path, "goal", None) != session.scenario.goal.pose):
            return None
        return self.edit_token(), session.plan_version, id(path)

    def edit_token(self) -> ParkingEditToken:
        state, scenario = self.workspace.read(), self.session.scenario
        bounds = scenario.bounds
        return ParkingEditToken(state.context, state.source_revision, id(self.session.cfg), repr(self.session.cfg),
                                scenario.start, scenario.goal.pose,
                                (bounds.xmin, bounds.ymin, bounds.xmax, bounds.ymax))

    def set_goal(self, x_vehicle_m: float, y_vehicle_m: float, yaw_vehicle_rad: float,
                 *, expected: ParkingEditToken | None = None) -> bool:
        """Đổi đích có chủ ý; Session hủy đường/xem trước cũ trong giao dịch chỉnh."""
        snap = self.status()
        if not snap.permissions.can_edit:
            return False
        token = self.edit_token()
        if token.context is None:
            return False
        if expected is not None and expected != token:
            return False
        try:
            x, y, yaw = (float(v) for v in (x_vehicle_m, y_vehicle_m, yaw_vehicle_rad))
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(v) for v in (x, y, yaw)):
            return False
        pose = snap.sensor_pose
        c, s = math.cos(pose.yaw), math.sin(pose.yaw)
        goal = Pose(pose.x + c*x - s*y, pose.y + s*x + c*y, wrap_angle(pose.yaw + yaw))
        if not self.session.scenario.bounds.contains_point(goal.x, goal.y):
            return False
        applied = False

        def edit() -> None:
            nonlocal applied
            if self.edit_token() != token or not self.status().permissions.can_edit:
                return
            self.session.set_goal_pose(goal)
            self.workspace.clear_slot_selection()
            self.workspace.remember_manual_goal(ManualParkingGoal(token.context, goal))
            applied = True

        self.workspace.edit(edit)
        if applied:
            self._case_token = None
        return applied

    def pick(self, index: int, mode: ParkingMode | str | None = None) -> bool:
        snap = self.status()
        if not snap.permissions.can_edit or not 0 <= index < len(snap.workspace.candidates):
            return False
        modes = snap.workspace.candidates[index].modes
        if not modes:
            return False
        if mode is None:
            next_mode = (snap.workspace.mode_index + 1) % len(modes) if index == snap.workspace.chosen else 0
            mode = modes[next_mode]
        else:
            try:
                mode = ParkingMode(mode)
            except (TypeError, ValueError):
                return False
            if mode not in modes:
                return False
        ok = self.workspace.pick_slot(index, mode)
        if ok:
            self._case_token = None
            self.workspace.remember_manual_goal(None)
        return ok

    def select_slot(self, index: int) -> bool:
        """Chọn trên cảnh giữ kiểu đang hiển thị; API pick vẫn hỗ trợ xoay vòng."""
        snap = self.status()
        if not snap.permissions.can_edit or not 0 <= index < len(snap.workspace.candidates):
            return False
        modes = snap.workspace.candidates[index].modes
        if not modes:
            return False
        mode = snap.selection.mode if snap.selection.mode in modes else modes[0]
        return self.pick(index, mode)

    @property
    def case_label(self):
        if self._case_token is not None and self._case_token == self.edit_token():
            return self._case_label
        return ""

    @property
    def case_key(self):
        return self._case_key if self.case_label else None

    def select_c1_case(self, entry, real):
        """Chọn bài trên bản đồ hiện tại; đổi bài hủy cả đường và đích của bài cũ."""
        status = self.status()
        if (real is None or not status.permissions.can_edit or status.workspace.context is None
                or status.workspace.context.map_id != id(real)):
            return False
        choice = resolve_case(entry, real, self.session.scenario, self.session.cfg,
                              status.workspace.candidates, status.workspace.chosen)
        self._case_token = None
        self.session.set_goal_pose(self.session.scenario.goal.pose)
        self.workspace.clear_slot_selection()
        self.workspace.remember_manual_goal(None)
        applied = False
        if choice.slot_index is not None:
            applied = self.pick(choice.slot_index, choice.mode)
        elif choice.offset is not None:
            p = choice.offset
            applied = self.set_goal(p.x, p.y, p.yaw, expected=self.edit_token())
        if applied:
            slot = status.workspace.candidates[choice.slot_index].slot if choice.slot_index is not None else None
            self.session.set_case_requirements(choice.intent, choice.template, slot)
        self._case_token = self.edit_token()
        self._case_key = entry.key
        self._case_label = choice.message or entry.title
        if not applied and not choice.message:
            self._case_label = f"{entry.title} · chưa đặt được đích trên bản đồ C1."
        return True

    def plan_calibration(self, *, reverse=False) -> bool:
        """Chỉ lập đường từ bản đồ đang xem. Quyền chạy vẫn do FSD xác nhận."""
        from autopark.planning.cand_maneuver_arcs import CALIBRATION_END, CALIBRATION_INTENT
        sc = self.session.scenario
        if not self.status().permissions.can_edit:
            return False
        offset = -CALIBRATION_END if reverse else CALIBRATION_END
        if not self.set_goal(offset, 0., 0., expected=self.edit_token()):
            return False
        self.session.set_case_requirements(CALIBRATION_INTENT, sc.goal)
        return self.request(ParkingCommand.PLAN)

    def plan_straight(self, *, reverse: bool = False) -> bool:
        """Đích 50 cm theo trục xe ban đầu, vẫn phải qua bộ lập và kiểm đường."""
        from autopark.geometry.footprint import check_motion
        sc = self.session.scenario
        offset = -.50 if reverse else .50
        if not self.status().permissions.can_edit:
            return False
        target = Pose(*sc.start.to_world(offset, 0.0), sc.start.yaw)
        if not check_motion(self.session.cfg, sc.start, target, sc.obstacles, sc.bounds).ok:
            return False
        if not self.set_goal(offset, 0.0, 0.0, expected=self.edit_token()):
            return False
        # Ưu tiên đoạn thẳng chính xác trước khi thử lưới. Nghiệm lưới dài
        # 48 cm có thể đạt dung sai đỗ nhưng sai hình học của bài 50 cm.
        self.session.set_case_requirements("reverse" if reverse else "forward", sc.goal)
        return self.request(ParkingCommand.PLAN)

    def request(self, command: ParkingCommand) -> bool:
        """Trả việc đã chuyển yêu cầu; kết quả chạy thật do các chốt Session quyết định."""
        permissions = self.status().permissions
        allowed = {
            ParkingCommand.PLAN: permissions.can_plan, ParkingCommand.PREVIEW: permissions.can_preview,
            ParkingCommand.RUN: permissions.can_run, ParkingCommand.STOP: permissions.can_stop,
            ParkingCommand.PREPARE: permissions.can_prepare,
        }
        if not allowed[command]:
            return False
        self.workspace.execute(command)
        return True

    def find_slots(self, scans: Sequence[LidarScan], root: Path | None = None) -> bool:
        snap = self.status()
        if not snap.permissions.can_find or not scans:
            return False
        if snap.workspace.supports_live_scans:
            if snap.state in AFTER_RUN_STATES:
                self.workspace.return_to_editing()
            return self.workspace.load_live_scans(scans, root)
        if snap.workspace.live_only:
            return False
        return self.load_recordings([self.workspace.record_live_scans(scans, root)])

    def load_recordings(self, paths: Sequence[Path]) -> bool:
        snap = self.status()
        if snap.workspace.live_only or not snap.permissions.can_find or not paths:
            return False
        if snap.state in AFTER_RUN_STATES:
            self.workspace.return_to_editing()
        return self.workspace.load_recordings(paths)
