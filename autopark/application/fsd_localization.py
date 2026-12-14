"""Dựng nguồn định vị cục bộ từ bản đồ C1 của chỗ đỗ."""

from dataclasses import replace
import math
import time

import numpy as np

from autopark.application.lidar_pose_source import LidarPoseSource
from autopark.application.lidar_real_parking import RealLidarMap
from autopark.domain.types import VehicleConfig
from autopark.control.lidar_motion import LidarMotion
from autopark.application.vehicle_link import POSE_OK
from autopark.lidar.localize import LocalizationMap
from autopark.lidar.pose_config import LidarPoseConfig
from autopark.lidar.pose_estimator import LidarPoseEstimator
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN


class FsdPoseSource(LidarPoseSource):
    """Vận tốc và tư thế cùng dấu thời gian; không lấy hiệu hai lần đọc của UI."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.motion = LidarMotion(max_gap=self.config.max_pose_age_s)
        self.last_scan = None

    def on_scan(self, scan, quality=None, t_first_perf=None, t_perf=None):
        # Giữ một vòng thô cho chốt vật cản, không đợi khớp bản đồ xong.
        self.last_scan = scan
        super().on_scan(scan, quality, t_first_perf, t_perf)

    def _speed_for_publication(self, pub):
        if pub is None or pub.status != POSE_OK:
            self.motion.reset()
            return None
        return self.motion.update(pub.vehicle_pose, pub.t)

    def latest(self):
        if self.closed or self.feed_kind is None or self._mirror_problem():
            return None
        return super().latest()


def build_fsd_source(
    real: RealLidarMap,
    cfg: VehicleConfig,
    config: LidarPoseConfig,
    *,
    mirror: bool,
    threaded: bool = True,
    perf=time.perf_counter,
) -> FsdPoseSource:
    """Dựng nguồn chưa nhận vòng quét; mirror là chiều góc khi ghi bản đồ."""
    if not isinstance(mirror, bool):
        raise ValueError("Cần khai báo bản đồ có đảo chiều góc LiDAR hay không")

    grid = real.grid
    if not all(math.isfinite(v) for v in (
        grid.x_min, grid.x_max, grid.y_min, grid.y_max, grid.resolution,
    )) or grid.resolution <= 0:
        raise ValueError("Kích thước và độ phân giải lưới LiDAR phải hợp lệ")

    states = np.asarray(real.states)
    if states.shape != grid.shape or not states.size:
        raise ValueError("Kích thước mảng trạng thái không khớp lưới LiDAR")
    if states.dtype.kind not in "biuf" or not np.isin(states, (UNKNOWN, FREE, OCCUPIED)).all():
        raise ValueError("Bản đồ LiDAR chứa trạng thái ô không hợp lệ")
    if not np.any(states == OCCUPIED):
        raise ValueError("Bản đồ LiDAR thiếu ô có vật cản để đối chiếu vòng quét")

    start = real.start
    if not all(math.isfinite(v) for v in (start.x, start.y, start.yaw)):
        raise ValueError("Tư thế xuất phát của xe phải hữu hạn")
    sensor = config.mount.sensor_pose(start)
    if any(abs(v) > 1e-6 for v in (sensor.x, sensor.y, sensor.yaw)):
        raise ValueError("Gá LiDAR và tư thế xuất phát phải đặt C1 tại gốc bản đồ")

    # Bộ nhớ bất biến giữ bản đồ độc lập với mảng đầu vào.
    frozen = np.frombuffer(states.astype(np.int8, copy=False).tobytes(), dtype=np.int8)
    lmap = LocalizationMap(
        frozen.reshape(grid.shape), grid, config.localize, source="fsd_local_map",
    )
    config = replace(config, localizer=replace(config.localizer, allow_global_init=False))
    estimator = LidarPoseEstimator(
        lmap,
        config.localizer,
        mount=config.mount,
        odometry=config.odometry,
        self_mask=cfg,
        hint=start,
    )
    return FsdPoseSource(
        estimator,
        config,
        map_info={"mirror": mirror, "sources": list(real.sources)},
        threaded=threaded,
        perf=perf,
        evidence="no_feed",
    )
