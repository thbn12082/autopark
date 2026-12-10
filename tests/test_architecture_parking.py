"""Kiểm tra ca sử dụng đỗ xe bằng Session và cổng giả, không Qt hoặc thiết bị."""
from dataclasses import replace
import math
from pathlib import Path
import subprocess
import sys

import pytest

from autopark.application.parking_ports import (
    ParkingCommand, ParkingContext, ParkingSlotChoice, ParkingWorkspaceState,
)
from autopark.application.parking_service import ParkingService
from autopark.application.session import Session, SessionError, SessionState
from autopark.application.vehicle_link import DriveMode
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, ParkingGoal, ParkingMode, ParkingSlot, Pose, Scenario, VehicleState
from autopark.planning.trajectory import build_trajectory
from autopark.simulation.rollout import RolloutResult
from autopark.simulation.world import SimWorld


class FakeParkingWorkspace:
    """Cổng trong bộ nhớ; có thể chạy luồng Session thật nhưng chỉ ở nhánh SIM."""

    def __init__(self, session):
        self.session = session
        self.state = ParkingWorkspaceState(ParkingContext(1, id(session.scenario)))
        self.calls = []
        self.accept_edit = True
        self.accept_pick = True
        self.before_edit = None
        self.use_session = False

    def read(self):
        return self.state

    def remember_manual_goal(self, goal):
        self.state = replace(self.state, manual_goal=goal)

    def clear_slot_selection(self):
        self.state = replace(self.state, chosen=None, mode_index=0)

    def edit(self, action):
        if not self.accept_edit:
            return False
        if self.before_edit:
            self.before_edit()
        action()
        return True

    def pick_slot(self, index, mode):
        self.calls.append(("pick", index, mode))
        if not self.accept_pick:
            return False
        candidate = self.state.candidates[index]
        self.session.set_goal_pose(candidate.slot.goal_pose(self.session.cfg, mode, self.session.scenario.start.yaw))
        self.state = replace(self.state, chosen=index, mode_index=candidate.modes.index(mode))
        return True

    def execute(self, command):
        self.calls.append((command.value,))
        if not self.use_session:
            return
        assert self.session.drive_mode == DriveMode.SIM
        if command == ParkingCommand.PLAN:
            self.session.plan_sync()
        elif command == ParkingCommand.PREVIEW:
            self.session.begin_preview()
        elif command == ParkingCommand.RUN:
            self.session.start_run()
        elif command == ParkingCommand.STOP:
            if self.session.state == SessionState.PREVIEW:
                self.session.end_preview()
            else:
                self.session.request_stop()

    def return_to_editing(self):
        self.calls.append(("editing",))
        self.session.reset()

    def load_live_scans(self, scans, root):
        self.calls.append(("live", tuple(scans), root))
        return True

    def record_live_scans(self, scans, root):
        self.calls.append(("record", tuple(scans), root))
        return Path("memory-only.npz")

    def load_recordings(self, paths):
        self.calls.append(("files", tuple(paths)))
        return True


@pytest.fixture
def parking(cfg):
    start = Pose(1., 1., math.pi / 2)
    session = Session(Scenario("Đỗ xe offline", Bounds(-2, -2, 6, 6), start, ParkingGoal(start)), cfg)
    port = FakeParkingWorkspace(session)
    service = ParkingService(session, port)
    yield session, port, service
    session.close()


def install_slots(port):
    port.state = replace(port.state, candidates=(
        ParkingSlotChoice(ParkingSlot(1, 2, math.pi / 2, .7, .5),
                          (ParkingMode.REVERSE_IN, ParkingMode.HEAD_IN)),
        ParkingSlotChoice(ParkingSlot(2, 2, 0, .8, .4), (ParkingMode.PARALLEL,)),
    ))


