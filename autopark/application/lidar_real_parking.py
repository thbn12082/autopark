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

import math

import numpy as np

from autopark.domain.types import Bounds, ParkingGoal, Pose, Scenario, VehicleConfig
from autopark.perception.costmap import GridSpec

MAX_DETAIL_CELLS = 100_000      # Ngân sách lưới va chạm thứ hai cho sa bàn nhỏ.
MAP_RESOLUTION_M = 0.02          # slot_finder khuyên 1–2 cm; 4 cm của bản đồ xem thử quá thô cho khe hẹp


@dataclass
class RealLidarMap:
    states: np.ndarray
    grid: GridSpec
    start: Pose                  # tư thế XE ở chỗ đặt đầu tiên (hệ bản đồ)
    sources: list[str]
    warnings: list[str] = field(default_factory=list)

    planning_states: np.ndarray | None = None
    matching_sigma_m: float | None = None
    matching_layer: tuple[np.ndarray, GridSpec] | None = None
    narrow_returns: np.ndarray | None = None
    # Chỉ cho bộ lập đường FSD trên Pi, không thay đổi lưới ghép vị trí.
    route_states: np.ndarray | None = None

    def obstacle_states(self):
        """Giữ vật mảnh khi tìm ô và lập đường, không làm đổi lưới dùng để định vị."""
        if self.narrow_returns is None:
            return self.states
        from autopark.perception.costmap import OCCUPIED
        return np.where(self.narrow_returns, OCCUPIED, self.states)

    def detail_grid(self):
        rows, cols = self.grid.shape
        if not np.isclose(self.grid.resolution, MAP_RESOLUTION_M) or 4 * rows * cols > MAX_DETAIL_CELLS:
            return None
        return replace(self.grid, resolution=self.grid.resolution / 2)

    def set_planning_detail(self, states):
        """Chỉ tách một ô có vật khi lưới mịn cũng xác nhận được vật trong chính ô đó."""
        from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN
        grid = self.detail_grid()
        if grid is None or states.shape != grid.shape:
            raise ValueError("Lưới va chạm chi tiết không khớp bản đồ C1")
        rows, cols = self.grid.shape
        children = states.reshape(rows, 2, cols, 2)
        unresolved = (self.obstacle_states() == OCCUPIED) & ~(children == OCCUPIED).any(axis=(1, 3))
        detail = states.copy()
        detail[unresolved.repeat(2, axis=0).repeat(2, axis=1)] = OCCUPIED
        # Vùng lưới nền chưa xác nhận vẫn chặn. Giữ riêng điểm trúng của lưới mịn.
        unseen = (self.states == UNKNOWN).repeat(2, axis=0).repeat(2, axis=1)
        detail[unseen & (detail == FREE)] = UNKNOWN
        self.planning_states = detail

    @property
    def bounds(self) -> Bounds:
        g = self.grid
        return Bounds(g.x_min, g.y_min, g.x_max, g.y_max)


def _matching_layer(scans, grid, config, states, min_beams):
    """Căn lưới khớp C1 theo mặt tường khi tia bị chia giữa hai hàng ô."""
    from autopark.lidar.map_builder import build_map_from_poses
    from autopark.perception.costmap import OCCUPIED

    # Pha của tọa độ trong một ô. Cos bằng +1 ngay biên, -1 tại tâm,
    # trung bình gần 0 khi tường xiên hoặc điểm chạm phân bố đều.
    origin = np.array([grid.x_min, grid.y_min])
    votes, axis_votes = [], []
    for (angles, ranges), (x, y, yaw) in scans:
        valid = np.isfinite(angles) & (ranges >= config.min_range) & (ranges <= config.max_range)
        if np.count_nonzero(valid) < min_beams:
            return None
        a, r = angles[valid] + yaw, ranges[valid]
        hits = np.column_stack((x + r*np.cos(a), y + r*np.sin(a)))
        phase = np.cos((hits - origin) * (math.tau / grid.resolution))
        votes.append(phase.mean(axis=0))
        # Nhiều tia trúng tường ngang có thể pha loãng bằng chứng
        # theo trục dọc. Ưu tiên tia gần vuông góc với mặt tường,
        # tránh để một nhúm tia ở góc phòng quyết định cả trục.
        weights = np.column_stack((np.cos(a)**2, np.sin(a)**2))
        axis_votes.append((weights*phase).sum(axis=0) / np.maximum(min_beams, weights.sum(axis=0)))
    if len(votes) < 3:
        return None
    # Chỉ đổi trục có bằng chứng lặp lại trên cả lô đứng yên.
    support = np.min(votes, axis=0)
    shift = (support > .10) | ((support > 0.) & (np.min(axis_votes, axis=0) > .10))
    if not shift.any():
        return None
    dx, dy = shift * (.5 * grid.resolution)
    aligned = replace(grid, x_min=grid.x_min-dx, x_max=grid.x_max-dx,
                      y_min=grid.y_min-dy, y_max=grid.y_max-dy)
    # Dựng lại từ tia gốc. Giữ nguyên lưới kiểm va chạm.
    _, layer, _ = build_map_from_poses(scans, aligned, config)
    # Chỉ dùng nếu dải phản hồi hẹp đi rõ rệt. Chênh vài phần trăm có thể
    # chỉ do cách chia ô ở góc tường mà không cải thiện độ lặp lại.
    if not 0 < np.count_nonzero(layer == OCCUPIED) <= .90 * np.count_nonzero(states == OCCUPIED):
        return None
    return layer, aligned


