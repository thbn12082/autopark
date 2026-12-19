"""Tìm ô và dựng bản đồ ở nền; ngữ cảnh yêu cầu độc lập với cửa sổ Qt."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from autopark.domain.types import Scenario, VehicleConfig
from autopark.planning import slot_finder as sf

if TYPE_CHECKING:
    from autopark.application.session import Session
    from autopark.application.lidar_real_parking import RealLidarMap


@dataclass(frozen=True)
class SlotSearchContext:
    """Chỉ nhận kết quả của đúng sa bàn, xe, bản đồ và phiên chỉnh đã phát yêu cầu."""
    scenario_id: int
    config_id: int
    config_values: str
    map_id: int
    revision: int
    source_key: str = ''

    @classmethod
    def capture(cls, session: Session, real_map: RealLidarMap | None, *, source_key: str = '') -> SlotSearchContext:
        return cls(id(session.scenario), id(session.cfg), repr(session.cfg.to_dict()),
                   id(real_map), session.plan_version, source_key)


def search(scenario: Scenario, cfg: VehicleConfig, resolution: float = 0.02,
           real_map: RealLidarMap | None = None) -> list[sf.SlotCandidate]:
    """Tìm ô trên bản đồ thật hoặc quét mô phỏng; xếp theo tư thế xuất phát của bản chụp."""
    if real_map is not None:
        states, grid = real_map.obstacle_states(), real_map.grid
    else:
        states, grid = sf.sim_map(scenario, resolution=resolution)
    params = sf.SlotParams(leave_end_reserve=real_map is not None)
    if real_map is not None:
        from autopark.control.lidar_throttle import LidarThrottle
        # Xe thật cần chỗ lăn và hãm trước khi kết thúc chặng. Cửa
        # sổ dò khe cũ chỉ chừa 15 cm mỗi đầu nên bỏ qua khe dài dễ vào.
        throttle = LidarThrottle()
        approach = throttle.launch_stop_reserve_m + throttle.stop_band
        params = replace(params, parallel_runout_m=approach,
                         max_extra_length_m=params.max_extra_length_m + 2*approach)
    candidates = sf.find_slots(states, grid, cfg, params, vehicle_pose=scenario.start)
    if real_map is not None:
        pair = sf.two_box_slot(states, grid, cfg, scenario.start)
        if pair is not None:
            candidates.append(pair)
        candidates = sf.include_diagonal_bays(states, grid, cfg, scenario.start, candidates,
                                              leave_end_reserve=params.leave_end_reserve)
    return candidates


def build_real(paths, cfg: VehicleConfig):
    """Dựng bản đồ và sa bàn từ bản ghi; chỉ lớp gọi trên UI mới được chấp nhận kết quả."""
    from autopark.application.lidar_real_parking import build_real_map, scenario_from_map
    real = build_real_map(paths, vehicle=cfg)
    return real, scenario_from_map(real, cfg)
