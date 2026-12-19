"""Chủ sở hữu một nguồn C1 cho cả hai góc nhìn FSD, không tự mở thiết bị."""

import time

from autopark.application.fsd_localization import FsdPoseSource, build_fsd_source
from autopark.application.fsd_vehicle_link import borrow_fsd_link
from autopark.application.vehicle_link import VehicleLinkError
from autopark.lidar.pose_config import load_lidar_pose_config


class ScanInbox:
    """Chạy trên luồng nhận Pi. Ước lượng độ trễ tăng thêm từ cặp đồng hồ đơn điệu."""

    def __init__(self, source):
        self.source = source
        self.previous_ns = -1
        self.previous_t = -float("inf")
        self.offset = float("inf")

    def __call__(self, scan, stamp_ns, send_ns):
        source = self.source
        if source.closed or source.feed_kind != "live":
            return
        if (scan is None or scan.stamp.source_id != "pi_lidar" or not scan.stamp.valid
                or scan.stamp.frame_id != "lidar" or stamp_ns <= self.previous_ns or stamp_ns > send_ns):
            source.set_feed_kind(None)
            return
        self.previous_ns = stamp_ns
        self.offset = min(self.offset, scan.stamp.t - send_ns * 1e-9)
        t = min(scan.stamp.t, self.offset + stamp_ns * 1e-9)
        age = source.perf() - t
        if t <= self.previous_t or not 0 <= age <= source.config.max_pose_age_s:
            if isinstance(source, FsdPoseSource) and t > self.previous_t and age > source.config.max_pose_age_s:
                # Chỉ bỏ gói cũ trong cùng phiên. Khi đang chạy, reset_feed chốt dừng.
                source.delayed_scan()
            else:
                source.set_feed_kind(None)
            return
        self.previous_t = t
        source.on_scan(scan, t_perf=t, pi_wait_s=(send_ns - stamp_ns) * 1e-9)


class FsdLive:
    """Chỉ dùng các mẫu sau khi chốt bản đồ, cùng Pi và cùng phiên lấy mẫu."""

    def __init__(self, clock=time.perf_counter):
        self.clock = clock
        self.source = None
        self.map = None
        self.context = None
        self.host = None
        self.disconnected = False
        self.error = ""
        self.release = None

    def close(self):
        if self.release is not None:
            self.release()
            self.release = None
        if self.source is not None:
            self.source.set_feed_kind(None)
            self.source.close()
            self.source = None
        self.map = self.context = self.host = None

    def capture(self, real, cfg, host, context, subscribe):
        self.close()
        self.error = ""
        self.disconnected = False
        if not host or context is None or subscribe is None:
            return
        try:
            source = build_fsd_source(real, cfg, load_lidar_pose_config(), mirror=False, perf=self.clock)
        except (ValueError, OSError, RuntimeError) as exc:
            self.error = f"Không dựng được định vị C1: {exc}"
            return
        source.set_lidar_mirror(False)
        source.set_feed_kind("live")
        self.source, self.map = source, real
        self.host, self.context = host, context
        try:
            self.release = subscribe(ScanInbox(source))
            source.start()
        except RuntimeError as exc:
            self.close()
            self.error = str(exc)

    def feed(self, scan, host, context):
        source = self.source
        if source is None:
            return
        if (source.feed_kind != "live" or not host or self.host != host or self.context != context or scan is None
                or scan.stamp.source_id != "pi_lidar" or not scan.stamp.valid
                or scan.stamp.frame_id != "lidar"):
            self.close()
            self.disconnected = True
            self.error = "Mất hoặc đổi nguồn C1, cần dựng lại bản đồ"
            return

    def start_issues(self, connection, real, context, trajectory):
        """Kiểm khi chưa bật lái. START luôn kiểm lại dữ liệu mới."""
        from autopark.application.sensor_monitor import readiness_blockers

        if self.error:
            return [self.error]
        if (self.source is None or self.map is not real or context != self.context
                or connection.mode != "pi" or connection.target != self.host):
            return ["Chưa có bản đồ C1 trực tiếp của đúng Pi đang điều khiển"]
        if not trajectory.points or trajectory.points[0].direction not in (-1, 1):
            return ["Không xác định được chiều chạy đầu tiên"]
        issues = []
        busy = connection.autopark_blocker()
        if busy:
            issues.append(busy)
        else:
            io = connection.io
            tel = io.latest()
            if not io.hello.manual_drive or io.hello.firmware_version != "1.13":
                issues.append("Cần firmware ga trực tiếp 1.13")
            if tel is None or not io.telemetry_fresh(max_age_s=0.30):
                issues.append("Thiếu khung ESP32 mới")
        if not self.source.available:
            issues.append(self.source.reason)
        else:
            issues.extend(self.source.start_problems()[0])
        issues.extend(self.source.start_gate("VEHICLE_IO", hardware=True)[0])
        issues.extend(readiness_blockers())
        return list(dict.fromkeys(issues))

    def borrow(self, connection, owner, real, context):
        if self.error:
            raise VehicleLinkError(self.error)
        if (self.source is None or self.source.feed_kind != "live"
                or real is not self.map or context != self.context
                or connection.mode != "pi" or connection.target != self.host):
            raise VehicleLinkError("Chưa có bản đồ C1 trực tiếp của đúng Pi đang điều khiển")
        return borrow_fsd_link(connection, owner, self.source)