def _matching_width(inputs, resolution, config):
    """Bề rộng khớp theo độ lặp lại của tia cùng hướng khi xe đứng yên ở từng chỗ đặt."""
    widths = [1.5 * resolution]
    for data in inputs:
        reference_angles, reference_ranges, _ = data.recording.beams(data.train[0])
        keep = (np.isfinite(reference_angles) & np.isfinite(reference_ranges)
                & (reference_ranges >= config.min_range_m) & (reference_ranges <= config.max_range_m))
        if np.count_nonzero(keep) < config.min_valid_beams:
            return None
        angles = reference_angles[keep] % math.tau
        order = np.argsort(angles)
        angles, ranges = angles[order], reference_ranges[keep][order]
        # Hai phần tử đệm là cùng một vòng ở hai phía của góc 0.
        angles = np.r_[angles[-1] - math.tau, angles, angles[0] + math.tau]
        ranges = np.r_[ranges[-1], ranges, ranges[0]]
        for i in (data.train[len(data.train) // 2], data.train[-1]):
            other, measured, _ = data.recording.beams(i)
            valid = (np.isfinite(other) & np.isfinite(measured) & (measured >= config.min_range_m)
                     & (measured <= config.max_range_m))
            other, measured = other[valid] % math.tau, measured[valid]
            right = np.searchsorted(angles, other)
            left = right - 1
            nearest = np.where(other - angles[left] < angles[right] - other, left, right)
            same_beam = np.abs(other - angles[nearest]) <= math.radians(.5)
            if np.count_nonzero(same_beam) < config.min_valid_beams:
                return None
            errors = np.abs(measured[same_beam] - ranges[nearest[same_beam]])
            widths.append(float(np.percentile(errors, 95)))
    return max(widths)


def _survey_specs(inputs):
    """Dùng độ dời C1 trong cùng phiên làm tâm tìm. Tư thế ghép vẫn do các vòng quét xác nhận."""
    from autopark.lidar.scan_odometry import between

    specs = [data.spec for data in inputs]
    def hint(data):
        meta = data.recording.meta.get("fsd_survey")
        if not isinstance(meta, dict) or not isinstance(meta.get("frame"), str) or not meta["frame"]:
            return None
        try:
            pose = np.asarray(meta["sensor_pose"], dtype=float)
        except (KeyError, ValueError, TypeError):
            return None
        if pose.shape == (3,) and np.isfinite(pose).all():
            return meta["frame"], pose
        return None

    anchor = hint(inputs[0])
    if anchor is not None:
        for i, data in enumerate(inputs[1:], start=1):
            sample = hint(data)
            if sample is not None and sample[0] == anchor[0]:
                specs[i] = replace(specs[i], hint_pose=tuple(between(anchor[1], sample[1])))
    return specs


def build_real_map(paths, *, resolution: float = MAP_RESOLUTION_M, mount=None,
                   vehicle: VehicleConfig | None = None, live_route: bool = False) -> RealLidarMap:
    """Dựng bản đồ từ một hay nhiều bản ghi C1 đứng yên (mỗi tệp một chỗ đặt). Lỗi → ValueError tiếng Việt."""
    from autopark.application.lidar_mapping import PREVIEW_CONFIG, split_placement
    from autopark.lidar.localize import LocalizeConfig
    from autopark.lidar.map_builder import build_static_map
    from autopark.perception.ground_memory import vehicle_pose_from_sensor
    from autopark.lidar.pose_config import LidarMount, load_lidar_pose_config
    from autopark.fusion.layers import LIDAR_MIN_RANGE_M, body_mask

    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("Chọn ít nhất một bản ghi LiDAR (.npz)")
    if mount is None:
        sensor_mount = load_lidar_pose_config().mount
    else:
        xy, yaw = mount
        sensor_mount = LidarMount(x_m=xy[0], y_m=xy[1], yaw_deg=math.degrees(yaw))
    mount_xyz = sensor_mount.as_tuple()
    # Dùng tia gần ngoài thân để thấy trụ cửa. Bộ ghép tư thế vẫn dùng tầm đã kiểm của nó.
    config = replace(PREVIEW_CONFIG, resolution=float(resolution))
    inputs = [split_placement(p, config) for p in paths]
    registration = LocalizeConfig(min_range_m=PREVIEW_CONFIG.min_range, max_range_m=config.max_range)
    specs = _survey_specs(inputs)
    settings = dict(anchor=None, config=config, mount=sensor_mount, self_mask=vehicle,
                    mask_margin=0., localize_config=registration)
    result = build_static_map(specs, **settings)
    if not result.ok and any(spec.hint_pose is not None for spec in specs):
        result = build_static_map([data.spec for data in inputs], **settings)
    if not result.ok or result.states is None or result.grid is None:
        raise ValueError("Không dựng được bản đồ: " + "; ".join(result.reasons_vi or ["lỗi không rõ"]))
    sensor = result.placements[0].pose
    if sensor is None:
        raise ValueError("Bản đồ không có tư thế chỗ đặt đầu tiên")
    mount_xy, mount_yaw = mount_xyz[:2], mount_xyz[2]
    x, y, yaw = (float(v) for v in vehicle_pose_from_sensor(sensor, mount_xy, mount_yaw))
    real = RealLidarMap(np.asarray(result.states), result.grid, Pose(x, y, yaw), [str(p) for p in paths],
                        list(result.warnings_vi))
    from autopark.lidar.occupancy import OccupancyCounts
    from autopark.perception.costmap import OCCUPIED
    fine = real.detail_grid()
    detail = OccupancyCounts(fine, trace_crossings=vehicle is not None) if fine is not None else None
    near = result.counts if vehicle is not None else None
    if near is None and detail is None:
        return real
    limits = dict(min_hits=config.min_hits, min_passes=config.min_passes, occupied_ratio=config.occupied_ratio)
    matching_scans = []
    isolated = []
    for data, placement in zip(inputs, result.placements, strict=True):
        for i in data.train:
            scan = data.recording.scan(i)
            if near is not None:
                ranges = np.asarray(scan.ranges_m)
                inside = body_mask(scan.angles_rad, ranges, mount_xyz, vehicle, 0.)
                ranges = np.where(inside, np.nan, ranges)
                if len(inputs) == 1:
                    matching_scans.append(((np.asarray(scan.angles_rad), ranges), placement.pose))
                short = (ranges >= LIDAR_MIN_RANGE_M) & (ranges < config.min_range)
                if np.any(short):
                    # Chỉ thêm tia chưa đi vào bản đồ ghép. Tia trúng thân xe không đánh dấu sàn trống.
                    part = replace(scan, angles_rad=tuple(np.asarray(scan.angles_rad)[short]),
                                   ranges_m=tuple(ranges[short]))
                    near.add_scan(part, placement.pose, max_range=config.min_range)
                scan = replace(scan, ranges_m=tuple(ranges))
                # Tia xuyên nền cạnh trụ mảnh có thể làm tỷ lệ chạm
                # thấp dù nhiều vòng độc lập đều thấy đúng một ô.
                isolated.append(near.isolated_points(scan, placement.pose, min_range=LIDAR_MIN_RANGE_M,
                                                     max_range=config.max_range))
            if detail is not None:
                detail.add_scan(scan, placement.pose, max_range=config.max_range,
                                min_range=LIDAR_MIN_RANGE_M if near is not None else config.min_range)
    if near is not None:
        real.matching_layer = _matching_layer(matching_scans, real.grid, config, real.states,
                                              registration.min_valid_beams)
        merged = near.states(**limits)
        merged[real.states == OCCUPIED] = OCCUPIED
        real.states = merged
        real.narrow_returns = near.repeated_returns(isolated, max(3, config.min_hits))
    if detail is not None:
        if vehicle is not None:
            real.matching_sigma_m = _matching_width(inputs, real.grid.resolution, registration)
        real.set_planning_detail(detail.states(**limits))
    if live_route and matching_scans and len(inputs) == 1 and np.allclose(sensor, 0., atol=1e-6):
        from autopark.lidar.scan_gaps import bridge_scan_gaps
        layer, grid = ((real.planning_states, real.detail_grid()) if real.planning_states is not None
                       else (real.obstacle_states(), real.grid))
        real.route_states = bridge_scan_gaps(layer, grid, matching_scans, config.max_range)
    return real


def scenario_from_map(real: RealLidarMap, cfg: VehicleConfig, *, name: str | None = None,
                      vehicle_config_path=None) -> Scenario:
    """Phiên đỗ trên bản đồ thật: vật cản = ô OCCUPIED/UNKNOWN của bản đồ (trừ chỗ xe đang đứng), giới hạn theo cỡ bản đồ."""
    from autopark.planning import slot_finder as sf
    if real.route_states is not None:
        grid = real.grid if real.planning_states is None else real.detail_grid()
        obstacles = sf.map_obstacles(real.route_states, grid, cfg, real.start)
    elif real.planning_states is None:
        obstacles = sf.map_obstacles(real.obstacle_states(), real.grid, cfg, real.start)
    else:
        obstacles = sf.map_obstacles(real.planning_states, real.detail_grid(), cfg, real.start)
    bounds = real.bounds
    label = name or ("LiDAR thật: " + ", ".join(Path(s).stem for s in real.sources))
    scenario = Scenario(label, bounds, real.start, ParkingGoal(real.start), obstacles, slot=None,
                        maneuver=sf.wide_limits(bounds), notes="Bản đồ LiDAR thật dựng từ bản ghi C1 (07/12/2026)")
    if vehicle_config_path is not None:
        scenario.vehicle_config_path = Path(vehicle_config_path)
    return scenario


__all__ = ["MAP_RESOLUTION_M", "RealLidarMap", "build_real_map", "scenario_from_map"]
