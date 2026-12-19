"""Chỉ tiến trình Pi cục bộ được mở hai thiết bị. Không cấp lại cổng sau khi lỗi."""
from collections import deque
from contextlib import contextmanager, ExitStack
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock, Thread
from time import perf_counter

from autopark.lidar.rplidar_c1 import RplidarC1Source, DEFAULT_BAUDRATE
from autopark.transport.vehicle_io import SerialVehicleIO, Heartbeat


def _find(vid, pid):
    from serial.tools.list_ports import comports
    ports = [p.device for p in comports() if (p.vid, p.pid) == (vid, pid)]
    if len(ports) != 1:
        raise RuntimeError(f"Cần đúng một thiết bị USB {vid:04x}:{pid:04x}")
    return ports[0]


def _free(port, owner=None):
    # TIOCEXCL không thu hồi mô tả đã mở. So sánh số thiết bị để
    # nhận cả liên kết /dev/serial/by-id và đường dẫn tty trực tiếp.
    import os
    import stat
    device = os.stat(port).st_rdev
    own = Path("/proc")/str(os.getpid())/"fd"/str(owner)
    for fd in Path("/proc").glob("[0-9]*/fd/*"):
        if fd == own:
            continue
        try:
            info = fd.stat()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            # Linux có thể ẩn mô tả của người dùng khác. Hai khóa
            # trên chính tty bên dưới vẫn phải thành công.
            continue
        if stat.S_ISCHR(info.st_mode) and info.st_rdev == device:
            raise RuntimeError(f"Cổng {port} đang có tiến trình khác sử dụng")


@contextmanager
def devices():
    import fcntl
    import termios
    from serial import Serial
    with ExitStack() as stack:
        esp, lidar = _find(0x303A, 0x1001), _find(0x10C4, 0xEA60)
        _free(esp)
        _free(lidar)

        def exclusive(port, baud, timeout):
            serial = stack.enter_context(Serial(port, baudrate=baud, timeout=timeout,
                                               write_timeout=.05, exclusive=True))
            fcntl.ioctl(serial.fileno(), termios.TIOCEXCL)
            return serial

        c1_port = exclusive(lidar, DEFAULT_BAUDRATE, .05)
        board_port = exclusive(esp, 115200, .005)
        _free(lidar, c1_port.fileno())
        _free(esp, board_port.fileno())
        source = RplidarC1Source(c1_port, source_id="pi_lidar",
                                 clock=perf_counter, mirror=False)
        source.stop_output()
        if source.device_health().status != 0:
            raise RuntimeError("C1 báo lỗi phần cứng")
        stack.callback(source.stop_output)
        source.start()
        io = SerialVehicleIO(board_port, port=esp, telemetry_period_ms=20)
        stack.callback(io.close)
        io.connect(timeout_s=3.)
        io.wait_ready(timeout_s=4.)
        if io.hello.firmware_version != "1.13" or not io.hello.manual_drive:
            raise RuntimeError("Cần ESP32 phiên bản 1.13")
        heartbeat = Heartbeat(io)
        heartbeat.start()
        stack.callback(heartbeat.stop)
        yield io, source


class LocalScans:
    """Một luồng duy nhất đọc C1, chuyển nguyên thời điểm cuối vòng sang đồng hồ Pi."""

    def __init__(self, source, consume):
        self.source, self.consume = source, consume
        self.stop = Event()
        self.error = None
        # Giữ đủ cửa sổ sáu giây cả khi tăng tần số quét.
        self.scans = deque(maxlen=256)
        self.lock = Lock()
        self.thread = Thread(target=self._read, name="pi-c1", daemon=True)

    def _read(self):
        try:
            while not self.stop.is_set():
                scan = self.source.read()
                if self.stop.is_set():
                    break
                stamp = replace(scan.stamp, t=self.source.t0+scan.stamp.t)
                scan = replace(scan, stamp=stamp)
                self.consume(scan)
                with self.lock:
                    while self.scans and stamp.t - self.scans[0].stamp.t > 6.:
                        self.scans.popleft()
                    self.scans.append(scan)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            self.stop.set()

    def window(self, after, now):
        with self.lock:
            return [s for s in self.scans if s.stamp.t > after and 0 <= now-s.stamp.t <= 6.]

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        try:
            cancel = getattr(self.source.transport, "cancel_read", None)
            if cancel is not None:
                cancel()
        finally:
            # read() có hạn riêng cho vòng đầu và vòng thường. Đợi
            # nó kết thúc hẳn trước khi gửi STOP tới C1 và đóng USB.
            self.thread.join()
