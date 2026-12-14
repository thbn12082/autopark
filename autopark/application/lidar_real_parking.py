"""Đỗ xe trên bản đồ LiDAR THẬT dựng từ bản ghi C1 (thêm 07/12/2026), thay cho vật cản vẽ tay của sa bàn mẫu.

```
bản ghi C1 (.npz, xe đứng yên) ──► build_static_map (lưới 2 cm) ──► trạng thái ô FREE / OCCUPIED / UNKNOWN
                                                                   ├──► slot_finder.find_slots: ô đỗ trên bản đồ thật
                                                                   └──► slot_finder.map_obstacles: vật cản cho lập đường
chỗ đặt C1 đầu tiên ──► tư thế cảm biến (gốc bản đồ) ──► qua gá đo (LIDAR_MOUNT_XY) ──► tư thế xe xuất phát
```

Gốc bản đồ là tâm C1 ở chỗ đặt đầu tiên (chưa có mốc neo sa bàn), nên phiên dùng bản đồ này để TÌM Ô, LẬP ĐƯỜNG và CHẠY
XE ẢO trên hình học đo thật; xe thật vẫn cần bản đồ `session_ready` (mốc neo) và mọi chốt START. Ô UNKNOWN (LiDAR chưa
thấy) bị coi là chặn như mọi nơi khác của dự án. Hướng gá lấy từ cấu hình đo trên xe, bản đồ có thể xoay nếu gá thay đổi.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, VehicleConfig
from autopark.perception.costmap import GridSpec

MAP_RESOLUTION_M = 0.02          # slot_finder khuyên 1–2 cm; 4 cm của bản đồ xem thử quá thô cho khe hẹp


@dataclass
class RealLidarMap:
    states: np.ndarray
    grid: GridSpec
    start: Pose                  # tư thế XE ở chỗ đặt đầu tiên (hệ bản đồ)
    sources: list[str]
    warnings: list[str] = field(default_factory=list)

    @property
    def bounds(self) -> Bounds:
        g = self.grid
        return Bounds(g.x_min, g.y_min, g.x_max, g.y_max)


def build_real_map(paths, *, resolution: float = MAP_RESOLUTION_M, mount=None) -> RealLidarMap:
    """Dựng bản đồ từ một hay nhiều bản ghi C1 đứng yên (mỗi tệp một chỗ đặt). Lỗi → ValueError tiếng Việt."""
    from autopark.application.lidar_mapping import PREVIEW_CONFIG, split_placement
    from autopark.lidar.localize import LocalizeConfig
    from autopark.lidar.map_builder import build_static_map
    from autopark.perception.ground_memory import vehicle_pose_from_sensor
    from autopark.lidar.pose_config import load_lidar_pose_config

    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("Chọn ít nhất một bản ghi LiDAR (.npz)")
    config = replace(PREVIEW_CONFIG, resolution=float(resolution))
    inputs = [split_placement(p, config) for p in paths]
    result = build_static_map([i.spec for i in inputs], anchor=None, config=config,
                              localize_config=LocalizeConfig(min_range_m=config.min_range, max_range_m=config.max_range))
    if not result.ok or result.states is None or result.grid is None:
        raise ValueError("Không dựng được bản đồ: " + "; ".join(result.reasons_vi or ["lỗi không rõ"]))
    sensor = result.placements[0].pose
    if sensor is None:
        raise ValueError("Bản đồ không có tư thế chỗ đặt đầu tiên")
    if mount is None:
        x_m, y_m, yaw = load_lidar_pose_config().mount.as_tuple()
        mount = ((x_m, y_m), yaw)
    mount_xy, mount_yaw = mount
    x, y, yaw = (float(v) for v in vehicle_pose_from_sensor(sensor, mount_xy, mount_yaw))
    return RealLidarMap(np.asarray(result.states), result.grid, Pose(x, y, yaw), [str(p) for p in paths],
                        list(result.warnings_vi))


def scenario_from_map(real: RealLidarMap, cfg: VehicleConfig, *, name: str | None = None,
                      vehicle_config_path=None) -> Scenario:
    """Phiên đỗ trên bản đồ thật: vật cản = ô OCCUPIED/UNKNOWN của bản đồ (trừ chỗ xe đang đứng), giới hạn theo cỡ bản đồ."""
    from autopark.planning import slot_finder as sf
    obstacles = sf.map_obstacles(real.states, real.grid, cfg, real.start)
    bounds = real.bounds
    label = name or ("LiDAR thật: " + ", ".join(Path(s).stem for s in real.sources))
    scenario = Scenario(label, bounds, real.start, ParkingGoal(real.start), obstacles, slot=None,
                        maneuver=sf.wide_limits(bounds), notes="Bản đồ LiDAR thật dựng từ bản ghi C1 (07/12/2026)")
    if vehicle_config_path is not None:
        scenario.vehicle_config_path = Path(vehicle_config_path)
    return scenario


__all__ = ["MAP_RESOLUTION_M", "RealLidarMap", "build_real_map", "scenario_from_map"]
