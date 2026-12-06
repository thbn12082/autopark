"""Nguồn ToF chỉ đọc cho BEV/FSD, không mở lại ESP32 của phiên đang đo/lái.

Ưu tiên telemetry thật của phiên hiện có (cùng Pi); nếu không có thì giữ một
reservation riêng trong ứng dụng, probe cổng bằng SSH ở luồng nền, và chỉ sau
đó mở SensorMonitor (HELLO/PING, không ARM). Không tham gia điều khiển xe.
"""
from __future__ import annotations

from concurrent.futures import Future
from dataclasses import dataclass
import ipaddress
import math
import threading
import time
from types import SimpleNamespace

from autopark.application.sensor_monitor import SensorMonitor, tof_readings_from_telemetry
from autopark.application.system_soak import probe_pi
from autopark.perception.tof_overlay import TOF_MAX_AGE_S, TofOverlayFrame, build_tof_overlay, empty_tof_overlay
from autopark.rig.remote_view_link import _host_name
from autopark.transport.vehicle_io import SimVehicleIO


RETRY_S = 10.0


def _host_key(host) -> str:
    name = _host_name(host.strip()) if isinstance(host, str) else _host_name(host)
    try:
        return str(ipaddress.ip_address(name))
    except ValueError:
        # Không truy vấn DNS/không đoán rằng hai tên khác nhau là cùng xe.
        return name.removesuffix(".").casefold()


def _same_host(first, second) -> bool:
    try:
        return _host_key(first) == _host_key(second)
    except ValueError:
        return False


def _message(value) -> str:
    return " ".join(str(value).split())[:200]


def _probe_problem(result) -> str | None:
    """Camera/C1 đang được Quan sát Pi dùng là bình thường; chỉ kiểm đúng ESP32."""
    if not isinstance(result, dict) or result.get("ok") is not True:
        detail = result.get("error", "chưa xác nhận được cổng") if isinstance(result, dict) else "probe sai định dạng"
        return f"Không kiểm được cổng ESP32: {_message(detail)}"
    ports = result.get("esp32")
    if (not isinstance(ports, list) or len(ports) != 1 or not isinstance(ports[0], str)
            or not ports[0].startswith("/dev/tty")):
        return "Chưa thấy đúng một ESP32 theo USB ID trên Pi; không mở cổng."
    busy = result.get("busy")
    if not isinstance(busy, dict):
        return "Chưa xác nhận được cổng ESP32 có rảnh; không mở cổng."
    if ports[0] in busy:
        return "Cổng ESP32 đang được dùng; không mở lại hoặc dừng phiên khác."
    power = result.get("power_flags")
    if type(power) is not int or power & 0xffff:
        return "Nguồn Pi thiếu áp/throttle hiện tại hoặc chưa xác minh; không mở cổng ESP32."
    return None


@dataclass
class _ProbeJob:
    host: str
    owner: object
    future: Future
    cancelled: bool = False


