"""Bốn camera "qua Pi" cho ngăn Camera tìm vùng trống của trang Đỗ xe (thêm 04/12/2026, xe thật qua Wi-Fi).

```
Pi: 4 camera ── luồng Quan sát xe (SSH, Wi-Fi) ──► laptop: RemoteSensorLink ──► add_camera_listener ──► PiCameraSource
    C1 ──────── (cùng luồng) ── odometry khớp scan ──────────────────────────► add_pose_listener ───► PiCameraFeed.pose_at
                                                                                                    └── Rig → floor_free
```

Như `lidar/pi_source.py`: camera gắn trên xe cắm vào Pi và chỉ mở được một lần, bởi luồng của trang Quan sát xe (tự
kết nối khi mở app). Nguồn này không mở gì, nó nghe ảnh mà luồng đó nhận. Trang Quan sát xe phải đang nhận dữ liệu,
không thì `read()` báo lỗi đọc sau `read_timeout_s` (ngăn hiện "AI cũ"/"chưa có kết quả" như camera USB hỏng).

**Đồng hồ.** Mỗi khung mang đồng hồ Pi lúc nhận từ camera. Đổi sang đồng hồ laptop (`RIG_CLOCK`) bằng MỘT độ lệch chung
cho cả bốn camera: min(nhận − Pi) trên cửa sổ trượt (`ClockOffset`), cập nhật bằng các khung ảnh. Vì chung một độ lệch,
khoảng cách thời gian giữa các camera và giữa khung ảnh với vòng quét là đúng khoảng cách trên Pi (không mang độ giật
Wi-Fi), nên `MultiCameraManager` ghép bộ bốn ảnh theo đúng lúc chụp, và tuổi khung gồm cả trễ Wi-Fi (trừ phần nhỏ nhất).

**Tư thế cho cách thị sai.** `pose_at(t)` trả tư thế XE (tâm trục sau, suy từ tư thế LiDAR của odometry khớp scan qua
gá đo `perception.surround_view.LIDAR_MOUNT_XY`/`LIDAR_YAW_DEG`) ở đúng lúc chụp khung `t`, nội suy giữa hai vòng quét
(≈ 10 vòng/s). Khung mới hơn vòng quét cuối (thường gặp: ảnh tới nhanh hơn) thì ngoại suy theo vận tốc của hai vòng cuối,
tối đa `pose_gap_s`. Không trả gì khi: chưa có vòng quét, odometry mất dấu ở quanh lúc đó, hai vòng thuộc hai lần khởi
động odometry khác nhau (hệ tọa độ khác), hay khoảng trống quá `pose_gap_s`. Kèm theo là số lần khởi động (`epoch`) để
bộ tìm vùng trống không so hai khung thuộc hai hệ khác nhau.
Hạn chế: odometry khớp scan có sai số riêng (vài mm–cm mỗi vòng, lớn hơn khi cảnh nghèo chi tiết); gá LiDAR đo bằng
thước, hướng chưa đo (0°). Sai số tư thế làm sàn có vân bị báo nhầm ở cách thị sai. CHƯA THỬ trên xe thật.
"""
from __future__ import annotations

from collections import deque
import math
import queue
import threading

from autopark.domain.types import Pose
from autopark.lidar.pi_source import ClockOffset
from autopark.video.multicam import RIG_CLOCK, CameraSpec
from autopark.video.sources import FrameReadError, _frame

PI_CAMERA_PORTS = (1, 2, 3, 4)
PI_CAMERA_SIZE = (1280, 720)        # = remote_view_link.CAMERA_WIDTH/HEIGHT (mode luồng Quan sát xe)
PI_CAMERA_NAMES = {1: "trước", 2: "sau", 3: "trái", 4: "phải"}   # remote_sensor_view.FOUR_CAMERA_LABELS
PI_SOURCE_KEY = "pi"
NO_FRAME_HINT = ("trang Quan sát xe phải đang nhận ảnh 4 camera (camera trên xe chỉ mở được qua luồng đó)")


