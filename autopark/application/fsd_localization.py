"""Dựng nguồn định vị cục bộ từ bản đồ C1 của chỗ đỗ."""

from dataclasses import replace
import math
import threading
import time

import numpy as np

from autopark.application.lidar_pose_source import LidarPoseSource
from autopark.application.lidar_real_parking import RealLidarMap
from autopark.domain.types import VehicleConfig
from autopark.control.lidar_motion import LidarMotion
from autopark.control.lidar_fusion import C1GyroEkf
from autopark.application.vehicle_link import POSE_OK
from autopark.lidar.localize import LocalizationMap
from autopark.lidar.pose_config import LidarPoseConfig
from autopark.lidar.pose_estimator import LidarPoseEstimator
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN


class FsdPoseSource(LidarPoseSource):
    """Vận tốc và tư thế cùng dấu thời gian; không lấy hiệu hai lần đọc của UI."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.motion = LidarMotion(
            max_gap=self.config.max_pose_age_s, gyro_delta=self._gyro_delta,
        )
        self.fusion = C1GyroEkf()
        self.last_scan = None
        self._late_at = None
        self.full_start_window = False
        self._processing_t = None
        self._processing_done = None
        self.gyro_angle = None
        self.control_wake = threading.Event()
        self.published_sample = None
        self.estimator.gyro_delta = self._gyro_delta

    def _gyro_delta(self, start, end):
        angle, offset = self.gyro_angle, self._io_offset
        if angle is None or offset is None or not 0 < end - start <= self.config.max_pose_age_s:
            return None
        return angle(start + offset, end + offset)

    def on_scan(self, scan, quality=None, t_first_perf=None, t_perf=None, *, pi_wait_s=None):
        # Giữ một vòng thô cho chốt vật cản, không đợi khớp bản đồ xong.
        self.last_scan = scan
        super().on_scan(scan, quality, t_first_perf, t_perf, pi_wait_s=pi_wait_s)

    def _process(self, item):
        # Vòng chờ trong hàng đợi chưa chứng minh được luồng định vị còn chạy.
        done = threading.Event()
        with self._lock:
            self._processing_t = item.t_perf
            self._processing_done = done
        after_publish = []
        try:
            # A cần tư thế B làm tâm tìm. Chỉ hoãn học mốc cho vòng kế tiếp.
            if (self.threaded and self.feed_kind == "live"
                    and getattr(self.estimator, "landmarks", None) is not None):
                super()._process(item, defer_landmarks=after_publish.append)
            else:
                super()._process(item)
            # Không đổi mốc thu. Lưu cặp bất biến sau khi công bố cả tốc độ
            # và tư thế, để vòng điều khiển đo thời gian chờ thực tế.
            offset = self._io_offset
            if offset is not None:
                self.published_sample = (item.t_perf + offset, self.perf() + offset)
            self.control_wake.set()
        finally:
            with self._lock:
                self._processing_t = None
                self._processing_done = None
            done.set()
        # Vẫn trên luồng định vị, hoàn tất trước lệnh hoặc vòng quét tiếp theo.
        for observe in after_publish:
            observe()

    def active_successor(self, stamp, max_age, max_gap):
        """Chỉ chờ đúng vòng đang xử lý. Không giữ khóa hay chờ vòng mới xếp hàng."""
        if not self.threaded or not self._lock.acquire(blocking=False):
            return None
        try:
            pub, offset = self._published, self._io_offset
            candidate, done = self._processing_t, self._processing_done
            if (self.closed or self.worker_error or self.feed_kind is None or self._mirror_problem()
                    or self._late_at is not None or self._commands or pub is None or pub.status != POSE_OK
                    or offset is None or pub.t + offset != stamp or candidate is None or done is None
                    or not 0 < candidate - pub.t <= max_gap
                    or not 0 <= self.perf() - candidate <= max_age):
                return None
            return done, candidate + offset
        finally:
            self._lock.release()

    def has_successor(self, stamp, limit):
        """Có vòng mới hơn đang khớp hoặc vừa công bố trong lúc kiểm hạn."""
        with self._lock:
            pub, offset = self._published, self._io_offset
            if (self.closed or self.worker_error or self.feed_kind is None or self._mirror_problem()
                    or self._late_at is not None or pub is None or pub.status != POSE_OK
                    or offset is None or pub.t + offset < stamp):
                return False
            now = self.perf()
            candidate = pub.t if pub.t + offset > stamp else self._processing_t
            return (candidate is not None and candidate + offset > stamp
                    and 0 <= now - candidate <= limit)

    def delayed_scan(self):
        """Một gói chậm khi đứng yên không đổi hệ tọa độ. Cấm chạy tới khi có chuỗi mới."""
        if self._late_at is None:
            self._late_at = self.perf()
            self.last_scan = None
            self.feed_reset("Vòng C1 tới trễ")

    def _unavailable_reason(self):
        if self._late_at is not None:
            return "Đang xác nhận lại C1 sau khi mất mẫu"
        return super()._unavailable_reason()

    def _start_health(self, estimator, received):
        if self._late_at is not None:
            # Mẫu đang xử lý dở trước lúc báo trễ không thể mở lại quyền START.
            recent = list(estimator.history)[-estimator.params.start_ok_scans:]
            if (len(recent) == estimator.params.start_ok_scans and
                    all(s.t > self._late_at and s.decision == "OK" for s in recent)):
                self._late_at = None
            else:
                return [self._unavailable_reason()], []
        problems, warnings = estimator.health(self.perf(), received, tracking_latency=True)
        if self.full_start_window and not problems and not estimator.armed:
            # Trước đây Pi cho bấm sau 5 vòng. Chỉ một vòng chậm lúc
            # kiểm lệnh có thể đổi p95 ngay sau khi đã duyệt đường.
            # Đo đủ cửa sổ trước khi nhận START, không xếp START chờ.
            size = self._latencies.maxlen
            window = list(estimator.history)[-size:]
            if len(window) < size or any(s.a_window in ("init", "global") for s in window):
                return ["Đang đo độ trễ C1 sau khởi tạo"], warnings
        return problems, warnings

    def _speed_for_publication(self, pub):
        if pub is None or pub.status != POSE_OK:
            self.motion.reset()
            self.fusion.reset()
            return None
        speed = self.motion.update(pub.vehicle_pose, pub.t)
        if self.gyro_angle is None:
            self.fusion.reset()
        else:
            self.fusion.update(pub.vehicle_pose, pub.t, speed, self._gyro_delta)
        return speed

    def prediction_origin(self, sample):
        # Ảnh chụp bất biến. Vòng mới đến giữa hai lần đọc không thay mẫu đã chọn.
        origin, offset = self.fusion.origin, self._io_offset
        if (origin is not None and offset is not None and origin[0] + offset == sample.t
                and origin[1] == sample.pose and self.gyro_angle is not None):
            return origin[2]
        return sample.pose

    def latest(self):
        if self.closed or self.feed_kind is None or self._late_at is not None or self._mirror_problem():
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

    # Lưới phụ chỉ dùng để khớp vị trí. Bộ lập đường và kiểm hành lang
    # vẫn đọc vật cản, vùng chưa biết và tia trực tiếp như trước.
    if real.matching_layer is not None:
        layer, shifted = real.matching_layer
        if (shifted.shape != grid.shape or shifted.resolution != grid.resolution
                or not abs(shifted.x_min - grid.x_min) <= grid.resolution / 2 + 1e-9
                or not abs(shifted.y_min - grid.y_min) <= grid.resolution / 2 + 1e-9
                or layer.shape != shifted.shape or not np.any(layer == OCCUPIED)
                or not np.isin(layer, (FREE, OCCUPIED, UNKNOWN)).all()):
            raise ValueError("Lưới khớp vị trí không khớp bản đồ C1")
        grid, states = shifted, layer

    start = real.start
    if not all(math.isfinite(v) for v in (start.x, start.y, start.yaw)):
        raise ValueError("Tư thế xuất phát của xe phải hữu hạn")
    sensor = config.mount.sensor_pose(start)
    if any(abs(v) > 1e-6 for v in (sensor.x, sensor.y, sensor.yaw)):
        raise ValueError("Gá LiDAR và tư thế xuất phát phải đặt C1 tại gốc bản đồ")

    # Bộ nhớ bất biến giữ bản đồ độc lập với mảng đầu vào.
    frozen = np.frombuffer(states.astype(np.int8, copy=False).tobytes(), dtype=np.int8)
    if real.matching_sigma_m is not None and 0 < real.matching_sigma_m < config.localize.sigma_m:
        config = replace(config, localize=replace(config.localize, sigma_m=real.matching_sigma_m))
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
        # FSD khớp mọi chặng với đúng lưới đã chốt lúc lập đường. Không
        # chèn điểm vừa thấy vào lưới đối chiếu khi xe đang di chuyển.
        track_landmarks=False,
    )
    return FsdPoseSource(
        estimator,
        config,
        map_info={"mirror": mirror, "sources": list(real.sources)},
        threaded=threaded,
        perf=perf,
        evidence="no_feed",
    )
