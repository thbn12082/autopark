"""Bộ chuyển đổi Qt cho cổng đỗ xe; giữ mọi thao tác cửa sổ tại lớp UI.

Các luồng plan/preview/run/stop hiện có còn chịu trách nhiệm đồng bộ widget,
thông báo lỗi và giữ chốt START/chia sẻ kết nối. Không tạo liên kết thiết bị mới.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from autopark.application.parking_ports import (
    ManualParkingGoal, ParkingCommand, ParkingContext, ParkingSlotChoice, ParkingWorkspaceState,
)
from autopark.domain.sensors import LidarScan
from autopark.domain.types import ParkingMode

if TYPE_CHECKING:
    from autopark.ui.main_window import MainWindow


class QtParkingWorkspace:
    """Chuyển trạng thái bộ chọn ô thành DTO và thi hành tác vụ có hiệu ứng UI."""

    def __init__(self, window: MainWindow,
                 recorder: Callable[[Sequence[LidarScan], Path | None], Path]):
        self.window = window
        self.recorder = recorder
        self._source_context = None
        self._source_revision = 0

    def read(self) -> ParkingWorkspaceState:
        window, picker = self.window, self.window.slot_picker
        real = picker.active_real_map()
        context = ParkingContext(id(real), id(window.session.scenario)) if real is not None else None
        source_context = getattr(window, "goal_source_context", lambda: None)()
        if source_context != self._source_context:
            self._source_context = source_context
            self._source_revision += 1
        marker = getattr(window, "_fsd_manual_goal", None)
        manual = (ManualParkingGoal(ParkingContext(id(marker[0]), id(marker[1])), marker[2])
                  if marker is not None else None)
        return ParkingWorkspaceState(
            context=context,
            candidates=tuple(ParkingSlotChoice(candidate.slot, tuple(ParkingMode(m) for m in candidate.modes),
                                               candidate.open_pair, candidate.boundary_unknown)
                             for candidate in picker.candidates),
            chosen=picker.chosen, mode_index=picker.mode_index, busy=picker.busy,
            mapping=getattr(picker, "_map_future", None) is not None,
            live_only=getattr(window, "live_only", False),
            supports_live_scans=callable(getattr(window, "load_live_scans", None)),
            supports_prepare=callable(getattr(window, "prepare_real_parking", None)),
            preview_index=getattr(window, "_preview_index", 0), source_revision=self._source_revision,
            manual_goal=manual,
        )

    def remember_manual_goal(self, goal: ManualParkingGoal | None) -> None:
        if goal is None:
            self.window._fsd_manual_goal = None
            return
        real, scenario = self.window.slot_picker.active_real_map(), self.window.session.scenario
        if real is not None and goal.context == ParkingContext(id(real), id(scenario)):
            self.window._fsd_manual_goal = (real, scenario, goal.pose)

    def clear_slot_selection(self) -> None:
        picker = self.window.slot_picker
        picker.chosen, picker.mode_index = None, 0
        for item in picker.items:
            item.set_chosen(False)

    def edit(self, action: Callable[[], None]) -> bool:
        applied = False

        def wrapped() -> None:
            nonlocal applied
            action()
            applied = True

        self.window._edit(wrapped)
        return applied

    def pick_slot(self, index: int, mode: ParkingMode) -> bool:
        ok = self.window.slot_picker.pick(index, mode)
        self.window.slot_picker.refresh()
        return ok

    def execute(self, command: ParkingCommand) -> None:
        if command == ParkingCommand.PLAN:
            self.window.plan()
        elif command == ParkingCommand.PREVIEW:
            self.window.preview()
        elif command == ParkingCommand.RUN:
            self.window.run()
        elif command == ParkingCommand.STOP:
            self.window.stop()
        elif command == ParkingCommand.PREPARE:
            self.window.prepare_real_parking()

    def return_to_editing(self) -> None:
        self.window._return_to_editing()

    def load_live_scans(self, scans: Sequence[LidarScan], root: Path | None) -> bool:
        return self.window.load_live_scans(scans, root)

    def record_live_scans(self, scans: Sequence[LidarScan], root: Path | None) -> Path:
        return self.recorder(scans, root)

    def load_recordings(self, paths: Sequence[Path]) -> bool:
        return self.window.load_lidar_recordings(paths)

    def message(self) -> str:
        bar = self.window.statusBar()
        return bar.currentMessage() if bar is not None else ""
