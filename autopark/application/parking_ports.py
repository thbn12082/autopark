"""Hợp đồng dữ liệu và thao tác giữa ca sử dụng đỗ xe và không gian làm việc.

Không truyền cửa sổ, widget hoặc đối tượng hiển thị vào lớp ứng dụng. Các mã
định danh chỉ so sánh vòng đời bản đồ/sa bàn, không dùng để truy cập đối tượng.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from autopark.domain.sensors import LidarScan
from autopark.domain.types import ParkingMode, ParkingSlot, Pose


class ParkingCommand(str, Enum):
    PLAN = "plan"
    PREVIEW = "preview"
    RUN = "run"
    STOP = "stop"
    PREPARE = "prepare_real_parking"


@dataclass(frozen=True)
class ParkingContext:
    map_id: int
    scenario_id: int


@dataclass(frozen=True)
class ParkingSlotChoice:
    slot: ParkingSlot
    modes: tuple[ParkingMode, ...]
    open_pair: bool = False
    boundary_unknown: bool = False


@dataclass(frozen=True)
class ManualParkingGoal:
    context: ParkingContext
    pose: Pose


@dataclass(frozen=True)
class ParkingWorkspaceState:
    context: ParkingContext | None
    candidates: tuple[ParkingSlotChoice, ...] = ()
    chosen: int | None = None
    mode_index: int = 0
    busy: bool = False
    mapping: bool = False
    live_only: bool = False
    supports_live_scans: bool = False
    supports_prepare: bool = False
    preview_index: int = 0
    source_revision: int = 0
    manual_goal: ManualParkingGoal | None = None


@dataclass(frozen=True)
class ParkingEditToken:
    """Ảnh chụp ngữ cảnh để từ chối lệnh kéo đích đến muộn sau đổi nguồn/cảnh."""

    context: ParkingContext | None
    source_revision: int
    config_id: int
    config_signature: str
    start: Pose
    goal: Pose
    bounds: tuple[float, float, float, float]


class ParkingWorkspacePort(Protocol):
    """Cổng tương thích giữ các luồng đã có chốt an toàn của phiên.

    ``execute`` là yêu cầu tới luồng điều khiển, không phải bằng chứng START đã
    được chấp nhận. ``edit`` phải gọi hành động đồng bộ trong luồng sở hữu phiên;
    Session vẫn kiểm trạng thái và hủy kế hoạch cũ khi đổi đích.
    """

    def read(self) -> ParkingWorkspaceState: ...

    def remember_manual_goal(self, goal: ManualParkingGoal | None) -> None: ...

    def clear_slot_selection(self) -> None: ...

    def edit(self, action: Callable[[], None]) -> bool: ...

    def pick_slot(self, index: int, mode: ParkingMode) -> bool:
        """Giữ kiểm va chạm, chữ ký sa bàn và giới hạn của bộ chọn ô hiện có."""
        ...

    def execute(self, command: ParkingCommand) -> None: ...

    def return_to_editing(self) -> None: ...

    def load_live_scans(self, scans: Sequence[LidarScan], root: Path | None) -> bool: ...

    def record_live_scans(self, scans: Sequence[LidarScan], root: Path | None) -> Path: ...

    def load_recordings(self, paths: Sequence[Path]) -> bool: ...