class TofOverlaySource:
    """Poll ở luồng UI; probe và đọc serial đều chạy nền. Chỉ dừng monitor do mình tạo.

    `poll(host, False)` hoặc `stop()` tạm ngừng overlay, `close()` ngừng hẳn.
    Không cần poll tiếp sau khi đóng: luồng dọn riêng nhả quyền cổng khi monitor thoát.
    Reservation dùng chung CarConnection, còn cổng từ tiến trình khác được kiểm qua probe.
    """

    def __init__(self, connection, *, clock=time.monotonic, monitor_factory=SensorMonitor, probe=probe_pi):
        self.connection = connection if connection is not None else SimpleNamespace()
        self.clock, self.monitor_factory, self.probe = clock, monitor_factory, probe
        self._host: str | None = None
        self._job: _ProbeJob | None = None
        self._monitor = None
        self._monitor_owner = None
        self._monitor_host: str | None = None
        self._stop_requested = False
        self._retry_at = -math.inf
        self._status = "Chưa có dữ liệu ToF"
        self._closed = False

    def _reserve(self, owner) -> bool:
        reserve = getattr(self.connection, "reserve_tof_overlay", None)
        if callable(reserve):
            return reserve(owner, stop_callback=self.stop)
        # Standalone / fake connection: không cần import Qt vào tầng đọc ESP32.
        if (getattr(self.connection, "tof_overlay_active", False)
                or getattr(self.connection, "sensor_monitor_pending", False)):
            return False
        self.connection._tof_overlay_owner = owner
        self.connection.tof_overlay_active = True
        return True

    def _release(self, owner) -> None:
        if owner is None:
            return
        release = getattr(self.connection, "release_tof_overlay", None)
        if callable(release):
            release(owner)
        elif getattr(self.connection, "_tof_overlay_owner", None) is owner:
            self.connection._tof_overlay_owner = None
            self.connection.tof_overlay_active = False

    def _cancel_probe(self):
        # Probe chỉ đọc tên cổng. Bỏ kết quả khi tab/host đổi, không mở serial từ worker.
        job = self._job
        if job is not None and not job.cancelled:
            job.cancelled = True
            self._release(job.owner)

    def _forget_stopped_monitor(self):
        monitor = self._monitor
        if monitor is None or monitor.running:
            return
        self._release(self._monitor_owner)
        if not self._stop_requested:
            detail = _message(getattr(monitor, "error", "") or "Phiên đọc ToF đã kết thúc")
            self._status = f"{detail} · sẽ thử lại khi cổng rảnh"
            self._retry_at = self.clock() + RETRY_S
        self._monitor = self._monitor_owner = self._monitor_host = None
        self._stop_requested = False

    def _stop_monitor(self):
        if self._monitor is not None:
            if self._monitor.running and not self._stop_requested:
                self._stop_requested = True
                self._monitor.stop()  # SensorMonitor.stop chỉ báo event/đóng SSH ở luồng nền.
            self._forget_stopped_monitor()

    def stop(self) -> None:
        self._host = None
        self._cancel_probe()
        self._stop_monitor()
        self._retry_at = -math.inf
        self._status = "Chưa có dữ liệu ToF"

    def close(self) -> None:
        self._closed = True
        self.stop()

    def _watch_release(self, monitor, owner):
        """Không nhả khóa lúc stop() mới được yêu cầu. Chờ đúng monitor hoàn tất I/O."""
        while monitor.running:
            time.sleep(0.05)
        self._release(owner)

    def _launch_probe(self, host):
        owner = object()
        if not self._reserve(owner):
            return empty_tof_overlay("ESP32 đang được một phiên khác giữ; không mở lại.")
        future = Future()
        self._job = _ProbeJob(host, owner, future)

        def run():
            try:
                future.set_result(self.probe(host))
            except BaseException as exc:
                future.set_exception(exc)

        threading.Thread(target=run, name="autopark-tof-probe", daemon=True).start()
        return empty_tof_overlay("Đang kiểm tra cổng ESP32 trên Pi (chỉ đọc)…")

    def _monitor_frame(self, monitor, *, source: str) -> TofOverlayFrame:
        error = getattr(monitor, "error", "")
        if error:
            return empty_tof_overlay(f"Mất phiên ToF: {_message(error)}")
        if not monitor.running or monitor.stopping:
            return empty_tof_overlay("Phiên ToF đã dừng hoặc đang đóng cổng.")
        latest = monitor.latest_sample()
        if latest is None:
            return empty_tof_overlay(f"{getattr(monitor, 'state', 'Đang chờ')} · chưa có mẫu ToF")
        age = monitor.clock() - latest.at
        if not math.isfinite(age) or not 0 <= age <= TOF_MAX_AGE_S:
            return empty_tof_overlay("Mẫu ToF đã quá hạn; không hiện số đo cũ.")
        return build_tof_overlay(latest.readings[:4], source=source,
                                 firmware=getattr(monitor, "firmware_version", ""), age_s=age)

    def _existing_frame(self, host) -> TofOverlayFrame | None:
        """None chỉ khi không có bất kỳ phiên nào đang mượn ESP32 trong ứng dụng."""
        c = self.connection
        io = getattr(c, "io", None)
        if getattr(c, "connected", False) or getattr(c, "connecting", False) or io is not None:
            if getattr(c, "mode", None) != "pi" or getattr(c, "is_sim", False) or isinstance(io, SimVehicleIO):
                return empty_tof_overlay("Đang có phiên mô phỏng/không phải xe thật; không dùng mẫu đó làm ToF thật.")
            if not _same_host(getattr(c, "target", ""), host):
                return empty_tof_overlay("Phiên điều khiển đang kết nối Pi khác; không dùng chung số đo.")
            if getattr(c, "connecting", False) or io is None or not getattr(io, "connected", False):
                return empty_tof_overlay("Đang chờ telemetry thật của kết nối xe.")
            t = io.latest()
            age = io.now() - t.stamp.t if t is not None else math.inf
            if t is None or not t.stamp.valid or not math.isfinite(age) or not 0 <= age <= TOF_MAX_AGE_S:
                return empty_tof_overlay("Telemetry ToF chưa có hoặc đã quá hạn; không hiện số đo cũ.")
            return build_tof_overlay(tof_readings_from_telemetry(t), source="ESP32 · kết nối xe hiện có",
                                     firmware=getattr(getattr(io, "hello", None), "firmware_version", ""), age_s=age)

        reader = getattr(c, "sensor_monitor_reader", None)
        if getattr(c, "sensor_monitor_active", False) or (reader is not None and reader.running):
            if reader is None:
                return empty_tof_overlay("Trang Cảm biến ESP32 đang mở phiên; chờ bản ghi ToF.")
            if reader.mode not in ("main", "diag"):
                return empty_tof_overlay("Trang Cảm biến ESP32 đang mô phỏng; không dùng số giả trên xe thật.")
            if not _same_host(reader.host, host):
                return empty_tof_overlay("Trang Cảm biến ESP32 đang dùng Pi khác; không mở thêm phiên.")
            return self._monitor_frame(reader, source="ESP32 · trang Cảm biến hiện có")
        return None

    def poll(self, host: str, enabled: bool = True) -> TofOverlayFrame:
        if self._closed or not enabled:
            self.stop()
            return empty_tof_overlay("Đã tắt lớp ToF")
        if getattr(self.connection, "sensor_monitor_pending", False):
            # Người dùng đã yêu cầu đo ở trang Cảm biến ESP32. Không giành lại cổng
            # vừa được watchdog/luồng dọn nền giải phóng, kể cả khi BEV/FSD còn poll.
            self.stop()
            return empty_tof_overlay("Đang nhường cổng cho trang Cảm biến ESP32…")
        try:
            host = _host_key(host)
        except ValueError:
            self.stop()
            return empty_tof_overlay("Chưa có IP Pi hợp lệ để đọc ToF.")

        if self._host != host:
            self.stop()
            self._host = host
        # Không bao giờ mở một phiên song song chỉ vì phiên sẵn có chưa gửi dữ liệu.
        existing = self._existing_frame(host)
        if existing is not None:
            self._cancel_probe()
            self._stop_monitor()
            return existing
        if getattr(self.connection, "requested", False):
            # Quan sát Pi có thể còn camera/C1 khi ESP32 của kết nối chung bị lỗi.
            # Không mở thêm một phiên ESP32 ở đây; bấm Kết nối lại ở trang chung.
            self.stop()
            return empty_tof_overlay("Kết nối xe chưa có telemetry ESP32; chọn Kết nối lại ở trang Kết nối xe.")

        self._forget_stopped_monitor()
        if self._monitor is not None:
            if self._stop_requested or self._monitor_host != host:
                self._stop_monitor()
                return empty_tof_overlay("Đang giải phóng cổng ToF cũ…")
            return self._monitor_frame(self._monitor, source="ESP32 · ToF chỉ đọc")

        job = self._job
        if job is not None:
            if not job.future.done():
                return empty_tof_overlay("Đang kiểm tra cổng ESP32 trên Pi (chỉ đọc)…")
            self._job = None
            if job.cancelled or job.host != host:
                self._release(job.owner)  # token cũ, không ảnh hưởng phiên mới.
            else:
                if getattr(self.connection, "_tof_overlay_owner", None) is not job.owner:
                    return empty_tof_overlay("Phiên ToF không còn giữ quyền cổng ESP32; không mở cổng.")
                try:
                    problem = _probe_problem(job.future.result())
                except BaseException as exc:  # worker bị lỗi/hủy; không ném sang luồng vẽ.
                    problem = f"Không kiểm được cổng ESP32: {_message(exc) or type(exc).__name__}"
                if problem is not None:
                    self._release(job.owner)
                    self._status, self._retry_at = problem, self.clock() + RETRY_S
                    return empty_tof_overlay(problem)
                monitor = None
                try:
                    monitor = self.monitor_factory(host, "main")
                    monitor.start()
                except Exception as exc:
                    if monitor is not None and monitor.running:
                        self._monitor, self._monitor_owner, self._monitor_host = monitor, job.owner, host
                        self._stop_monitor()
                        threading.Thread(target=self._watch_release, args=(monitor, job.owner),
                                         name="autopark-tof-release", daemon=True).start()
                    else:
                        self._release(job.owner)
                    self._status = f"Không mở được phiên ToF: {_message(exc)}"
                    self._retry_at = self.clock() + RETRY_S
                    return empty_tof_overlay(self._status)
                self._monitor, self._monitor_owner, self._monitor_host = monitor, job.owner, host
                self._stop_requested = False
                threading.Thread(target=self._watch_release, args=(monitor, job.owner),
                                 name="autopark-tof-release", daemon=True).start()
                return self._monitor_frame(monitor, source="ESP32 · ToF chỉ đọc")

        if self.clock() < self._retry_at:
            return empty_tof_overlay(self._status)
        return self._launch_probe(host)
