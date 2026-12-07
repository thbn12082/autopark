"""Nguồn LiDAR "C1 qua Pi" cho ngăn LiDAR của trang Đỗ xe (thêm 30/11/2026, laptop lái xe qua Wi-Fi).

```
Pi: C1 ── luồng Quan sát xe (SSH, Wi-Fi) ──► laptop: RemoteSensorLink ──► add_scan_listener ──► PiLidarSource.read()
                                                                                                └── ngăn LiDAR, định vị
```

LiDAR gắn trên xe cắm vào Pi và chỉ mở được một lần, bởi luồng của trang Quan sát xe (tự kết nối khi mở app). Nguồn này
không mở gì: nó nghe vòng quét luồng đó nhận được. Trang Quan sát xe phải đang nhận dữ liệu.

Dấu thời gian: vòng quét mang đồng hồ Pi (`t_pi_ns`). Đổi sang đồng hồ laptop bằng độ lệch NHỎ NHẤT quan sát được
(nhận − Pi) trong `window_s` giây gần nhất, nên tuổi vòng quét gồm cả trễ Wi-Fi (trừ phần trễ nhỏ nhất, coi như 0). Nhờ
vậy kiểm tuổi tư thế của phiên đỗ thấy được Wi-Fi nghẽn, thay vì coi vòng quét đến muộn là mới. Đồng hồ hai máy trôi
chậm (vài ms/phút) được cửa sổ trượt theo kịp.

Như `RplidarC1Source` ở những gì ngăn dùng: `source_id`, `clock` (= RIG_CLOCK), `t0`, `now()`, `read()`, `start()`,
`stop()`, `close()`, `mirror`, `last_quality`. Không có vòng quét mới quá `read_timeout_s` thì `read()` báo `TimeoutError`
(ngăn hiện lỗi và đọc tiếp).
"""
from __future__ import annotations

from collections import deque
from dataclasses import replace
import queue
import threading

from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.video.multicam import RIG_CLOCK

PI_SOURCE_KEY = "pi"           # gõ vào ô cổng của ngăn LiDAR để chọn nguồn này


class ClockOffset:
    """Độ lệch đồng hồ Pi → laptop: min(nhận − Pi) trên cửa sổ trượt `window_s` giây (theo giờ laptop)."""

    def __init__(self, window_s: float = 30.0):
        self.window_s = window_s
        self._samples: deque[tuple[float, float]] = deque()     # (giờ nhận laptop, nhận − Pi)
        self._min: deque[tuple[float, float]] = deque()         # hàng đơn điệu cho min trượt

    def update(self, t_pi_s: float, received_s: float) -> float:
        """Thêm một mẫu; trả giờ laptop ứng với `t_pi_s`."""
        diff = received_s - t_pi_s
        while self._min and self._min[-1][1] >= diff:
            self._min.pop()
        self._min.append((received_s, diff))
        while self._min and received_s - self._min[0][0] > self.window_s:
            self._min.popleft()
        return t_pi_s + self._min[0][1]

    def current(self) -> float | None:
        """Độ lệch (laptop − Pi) đang dùng, không thêm mẫu; None khi chưa có mẫu nào."""
        return self._min[0][1] if self._min else None


class PiLidarSource:
    source_id = "pi_c1"

    def __init__(self, *, read_timeout_s: float = 1.0, clock=RIG_CLOCK, window_s: float = 30.0, register=None,
                 unregister=None):
        if register is None or unregister is None:
            from autopark.rig.remote_view_link import add_scan_listener, remove_scan_listener
            register, unregister = add_scan_listener, remove_scan_listener
        self.clock = clock
        self.t0: float | None = None
        self.read_timeout_s = read_timeout_s
        self.mirror = False
        self.last_quality = None
        self.last_revolution = None
        self.received = 0
        self.dropped = 0
        self._offset = ClockOffset(window_s)
        self._queue: queue.Queue = queue.Queue(maxsize=4)
        self._lock = threading.Lock()
        self._unregister = unregister
        self._closed = False
        self._listener = self._on_scan
        register(self._listener)

    # ---- luồng Quan sát xe gọi -----------------------------------------------------------------------------------
    def _on_scan(self, scan: LidarScan, t_pi_ns: int, received_perf: float) -> None:
        if self._closed or self.t0 is None:
            return
        local = self._offset.update(t_pi_ns / 1e9, received_perf)
        angles = scan.angles_rad
        if self.mirror:
            angles = tuple(-a for a in angles)
        stamped = replace(scan, stamp=SourceStamp(self.source_id, local - self.t0, frame_id="lidar"),
                          angles_rad=angles)
        with self._lock:
            self.received += 1
            if self._queue.full():                 # luồng đọc chậm: bỏ vòng cũ nhất, giữ vòng mới
                try:
                    self._queue.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass
            self._queue.put_nowait(stamped)

    # ---- giao diện nguồn của ngăn LiDAR --------------------------------------------------------------------------
    def start(self) -> None:
        if self.t0 is None:
            self.t0 = self.clock()

    def now(self) -> float:
        return self.clock() - (self.t0 or 0.0)

    def read(self) -> LidarScan:
        try:
            return self._queue.get(timeout=self.read_timeout_s)
        except queue.Empty:
            raise TimeoutError(f"Chưa có vòng quét C1 từ Pi trong {self.read_timeout_s:g} s: trang Quan sát xe phải "
                               "đang nhận dữ liệu (LiDAR trên xe chỉ mở được qua luồng đó)") from None

    def describe(self) -> dict:
        return {"source": self.source_id, "received": self.received, "dropped": self.dropped}

    def stop(self) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._unregister(self._listener)


def is_pi_key(text: str | None) -> bool:
    return isinstance(text, str) and text.strip().lower() == PI_SOURCE_KEY


__all__ = ["ClockOffset", "PiLidarSource", "PI_SOURCE_KEY", "is_pi_key"]
