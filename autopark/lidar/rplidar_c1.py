"""Driver RPLIDAR C1 qua UART 460800 (pyserial), chế độ quét Standard, theo hợp đồng `LidarScan`.

    python -m autopark.lidar.rplidar_c1 info
    python -m autopark.lidar.rplidar_c1 stream --seconds 5

Không có `--port` thì mở `lidar_port` của configs/thiet_bi.json (29/09/2026; lidar/port.py).

Đã kiểm chứng trên thiết bị của dự án ngày 22/09/2026 (COM4, model 0x41, firmware 1.2, phần cứng 18):
- Thiết bị công bố hai chế độ quét: 0 "Standard" (200 µs/mẫu, xa nhất 16 m, kiểu trả lời 0x81) và
  1 "DenseBoost" (200 µs/mẫu, 40 m, 0x85, là chế độ "typical"). Driver này chỉ dùng Standard (lệnh 0x20):
  đo được 5,1 kHz, 9,97 Hz, trung vị 508 tia/vòng, bước 0,70°, không lệch byte nào trong 30 nghìn node.
- Mô-tơ tự khởi động khi nhận lệnh SCAN và dừng khi nhận STOP; node đầu tiên đến sau ≈ 2,2 s.
- RESET làm thiết bị khởi động lại và in `RP S2 LIDAR System.\\r\\n` (21 byte) trong ~1 s.
- Không có phản hồi thì khoảng cách 0 và chất lượng 0 đi cùng nhau (0 trường hợp lệch trong 30 nghìn node).

Quy ước thời gian: đồng hồ phiên `clock()` (mặc định `time.monotonic`) trừ mốc lúc `start()`; stamp của một
vòng quét là thời điểm gói byte chứa node cuối của vòng đó về tới máy (trễ tối đa một lần đọc, ≤ 50 ms).
Nguồn trực tiếp không bao giờ trả `None`: hết thời gian chờ thì ném `ScanReadError`, cùng quy ước với
`FrameReadError` của camera, để vòng lặp tiêu thụ không nhầm sự cố với hết dữ liệu.

Byte cũ ở cổng (02/10/2026): trên cổng CP210x (COM3) của bàn thử, `reset_input_buffer()` (PurgeComm) KHÔNG xóa gì —
đo 81 byte trước và sau khi gọi, 23 303 byte khi đang quét. Nên driver bỏ byte cũ bằng cách ĐỌC RA (`_discard_input`):
sau STOP thì đọc tới khi cổng im `drain_quiet_s` (tối đa `drain_max_s`), trước mỗi lệnh hỏi và trước SCAN thì đọc hết
phần đang chờ. Trước bản sửa này, C1 bị một tiến trình chết bỏ lại đang quét (LD-1 lần 1, 02/10/2026) làm lần mở sau
hỏng mãi: mỗi lần thử chỉ đọc 7 byte của mô tả trả lời nên phần ứ tăng 20 byte mỗi lần (LD-1 lần 2: 8151 lỗi "bad
response descriptor" trong 30 phút). Lệnh hỏi vẫn hỏng thì `start()` RESET một lần rồi hỏi lại. Đã thử trên C1 thật:
giết tiến trình đang quét rồi mở lại.

Lỗi của chính cổng nối tiếp trong `read()` (rút cáp USB: pyserial ném `SerialException`, là `OSError`, từ
`in_waiting`/`read`) được ném lại thành `LidarTransportError` — lớp con của `ScanReadError`, giữ lỗi gốc ở
`__cause__` — để nơi gọi chỉ bắt `ScanReadError` cũng không chết với traceback. Khác với hết thời gian chờ, thử đọc
lại trên cùng cổng không giúp gì: phải đóng rồi mở lại cổng. (Thêm tối 24/09/2026; chỉ thử với cổng GIẢ trong
`tests/test_lidar_unplug.py`, CHƯA THỬ rút cáp C1 thật. `close()` vẫn ném `OSError` khi không gửi được STOP qua
cổng đã chết; nơi gọi tự quyết bỏ qua hay báo.)
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import sys
import time

import numpy as np

from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.power_throttling import apply_ecoqos_policy

from .rplidar_protocol import (ANS_DEVICE_HEALTH, ANS_DEVICE_INFO, ANS_LIDAR_CONF, CMD_GET_HEALTH, CMD_GET_INFO,
                               CMD_RESET, CMD_SCAN, CMD_STOP, CONF_SCAN_MODE_ANS_TYPE, CONF_SCAN_MODE_COUNT,
                               CONF_SCAN_MODE_MAX_DISTANCE, CONF_SCAN_MODE_NAME, CONF_SCAN_MODE_TYPICAL,
                               CONF_SCAN_MODE_US_PER_SAMPLE, DESCRIPTOR_LENGTH, SCAN_DESCRIPTOR, DeviceHealth,
                               DeviceInfo, ProtocolError, Revolution, ScanQueue, conf_name, conf_request, conf_u16,
                               conf_u32, parse_descriptor, parse_device_health, parse_device_info, request,
                               revolution_to_scan)

DEFAULT_BAUDRATE = 460800
DRIVER_VERSION = "1.0"


class ScanReadError(RuntimeError):
    """The device did not deliver a full revolution in time; the stream is not over, something is wrong."""


class LidarTransportError(ScanReadError):
    """The serial port itself failed inside `read()` (USB cable pulled, driver error). The original `OSError`
    (pyserial's `SerialException`) is the `__cause__`. Retrying on the same port does not help: close and reopen."""


class RplidarC1Source:
    """Reads revolutions from a C1 and returns each as a `LidarScan`.

    `transport` is any object with `write(bytes)`, `read(n) -> bytes` (returning early after its own timeout),
    `in_waiting`, `reset_input_buffer()` and `close()`: a `serial.Serial`, or a fake in tests.
    """

    def __init__(self, transport, *, source_id: str = "rplidar_c1", clock: Callable[[], float] = time.monotonic,
                 mirror: bool = False, first_revolution_timeout_s: float = 8.0, revolution_timeout_s: float = 1.0,
                 chunk_size: int = 4096, settle_s: float = 0.01, drain_quiet_s: float = 0.05,
                 drain_max_s: float = 1.5):
        if first_revolution_timeout_s <= 0 or revolution_timeout_s <= 0 or chunk_size <= 0:
            raise ValueError("timeouts and chunk size must be > 0")
        self.transport = transport
        self.source_id = source_id
        self.clock = clock
        self.mirror = mirror
        self.first_revolution_timeout_s = first_revolution_timeout_s
        self.revolution_timeout_s = revolution_timeout_s
        self.chunk_size = chunk_size
        self.settle_s = settle_s
        self.drain_quiet_s, self.drain_max_s = drain_quiet_s, drain_max_s     # sau STOP: đọc bỏ tới khi cổng im
        self.discarded_bytes = 0                     # byte cũ đã đọc bỏ (`_discard_input`), cả phiên
        self.skip_next_revolution = False            # sau flush(): vòng đầu có thể là mẩu giả (cắt giữa luồng)
        self.skipped_after_flush = 0
        self.queue = ScanQueue()
        self.t0: float | None = None
        self.info: DeviceInfo | None = None
        self.health: DeviceHealth | None = None
        self.started = False
        self.revolutions = 0
        self.last_quality: np.ndarray | None = None
        self.last_revolution: Revolution | None = None
        self.resets = 0

    @classmethod
    def open(cls, port: str, *, baudrate: int = DEFAULT_BAUDRATE, read_timeout_s: float = 0.05, **kwargs) -> "RplidarC1Source":
        import serial  # pyserial, optional dependency "lidar"

        transport = serial.Serial(port, baudrate, timeout=read_timeout_s)
        return cls(transport, **kwargs)

    # ---- low level -------------------------------------------------------------------------------------------
    def _sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def _read_exact(self, n: int, timeout_s: float) -> bytes:
        deadline = self.clock() + timeout_s
        out = bytearray()
        while len(out) < n:
            chunk = self.transport.read(n - len(out))
            if chunk:
                out += chunk
            elif self.clock() >= deadline:
                break
        return bytes(out)

    def _discard_input(self, quiet_s: float = 0.0, max_s: float = 1.0) -> int:
        """Bỏ byte cũ ở cổng: `reset_input_buffer()` (cổng nào PurgeComm có tác dụng thì xóa ngay), rồi ĐỌC RA phần còn
        lại, vì với cổng CP210x của bàn thử PurgeComm không xóa gì. `quiet_s` = 0: chỉ phần ĐANG chờ lúc gọi (đang quét
        thì không đuổi theo byte mới tới; `flush`, trước mỗi lệnh hỏi, trước SCAN). `quiet_s` > 0 (sau STOP): đọc tiếp
        tới khi cổng im chừng ấy giây, không quá `max_s`. Lỗi cổng (`OSError`) ném ra như trước. Trả số byte đã bỏ."""
        self.transport.reset_input_buffer()
        dropped = 0
        if quiet_s <= 0:
            waiting = int(getattr(self.transport, "in_waiting", 0))
            while waiting > 0:
                chunk = self.transport.read(waiting)
                if not chunk:
                    break
                dropped += len(chunk)
                waiting -= len(chunk)
        else:
            deadline = self.clock() + max_s
            quiet_until = self.clock() + quiet_s
            while self.clock() < deadline:
                waiting = int(getattr(self.transport, "in_waiting", 0))
                if waiting > 0:
                    dropped += len(self.transport.read(waiting))
                    quiet_until = self.clock() + quiet_s
                elif self.clock() >= quiet_until:
                    break
                else:
                    self._sleep(0.002)
        self.discarded_bytes += dropped
        return dropped

    def _query(self, packet: bytes, expected_type: int, timeout_s: float = 1.0) -> bytes:
        self._discard_input()
        self.transport.write(packet)
        raw = self._read_exact(DESCRIPTOR_LENGTH, timeout_s)
        if len(raw) != DESCRIPTOR_LENGTH:
            raise ProtocolError(f"no response descriptor within {timeout_s} s (got {raw.hex()})")
        descriptor = parse_descriptor(raw)
        if descriptor.data_type != expected_type or descriptor.send_mode != 0:
            raise ProtocolError(f"unexpected descriptor {descriptor} for type 0x{expected_type:02x}")
        body = self._read_exact(descriptor.length, timeout_s)
        if len(body) != descriptor.length:
            raise ProtocolError(f"short response body: {len(body)}/{descriptor.length} bytes")
        return body

    def stop_output(self) -> None:
        """STOP: the device stops sending measurements and the motor stops; wait as the protocol requires, then read away
        whatever was still in flight until the port has been quiet for `drain_quiet_s` (02/10/2026)."""
        self.transport.write(request(CMD_STOP))
        self._sleep(self.settle_s)
        self._discard_input(self.drain_quiet_s, self.drain_max_s)
        self.started = False

    # ---- queries ---------------------------------------------------------------------------------------------
    def device_info(self) -> DeviceInfo:
        self.info = parse_device_info(self._query(request(CMD_GET_INFO), ANS_DEVICE_INFO))
        return self.info

    def device_health(self) -> DeviceHealth:
        self.health = parse_device_health(self._query(request(CMD_GET_HEALTH), ANS_DEVICE_HEALTH))
        return self.health

    def motor_pwm_support(self) -> bool | None:
        """Chỉ đọc cờ bo phụ của dòng C1, không gửi tốc độ hay khởi động mô-tơ."""
        if self.started:
            raise RuntimeError("Chỉ đọc cờ điều tốc khi C1 chưa quét")
        # GET_ACC_BOARD_FLAG dùng 4 byte dành riêng, theo SDK SLAMTEC.
        try:
            data = self._query(request(0xFF, bytes(4)), 0xFF, timeout_s=.5)
        except ProtocolError:
            return None
        return bool(int.from_bytes(data, "little") & 1) if len(data) == 4 else None

    def scan_modes(self) -> dict:
        count = conf_u16(self._query(conf_request(CONF_SCAN_MODE_COUNT), ANS_LIDAR_CONF), CONF_SCAN_MODE_COUNT)
        typical = conf_u16(self._query(conf_request(CONF_SCAN_MODE_TYPICAL), ANS_LIDAR_CONF), CONF_SCAN_MODE_TYPICAL)
        modes = []
        for mode in range(count):
            name = conf_name(self._query(conf_request(CONF_SCAN_MODE_NAME, mode), ANS_LIDAR_CONF), CONF_SCAN_MODE_NAME)
            us = conf_u32(self._query(conf_request(CONF_SCAN_MODE_US_PER_SAMPLE, mode), ANS_LIDAR_CONF), CONF_SCAN_MODE_US_PER_SAMPLE)
            distance = conf_u32(self._query(conf_request(CONF_SCAN_MODE_MAX_DISTANCE, mode), ANS_LIDAR_CONF), CONF_SCAN_MODE_MAX_DISTANCE)
            answer = self._query(conf_request(CONF_SCAN_MODE_ANS_TYPE, mode), ANS_LIDAR_CONF)[4]
            modes.append({"id": mode, "name": name, "us_per_sample": us / 256.0, "max_distance_m": distance / 256.0,
                          "answer_type": f"0x{answer:02x}"})
        return {"count": count, "typical": typical, "modes": modes}

    def reset(self, settle_s: float = 1.0) -> bytes:
        """RESET reboots the scanner core; returns the boot banner it prints so a caller can log it."""
        self._discard_input()
        self.transport.write(request(CMD_RESET))
        self._sleep(settle_s)
        banner = bytearray()
        while True:
            chunk = self.transport.read(max(1, int(getattr(self.transport, "in_waiting", 0))))
            if not chunk:
                break
            banner += chunk
        self._discard_input()
        self.resets += 1
        self.started = False
        return bytes(banner)

    # ---- streaming -------------------------------------------------------------------------------------------
    def start(self) -> None:
        """STOP, read info and health (reset once on health ERROR), then SCAN and check its descriptor. A garbled
        answer to the info/health queries (bytes left over from an earlier session) gets one RESET and a second try
        (02/10/2026)."""
        self.stop_output()
        try:
            self.device_info()
            health = self.device_health()
        except ProtocolError:
            self.reset()
            self.stop_output()
            self.device_info()
            health = self.device_health()
        if health.status == 2:
            self.reset()
            health = self.device_health()
            if health.status == 2:
                raise ProtocolError(f"device health ERROR (code {health.error_code}) persists after reset")
        self.t0 = self.clock()
        self._discard_input()
        self.transport.write(request(CMD_SCAN))
        raw = self._read_exact(DESCRIPTOR_LENGTH, 1.0)
        if len(raw) != DESCRIPTOR_LENGTH:
            raise ProtocolError("no scan descriptor")
        descriptor = parse_descriptor(raw)
        if descriptor != SCAN_DESCRIPTOR:
            raise ProtocolError(f"unexpected scan descriptor {descriptor}")
        self.queue = ScanQueue()
        self.started = True

    def now(self) -> float:
        if self.t0 is None:
            raise RuntimeError("session clock starts at start()")
        return max(0.0, self.clock() - self.t0)

    def read(self) -> LidarScan:
        """Blocks until one full revolution is available. Raises `ScanReadError` when none arrives in time, and its
        subclass `LidarTransportError` (from the port's `OSError`) when the serial port fails."""
        try:
            return self._read()
        except OSError as exc:
            raise LidarTransportError(f"{self.source_id}: serial port failed ({type(exc).__name__}: {exc}); "
                                      f"cable unplugged? close and reopen the port") from exc

    def _read(self) -> LidarScan:
        if not self.started:
            self.start()
        revolution = self.queue.pop()
        if revolution is None:
            timeout = self.first_revolution_timeout_s if self.revolutions == 0 else self.revolution_timeout_s
            deadline = self.clock() + timeout
            while revolution is None:
                waiting = int(getattr(self.transport, "in_waiting", 0))
                data = self.transport.read(max(1, min(waiting, self.chunk_size)))
                if data:
                    self.queue.feed(data, self.now())
                    revolution = self.queue.pop()
                if revolution is None and self.clock() >= deadline:   # cả khi byte vẫn tới mà không ghép được vòng
                    raise ScanReadError(f"{self.source_id}: no complete revolution within {timeout:.1f} s "
                                        f"(stats {self.queue.stats()})")
        if self.skip_next_revolution:
            # sau flush(): byte đầu tiên có thể nằm giữa một nút; lúc bộ giải mã dò lại nhịp, một nút giả có cờ bắt đầu
            # làm ra một "vòng" vài tia (đo trên C1 thật 02/10/2026: 4 tia). Bỏ vòng đó, lấy vòng kế.
            self.skip_next_revolution = False
            self.skipped_after_flush += 1
            return self._read()
        self.revolutions += 1
        stamp = SourceStamp(self.source_id, revolution.t_last, True, "lidar")
        scan, quality = revolution_to_scan(revolution, stamp, mirror=self.mirror)
        self.last_quality = quality
        self.last_revolution = revolution
        return scan

    def flush(self) -> None:
        """Drop everything buffered so far (OS buffer and assembled revolutions) after the caller was busy.

        Revolutions are stamped when their bytes ARRIVE at the host; after a long pause the backlog would be
        returned with fresh stamps although it is old. Flushing makes the next revolution genuinely current. The
        backlog is read away (`_discard_input`), since PurgeComm alone clears nothing on the bench's CP210x port.
        """
        self._discard_input()
        self.queue = ScanQueue()
        self.skip_next_revolution = True

    def stats(self) -> dict:
        return {"revolutions_returned": self.revolutions, "resets": self.resets, "discarded_bytes": self.discarded_bytes,
                "skipped_after_flush": self.skipped_after_flush, **self.queue.stats()}

    def describe(self) -> dict:
        """Everything a recording's meta file should know about the device and this driver."""
        return {"driver": "autopark.lidar.rplidar_c1", "driver_version": DRIVER_VERSION, "scan_mode": "Standard (0x20)",
                "mirror": self.mirror, "source_id": self.source_id,
                "device": self.info.to_dict() if self.info else None,
                "health": self.health.to_dict() if self.health else None}

    def stop(self) -> None:
        if self.started:
            self.stop_output()

    def close(self) -> None:
        try:
            self.stop()
        finally:
            self.transport.close()

    def __enter__(self) -> "RplidarC1Source":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def main(argv=None) -> int:
    # trước mọi việc khác; không in gì thêm: rig.may_moi đọc stdout của `info` như JSON (power_throttling.py)
    apply_ecoqos_policy("lidar.rplidar_c1")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    info = sub.add_parser("info", help="device info, health and the scan modes the device announces")
    port_help = "COM port (or auto); default: lidar_port in configs/thiet_bi.json"
    info.add_argument("--port", default=None, help=port_help)
    info.add_argument("--motor-info", action="store_true",
                      help="đọc cờ điều tốc phụ của C1 khi ngừng quét, không đặt tốc độ")
    stream = sub.add_parser("stream", help="print one line per revolution for a few seconds")
    stream.add_argument("--port", default=None, help=port_help)
    stream.add_argument("--seconds", type=float, default=5.0)
    stream.add_argument("--mirror", action="store_true")
    args = parser.parse_args(argv)
    from .port import LidarPortError, lidar_port

    try:
        port = lidar_port(args.port)
    except LidarPortError as exc:
        parser.error(str(exc))
    source = RplidarC1Source.open(port, mirror=getattr(args, "mirror", False))
    try:
        if args.command == "info":
            source.stop_output()
            details = {"device": source.device_info().to_dict(), "health": source.device_health().to_dict(),
                       "scan_modes": source.scan_modes()}
            if args.motor_info:
                details["accessory_motor_pwm"] = source.motor_pwm_support()
            print(json.dumps(details, ensure_ascii=False, indent=2))
            return 0
        source.start()
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            scan = source.read()
            ranges = np.asarray(scan.ranges_m)
            valid = np.isfinite(ranges)
            print(f"t={scan.stamp.t:7.3f}s beams={len(ranges):4d} valid={int(valid.sum()):4d} "
                  f"min={np.nanmin(ranges) if valid.any() else float('nan'):6.3f} m "
                  f"max={np.nanmax(ranges) if valid.any() else float('nan'):6.3f} m", flush=True)
        print(json.dumps(source.stats()))
        return 0
    finally:
        source.close()


if __name__ == "__main__":
    sys.exit(main())