def test_application_imports_and_executes_without_qt_or_ui():
    script = '''
import importlib.abc
import sys
class NoUI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("PySide6", "autopark.ui")):
            raise AssertionError(fullname)
sys.meta_path.insert(0, NoUI())
from autopark.application.parking_service import ParkingService
from autopark.application.parking_ports import ParkingWorkspaceState
import runpy
namespace = runpy.run_path("tests/test_architecture_parking.py")
from autopark.application.session import Session
from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, VehicleConfig
cfg = VehicleConfig("offline", .19, .14, .06, .06, .5, .3, .3, .6, 1.5)
session = Session(Scenario("offline", Bounds(0, 0, 3, 2), Pose(.5, 1, 0), ParkingGoal(Pose(.8, 1, 0))), cfg)
port = namespace["FakeParkingWorkspace"](session)
service = ParkingService(session, port)
assert service.set_goal(.3, 0, 0)
assert service.status().permissions.can_plan
assert not any(name.startswith(("PySide6", "autopark.ui")) for name in sys.modules)
session.close()
'''
    result = subprocess.run([sys.executable, "-X", "utf8", "-c", script],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_manual_goal_invalidates_plan_and_survives_service_rebuild(parking):
    session, port, service = parking
    assert service.status().selection.goal is None
    assert not service.request(ParkingCommand.PLAN)
    start = session.scenario.start
    session.trajectory = build_trajectory([(start, 1, 0), (Pose(1, 1.2, start.yaw), 1, 0)],
                                          Pose(1, 1.2, start.yaw), session.cfg, .1, .05)
    session.preview = RolloutResult([VehicleState(start, 0, 0, 0)])
    session.state = SessionState.READY
    version = session.plan_version
    assert service.set_goal(.4, -.2, -.3)
    assert session.scenario.goal.pose == Pose(1.2, 1.4, start.yaw - .3)
    assert session.trajectory is None and session.preview is None
    assert session.state == SessionState.EDITING and session.plan_version > version
    assert ParkingService(session, port).status().selection.source == "manual"
    assert service.request(ParkingCommand.PLAN)
    assert port.calls == [("plan",)]


def test_slot_modes_and_external_manual_edits_share_one_selection(parking):
    session, port, service = parking
    install_slots(port)
    assert service.select_slot(0)
    assert service.status().selection.mode == ParkingMode.REVERSE_IN
    assert service.pick(0, ParkingMode.HEAD_IN)
    assert service.select_slot(0)
    assert service.status().selection.mode == ParkingMode.HEAD_IN
    assert service.pick(0)
    assert service.status().selection.mode == ParkingMode.REVERSE_IN
    previous = session.scenario.goal.pose
    assert not service.pick(1, ParkingMode.HEAD_IN)
    assert not service.pick(0, "invalid")
    assert session.scenario.goal.pose == previous
    session.set_goal_pose(Pose(1.3, 1.5, .25))
    snap = service.status()
    assert snap.selection.source == "manual" and snap.selection.chosen is None
    assert service.select_slot(1)
    assert service.status().selection.mode == ParkingMode.PARALLEL
    assert port.state.manual_goal is None


@pytest.mark.parametrize("change", ["map", "scenario", "no_map"])
def test_new_context_does_not_inherit_manual_goal(parking, change):
    session, port, service = parking
    assert service.set_goal(.3, 0, 0)
    if change == "scenario":
        session.replace_scenario(replace(session.scenario), session.cfg)
    context = None if change == "no_map" else ParkingContext(2, id(session.scenario))
    port.state = replace(port.state, context=context)
    snap = service.status()
    assert snap.selection.goal is None and not snap.permissions.can_plan
    assert not service.request(ParkingCommand.PLAN)
    assert not port.calls


@pytest.mark.parametrize("change", ["map", "source", "start", "goal", "config", "bounds"])
def test_stale_edit_token_rejected_without_changing_goal(parking, change):
    session, port, service = parking
    expected = service.edit_token()
    if change == "map":
        port.state = replace(port.state, context=ParkingContext(2, id(session.scenario)))
    elif change == "source":
        port.state = replace(port.state, source_revision=1)
    elif change == "start":
        session.set_start(Pose(.8, .9, .2))
    elif change == "goal":
        session.set_goal_pose(Pose(1.3, 1.4, .2))
    elif change == "config":
        session.cfg = replace(session.cfg, width=.2)
    else:
        session.scenario.bounds = Bounds(-1, -1, 4, 4)
    goal, version = session.scenario.goal.pose, session.plan_version
    assert not service.set_goal(.4, .1, .2, expected=expected)
    assert session.scenario.goal.pose == goal and session.plan_version == version


def test_edit_transaction_checks_context_again_and_respects_session_guard(parking):
    session, port, service = parking
    goal = session.scenario.goal.pose
    port.before_edit = lambda: setattr(port, "state", replace(port.state, source_revision=9))
    assert not service.set_goal(.4, .1, .2)
    assert session.scenario.goal.pose == goal
    port.before_edit = lambda: setattr(session, "state", SessionState.RUNNING)
    assert not service.set_goal(.4, .1, .2)
    session.state = SessionState.EDITING
    port.before_edit = None
    session.close()
    with pytest.raises(SessionError, match="đóng"):
        service.set_goal(.4, .1, .2)
    assert session.scenario.goal.pose == goal


@pytest.mark.parametrize("goal", [(math.nan, 0, 0), (0, math.inf, 0), (0, 0, math.nan),
                                  (100, 100, 0), ("không hợp lệ", 0, 0)])
def test_invalid_goal_never_reaches_edit(parking, goal):
    session, port, service = parking
    previous, version = session.scenario.goal.pose, session.plan_version
    port.before_edit = lambda: pytest.fail("Đích không hợp lệ không được vào giao dịch chỉnh")
    assert not service.set_goal(*goal)
    assert session.scenario.goal.pose == previous and session.plan_version == version


@pytest.mark.parametrize("state", [SessionState.PLANNING, SessionState.PREPARING_PREVIEW,
                                  SessionState.PREVIEW, SessionState.RUNNING, SessionState.STOPPING,
                                  SessionState.MANUAL])
def test_active_states_block_stale_commands_but_allow_stop(parking, state):
    session, port, service = parking
    install_slots(port)
    assert service.set_goal(.3, 0, 0)
    session.state = state
    port.state = replace(port.state, supports_prepare=True)
    for command in (ParkingCommand.PLAN, ParkingCommand.PREVIEW, ParkingCommand.RUN, ParkingCommand.PREPARE):
        assert not service.request(command)
    assert not service.pick(0) and not service.set_goal(.4, 0, 0)
    assert not service.find_slots([LidarScan(SourceStamp("pi_lidar", 1), (0,), (.5,))])
    assert not service.load_recordings([Path("never-open.npz")])
    assert port.calls == []
    assert service.request(ParkingCommand.STOP)
    assert port.calls == [("stop",)]


@pytest.mark.parametrize("mapped,busy", [(False, False), (True, True)])
def test_map_and_busy_gate_ready_actions(parking, mapped, busy):
    session, port, service = parking
    session.state = SessionState.READY
    port.state = replace(port.state, context=port.state.context if mapped else None,
                         busy=busy, mapping=busy, supports_prepare=True)
    for command in ParkingCommand:
        assert not service.request(command)
    assert not service.set_goal(.3, 0, 0) and not service.pick(0)
    assert port.calls == []


def test_live_only_uses_live_loader_and_never_file_fallback(parking):
    session, port, service = parking
    scan = LidarScan(SourceStamp("pi_lidar", 1), (0,), (.5,))
    port.state = replace(port.state, live_only=True)
    assert not service.load_recordings([Path("never-open.npz")])
    assert not service.find_slots([scan])
    assert not port.calls
    port.state = replace(port.state, supports_live_scans=True)
    session.state = SessionState.STOPPED
    assert service.find_slots([scan])
    assert port.calls == [("editing",), ("live", (scan,), None)]
    assert session.state == SessionState.EDITING


def test_standalone_records_then_returns_to_editing_before_loading(parking):
    session, port, service = parking
    scan = LidarScan(SourceStamp("pi_lidar", 1), (0,), (.5,))
    session.state = SessionState.COMPLETED
    assert service.find_slots([scan], Path("unused-root"))
    assert port.calls == [("record", (scan,), Path("unused-root")), ("editing",),
                          ("files", (Path("memory-only.npz"),))]


@pytest.mark.parametrize("mode", list(DriveMode))
def test_preview_and_simulated_motion_do_not_move_sensor_frame(parking, monkeypatch, mode):
    session, port, service = parking
    monkeypatch.setattr(Session, "drive_mode", property(lambda self: mode))
    start, moved = session.scenario.start, Pose(1.5, 1.7, .3)
    session.world = SimWorld(session.scenario, session.cfg)
    session.world.vehicle.state = VehicleState(moved, 0, 0, 0)
    session.preview = RolloutResult([VehicleState(start, 0, 0, 0), VehicleState(moved, 0, 0, 1)])
    port.state = replace(port.state, preview_index=20)
    session.state = SessionState.PREVIEW
    snap = service.status()
    assert snap.sensor_pose == start and snap.simulated_vehicle == moved
    session.state = SessionState.RUNNING
    snap = service.status()
    assert snap.sensor_pose == (start if mode == DriveMode.SIM else moved)
    assert snap.simulated_vehicle == (moved if mode == DriveMode.SIM else None)


def test_drag_plan_preview_start_and_stop_use_real_session_offline(parking):
    session, port, service = parking
    port.use_session = True
    assert service.set_goal(.3, 0, 0)
    assert service.request(ParkingCommand.PLAN)
    assert session.state == SessionState.READY and session.plan_result.ok
    assert service.request(ParkingCommand.PREVIEW)
    assert session.state == SessionState.PREVIEW and session.preview.states
    assert service.request(ParkingCommand.STOP)
    assert session.state == SessionState.READY
    assert service.request(ParkingCommand.RUN)
    assert session.state == SessionState.RUNNING
    assert service.request(ParkingCommand.STOP)
    assert session.state in (SessionState.STOPPING, SessionState.STOPPED)
    assert port.calls == [("plan",), ("preview",), ("stop",), ("run",), ("stop",)]


def test_ready_permission_does_not_bypass_session_start_guard(parking):
    session, port, service = parking
    session.state = SessionState.READY
    port.use_session = True
    assert service.status().permissions.can_run
    with pytest.raises(SessionError):
        service.request(ParkingCommand.RUN)
    assert session.world is None and session.state == SessionState.READY