def _listener_api():
    from autopark.rig import remote_view_link as link
    return (link.add_camera_listener, link.remove_camera_listener, link.add_pose_listener, link.remove_pose_listener)


def _mount():
    from autopark.perception.surround_view import LIDAR_MOUNT_XY, LIDAR_YAW_DEG
    return tuple(LIDAR_MOUNT_XY), math.radians(LIDAR_YAW_DEG)


def vehicle_from_sensor(sensor_pose, mount_xy, mount_yaw: float) -> tuple[float, float, float]:
    """T_xe = T_cảm_biến ∘ T_gá⁻¹ (như `perception.ground_memory.vehicle_pose_from_sensor`)."""
    sx, sy, st = (float(v) for v in sensor_pose)
    yaw = st - mount_yaw
    c, s = math.cos(yaw), math.sin(yaw)
    return sx - (c * mount_xy[0] - s * mount_xy[1]), sy - (s * mount_xy[0] + c * mount_xy[1]), yaw


class PiCameraFeed:
    """Nghe ảnh và tư thế của luồng Quan sát xe; mở `PiCameraSource` cho `MultiCameraManager(open_source=...)`."""

    def __init__(self, *, ports=PI_CAMERA_PORTS, read_timeout_s: float = 1.0, clock=RIG_CLOCK, window_s: float = 30.0,
                 pose_history_s: float = 3.0, pose_gap_s: float = 0.25, mount=None, listeners=None):
        self.ports = tuple(int(p) for p in ports)
        self.clock = clock
        self.read_timeout_s = float(read_timeout_s)
        self.pose_history_s = float(pose_history_s)
        self.pose_gap_s = float(pose_gap_s)
        self.mount_xy, self.mount_yaw = mount if mount is not None else _mount()
        self._offset = ClockOffset(window_s)
        self._queues = {p: queue.Queue(maxsize=2) for p in self.ports}
        self._poses: deque = deque()          # (t_pi_s, epoch, (x, y, góc) xe hay None khi mất dấu)
        self._lock = threading.Lock()
        self.received = dict.fromkeys(self.ports, 0)
        self.dropped = dict.fromkeys(self.ports, 0)
        self.poses_received = 0
        self.poses_lost = 0
        self._closed = False
        add_cam, self._remove_cam, add_pose, self._remove_pose = listeners or _listener_api()
        self._cam_listener, self._pose_listener = self._on_camera, self._on_pose
        add_cam(self._cam_listener)
        add_pose(self._pose_listener)

    # ---- luồng Quan sát xe gọi -----------------------------------------------------------------------------------
    def _on_camera(self, port: int, image, t_pi_ns: int, received_perf: float) -> None:
        q = self._queues.get(int(port))
        if self._closed or q is None:
            return
        with self._lock:
            local = self._offset.update(t_pi_ns / 1e9, received_perf)
            self.received[int(port)] += 1
            if q.full():                       # Rig đọc chậm: bỏ khung cũ nhất, giữ khung mới
                try:
                    q.get_nowait()
                    self.dropped[int(port)] += 1
                except queue.Empty:
                    pass
            q.put_nowait((local, image))

    def _on_pose(self, t_pi_ns: int, sensor_pose, epoch: int, _received_perf: float) -> None:
        if self._closed:
            return
        t = t_pi_ns / 1e9
        vehicle = None if sensor_pose is None else vehicle_from_sensor(sensor_pose, self.mount_xy, self.mount_yaw)
        with self._lock:
            if vehicle is None:
                self.poses_lost += 1
            else:
                self.poses_received += 1
            if self._poses and t < self._poses[-1][0]:
                return                          # vòng quét đi lùi (không xảy ra với luồng APW1 đã kiểm thứ tự)
            self._poses.append((t, int(epoch), vehicle))
            while self._poses and t - self._poses[0][0] > self.pose_history_s:
                self._poses.popleft()

    # ---- tư thế cho cách thị sai -----------------------------------------------------------------------------------
    def pose_at(self, t_local: float):
        """(Pose xe, epoch) lúc `t_local` (đồng hồ laptop của khung ảnh), hay None (xem đầu module)."""
        with self._lock:
            offset = self._offset.current()
            poses = list(self._poses)
        if offset is None or not poses:
            return None
        t = t_local - offset
        after = next((k for k, row in enumerate(poses) if row[0] >= t), None)
        if after is not None and after > 0:
            (t0, e0, p0), (t1, e1, p1) = poses[after - 1], poses[after]
            if p0 is None or p1 is None or e0 != e1 or t1 - t0 > self.pose_gap_s:
                return None
            w = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
        elif after is None:                     # khung mới hơn vòng quét cuối: ngoại suy từ hai vòng cuối
            if len(poses) < 2:
                return None
            (t0, e0, p0), (t1, e1, p1) = poses[-2], poses[-1]
            if p0 is None or p1 is None or e0 != e1 or t1 <= t0 or t1 - t0 > self.pose_gap_s \
                    or t - t1 > self.pose_gap_s:
                return None
            w = (t - t0) / (t1 - t0)
        else:                                   # khung cũ hơn mọi vòng quét đang nhớ
            return None
        yaw = p0[2] + w * math.remainder(p1[2] - p0[2], 2 * math.pi)
        return Pose(p0[0] + w * (p1[0] - p0[0]), p0[1] + w * (p1[1] - p0[1]), yaw), e1

    # ---- nguồn cho MultiCameraManager ------------------------------------------------------------------------------
    def specs(self) -> list[CameraSpec]:
        return [CameraSpec(port=p, index=-1, instance_id=f"pi:camera_{p}", name=PI_CAMERA_NAMES.get(p, ""))
                for p in self.ports]

    def open_camera(self, spec: CameraSpec) -> "PiCameraSource":
        if self._closed:
            raise RuntimeError("nguồn camera qua Pi đã đóng")
        if int(spec.port) not in self._queues:
            raise ValueError(f"luồng Quan sát xe không có camera cổng {spec.port} (chỉ {list(self.ports)})")
        return PiCameraSource(self, int(spec.port), spec.source_id)

    def describe(self) -> dict:
        with self._lock:
            return {"source": PI_SOURCE_KEY, "received": dict(self.received), "dropped": dict(self.dropped),
                    "poses": self.poses_received, "poses_lost": self.poses_lost,
                    "clock_offset_s": self._offset.current()}

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._remove_cam(self._cam_listener)
            self._remove_pose(self._pose_listener)


class PiCameraSource:
    """Một camera qua Pi, cùng hợp đồng với `UsbCameraSource`: trả `Frame` hay ném `FrameReadError`."""

    def __init__(self, feed: PiCameraFeed, port: int, source_id: str):
        self.feed, self.port, self.source_id = feed, port, source_id
        self.closed = False

    def read(self):
        if self.closed or self.feed._closed:
            raise FrameReadError(f"{self.source_id}: nguồn camera qua Pi đã đóng", self.feed.clock())
        try:
            t, image = self.feed._queues[self.port].get(timeout=self.feed.read_timeout_s)
        except queue.Empty:
            raise FrameReadError(f"{self.source_id}: chưa có ảnh từ Pi trong {self.feed.read_timeout_s:g} s: "
                                 + NO_FRAME_HINT, self.feed.clock()) from None
        return _frame(self.source_id, max(0.0, t), f"pi://camera_{self.port}", image)

    def close(self) -> None:
        self.closed = True


__all__ = ["PiCameraFeed", "PiCameraSource", "PI_CAMERA_PORTS", "PI_CAMERA_SIZE", "PI_SOURCE_KEY",
           "vehicle_from_sensor"]
