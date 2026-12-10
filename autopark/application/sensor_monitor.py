"""Giám sát ESP32 chỉ đọc: firmware kiểm tra ASCII hoặc telemetry AutoPark (HELLO/PING, không ARM).

Tỷ lệ hợp lệ và tần số tính trên bản ghi nhận ở laptop, không phải tần số lấy mẫu nội bộ của từng cảm biến.
Trạng thái lắp/hiệu chuẩn là bằng chứng độc lập, không tự chuyển sang sẵn sàng khi có số đo.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import re
import statistics
import threading
import time
from typing import Callable

from autopark.transport import protocol as P
from autopark.transport.tof_channels import LOGICAL_KEYS, load_channel_order, pin_description
from autopark.transport.vehicle_io import (SerialVehicleIO, SPEED_SOURCE_MT6701,
                                           SPEED_SOURCE_SIMULATED, SPEED_SOURCE_UNKNOWN)

PROJECT = Path(__file__).resolve().parents[2]
READINESS_PATH = PROJECT / "configs" / "sensor_readiness.json"
SENSOR_NAMES = {"tof_front": "VL53L1X trước", "tof_rear": "VL53L1X giữa đuôi", "tof_left": "VL53L1X góc sau trái",
                "tof_right": "VL53L1X góc sau phải", "mt6701": "MT6701", "bno085": "BNO085",
                SPEED_SOURCE_UNKNOWN: "Tốc độ (nguồn chưa rõ)",
                SPEED_SOURCE_SIMULATED: "Tốc độ mô phỏng"}
# ToF pins come from the verified position map; other entries describe the wiring design.
_SENSOR_PINS = {
    SPEED_SOURCE_MT6701: "I²C1 SDA GPIO8 · SCL GPIO9",
    "bno085": "SPI CS10 · MOSI11 · SCK12 · MISO13 · INT14 · RST15 · WAKE16",
}


def sensor_pin_description(key: str) -> str:
    """Pinout thiết kế hiện hành; không suy ra chân vật lý chỉ từ HELLO."""
    if key in LOGICAL_KEYS:
        try:
            return pin_description(key)
        except (OSError, ValueError, KeyError, TypeError):
            return "Bảng gán kênh ToF không hợp lệ"
    return _SENSOR_PINS.get(key, "—")


# Binary real-device telemetry has already been reordered by SerialVehicleIO.
# Logical order stays front / rear centre / rear left / rear right; old raw logs are not rewritten.
SENSOR_KEYS = ("tof_front", "tof_rear", "tof_left", "tof_right", SPEED_SOURCE_MT6701, "bno085")
TOF_KEYS = SENSOR_KEYS[:4]
# tof_left/tof_right are the two rear corners. Firmware channel names are historical;
# configs/tof_channels.json binds actual wire channels to these logical positions.
TOF_WORDS = ("truoc", "sau", "trai", "phai")
STALE_S = 1.2
WINDOW_S = 120.0
MIN_TOF_MM, MAX_TOF_MM = 40, 1300  # vùng dùng trong configs/tof_mounts_v0.json, chưa nghiệm thu trên xe


@dataclass(frozen=True)
class Readiness:
    ready: bool
    reason: str
    # Thông tin trình bày độc lập, không tham gia quyết định cho phép chạy xe.
    # True hoặc False là thông tin gá do người lắp báo, None = chưa rõ.
    mounted: bool | None = None
    mount_note: str = ""
    last_observation: str = ""


def sensor_keys(speed_source: str) -> tuple[str, ...]:
    speed = speed_source if speed_source in (SPEED_SOURCE_MT6701,
                                               SPEED_SOURCE_SIMULATED) else SPEED_SOURCE_UNKNOWN
    return (*TOF_KEYS, speed, "bno085")


def _read_profile(path: Path) -> tuple[dict, str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        sensors = data["sensors"]
        if data["schema_version"] != 1 or not isinstance(sensors, dict):
            raise ValueError("schema không phù hợp")
        # Hồ sơ cũ không ghi loại encoder; chỉ có thể chọn MT6701, không chuyển nghiệm thu sang encoder mới.
        source = data.get("speed_source", SPEED_SOURCE_MT6701)
        if source not in (SPEED_SOURCE_MT6701,):
            source = SPEED_SOURCE_UNKNOWN
        return sensors, source
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}, SPEED_SOURCE_UNKNOWN


def configured_speed_source(path: Path = READINESS_PATH) -> str:
    return _read_profile(path)[1]


def speed_source_mismatch(hello, expected: str) -> str | None:
    actual = getattr(hello, "speed_source", SPEED_SOURCE_UNKNOWN)
    if expected not in (SPEED_SOURCE_MT6701,) or actual != expected:
        return (f"Nguồn tốc độ firmware {SENSOR_NAMES.get(actual, SENSOR_NAMES[SPEED_SOURCE_UNKNOWN])} "
                f"không khớp hồ sơ {SENSOR_NAMES.get(expected, SENSOR_NAMES[SPEED_SOURCE_UNKNOWN])}; "
                "không dùng nghiệm thu của nguồn khác")
    return None


def load_readiness(path: Path = READINESS_PATH, *, speed_source: str | None = None) -> dict[str, Readiness]:
    """Thiếu hoặc sai hồ sơ không kế thừa trạng thái hiệu chuẩn của MT6701."""
    sensors, selected = _read_profile(path)
    source = selected if speed_source is None else speed_source
    result = {}
    for key in sensor_keys(source):
        if key in (SPEED_SOURCE_UNKNOWN, SPEED_SOURCE_SIMULATED):
            result[key] = Readiness(False, "Chưa xác định nguồn đo tốc độ thật")
            continue
        row = sensors.get(key)
        if isinstance(row, dict) and isinstance(row.get("ready"), bool) and isinstance(row.get("reason"), str) and row["reason"].strip():
            # Optional metadata is presentation-only. Ignore invalid types rather than ever
            # inferring mounting from ``ready`` or changing the existing readiness gate.
            mounted = row.get("mounted")
            mount_note = row.get("mount_note")
            last_observation = row.get("last_observation")
            result[key] = Readiness(row["ready"], row["reason"],
                                    mounted if type(mounted) is bool else None,
                                    mount_note.strip() if isinstance(mount_note, str) else "",
                                    last_observation.strip() if isinstance(last_observation, str) else "")
        else:
            result[key] = Readiness(False, "Chưa có bằng chứng gá và hiệu chuẩn")
    return result


def readiness_blockers(path: Path = READINESS_PATH) -> list[str]:
    return [f"{SENSOR_NAMES[k]}: {v.reason}" for k, v in load_readiness(path).items() if not v.ready]


@dataclass(frozen=True)
class Reading:
    value: float | None
    unit: str
    valid: bool
    detail: str = ""
    health: bool | None = None  # ToF firmware 1.1: độc lập với khoảng cách; v1.0/ASCII chưa biết


@dataclass(frozen=True)
class Sample:
    at: float
    seq: int
    readings: tuple[Reading, ...]
    imu_events: int | None = None
    state: str = ""
    speed_source: str = SPEED_SOURCE_UNKNOWN


def _number(s: str) -> float | None:
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def tof_reading(value: float | None, status: str = "") -> Reading:
    if value is None:
        return Reading(None, "mm", False, status or "Không có số đo / ngoài tầm")
    if status and status != "range valid":
        return Reading(value, "mm", False, status)
    if not MIN_TOF_MM <= value < MAX_TOF_MM:
        return Reading(value, "mm", False, "Ngoài vùng dùng 40–1300 mm")
    return Reading(value, "mm", True, "Có số đo")


class DiagnosticParser:
    """Tách dòng DOC của firmware/sensor_check, kể cả dòng phân mảnh qua SSH."""

    def __init__(self):
        self.buffer = bytearray()
        self.last_seq: int | None = None
        self.last_events: int | None = None
        self.missed = self.resets = self.malformed = 0

    def feed(self, chunk: bytes, at: float) -> list[Sample]:
        self.buffer.extend(chunk)
        out = []
        while b"\n" in self.buffer:
            line, _, tail = self.buffer.partition(b"\n")
            self.buffer = bytearray(tail)
            row = self.parse(line.decode("ascii", "replace").strip(), at)
            if row is not None:
                out.append(row)
        if len(self.buffer) > 4096:
            self.buffer.clear()
            self.malformed += 1
        return out

    def parse(self, line: str, at: float) -> Sample | None:
        m = re.fullmatch(r"DOC #(\d+) (.*)", line)
        if m is None:
            if line.startswith("DOC #"):
                self.malformed += 1
            return None
        seq, body = int(m[1]), m[2]
        readings = []
        for word in TOF_WORDS:
            v = re.search(rf"\b{word}=(?:--|(\d+)mm\(([^)]*)\))", body)
            if v is None:
                self.malformed += 1
                return None
            readings.append(tof_reading(float(v[1]), v[2]) if v[1] else Reading(None, "mm", False, "Không phản hồi"))
        mt = re.search(r"\bmt6701=(--|[-+\d.]+deg)", body)
        imu = re.search(r"\byaw=([^ ]+)deg imu_su_kien=(\d+)$", body)
        if mt is None or imu is None:
            self.malformed += 1
            return None
        if self.last_seq is not None:
            if seq == self.last_seq:
                return None
            if seq < self.last_seq:
                self.resets += 1
                self.last_events = None
            else:
                self.missed += seq - self.last_seq - 1
        self.last_seq = seq
        angle = _number(mt[1].removesuffix("deg"))
        readings.append(Reading(angle, "°", angle is not None, "Góc thô" if angle is not None else "Lỗi đọc I²C"))
        yaw, events = _number(imu[1]), int(imu[2])
        fresh = yaw is not None and events > 0 and (self.last_events is None or events > self.last_events)
        self.last_events = events
        readings.append(Reading(yaw, "°", fresh, "Góc hướng tương đối" if fresh else "Chưa có sự kiện IMU mới"))
        return Sample(at, seq, tuple(readings), events, "Firmware kiểm tra (không PWM)", SPEED_SOURCE_MT6701)


def tof_readings_from_telemetry(t) -> tuple[Reading, ...]:
    """Bốn ô ToF đúng thứ tự protocol, dùng cả khi chỉ hiển thị (không cần các cảm biến khác)."""
    ranges = [tof_reading(None if i >= len(t.tof_m) or t.tof_m[i] is None else t.tof_m[i] * 1000)
              for i in range(4)]
    healthy = getattr(t, "tof_healthy", None)
    if healthy is not None:
        for i, reading in enumerate(ranges):
            if i >= len(healthy) or healthy[i] is not True:
                ranges[i] = Reading(None, "mm", False, "ToF không khỏe/không có kết quả mới", False)
            elif reading.value is None:
                ranges[i] = Reading(None, "mm", False, "Cảm biến phản hồi; khoảng cách không hợp lệ / ngoài tầm", True)
            else:
                ranges[i] = replace(reading, health=True)
    return tuple(ranges)


def from_telemetry(t, received_at: float, *, speed_source: str = SPEED_SOURCE_UNKNOWN) -> Sample:
    ranges = list(tof_readings_from_telemetry(t))
    speed = None if t.speed_mps is None else t.speed_mps * 1000
    detail = (f"Tốc độ theo {SENSOR_NAMES.get(speed_source, SENSOR_NAMES[SPEED_SOURCE_UNKNOWN])}"
              if speed is not None else "Không có phản hồi tốc độ")
    if speed_source == SPEED_SOURCE_MT6701:
        detail += "; tỉ lệ và dấu theo cấu hình MT6701, cần hiệu chuẩn trên xe"
    ranges.append(Reading(speed, "mm/s", speed is not None, detail))
    gyro = None if t.imu is None else math.degrees(t.imu.gyro_z_rad_s)
    ranges.append(Reading(gyro, "°/s", gyro is not None, "Tốc độ quay" if gyro is not None else "Không có mẫu IMU"))
    return Sample(received_at, t.sequence, tuple(ranges), state=f"{t.state.name} / {t.fault.name}", speed_source=speed_source)


class MonitorPort:
    """Cổng bao an toàn: chỉ cho phép HELLO và PING trong chế độ telemetry, ASCII không ghi byte nào."""

    def __init__(self, port, *, binary: bool):
        self.port, self.binary = port, binary

    @property
    def in_waiting(self):
        return self.port.in_waiting

    def read(self, size=1):
        return self.port.read(size)

    def write(self, data):
        data = bytes(data)
        if not self.binary or not data.endswith(b"\x00") or data.count(b"\x00") != 1:
            raise OSError("Giám sát chỉ đọc: không cho ghi lệnh")
        try:
            msg = P.decode_message(P.raw_from_encoded(data[:-1]))
        except ValueError as exc:
            raise OSError("Khung không hợp lệ") from exc
        if not (isinstance(msg, P.Hello) or (isinstance(msg, P.Request) and msg.action == P.Action.PING)):
            raise OSError("Giám sát không cho phép ARM, DISARM, CLEAR_FAULT hay COMMAND")
        return self.port.write(data)

    def close(self):
        self.port.close()


class SensorTelemetryIO(SerialVehicleIO):
    """VehicleIO cho giám sát: dữ liệu quá hạn chỉ được báo ở snapshot, không phát DISARM tự động của bộ lái."""

    def check(self, now=None):
        # Không có quyền chấp hành ở phiên này; MonitorPort chặn cả lệnh nếu vô tình gọi từ nơi khác.
        pass


@dataclass(frozen=True)
class SensorStats:
    reading: Reading
    count: int
    valid: int
    minimum: float | None
    maximum: float | None
    deviation: float | None
    age: float | None


@dataclass(frozen=True)
class Snapshot:
    state: str
    error: str
    connected_port: str
    total: int
    missed: int
    malformed: int
    resets: int
    rate: float
    max_gap: float
    age: float | None
    imu_rate: float | None
    board: str
    sensors: tuple[SensorStats, ...]
    speed_source: str = SPEED_SOURCE_UNKNOWN
    firmware_version: str = ""  # HELLO_ACK của bo thật; trống trước bắt tay, ASCII, mô phỏng.


def _snapshot_from_rows(rows, now, *, state, error, connected_port, total, missed, malformed, resets,
                        speed_source, firmware_version) -> Snapshot:
    """Tính cùng một cửa sổ thống kê cho nguồn đo riêng và phiên kết nối chung."""
    latest = rows[-1] if rows else None
    gaps = [b.at - a.at for a, b in zip(rows, rows[1:])]
    duration = rows[-1].at - rows[0].at if len(rows) > 1 else 0.0
    rate = (len(rows) - 1) / duration if duration > 0 else 0.0
    age = max(0.0, now - latest.at) if latest else None
    imu_rate = None
    if duration > 0 and rows[0].imu_events is not None and latest.imu_events is not None:
        if latest.imu_events >= rows[0].imu_events and all(b.seq > a.seq for a, b in zip(rows, rows[1:])):
            imu_rate = (latest.imu_events - rows[0].imu_events) / duration
    stats = []
    for i in range(6):
        valid = [r for r in rows if r.readings[i].valid and r.readings[i].value is not None]
        values = [r.readings[i].value for r in valid]
        stats.append(SensorStats(latest.readings[i] if latest else Reading(None, "", False, "Chưa có dữ liệu"),
                                 len(rows), len(valid), min(values) if values else None, max(values) if values else None,
                                 statistics.pstdev(values) if values else None,
                                 max(0.0, now - valid[-1].at) if valid else None))
    return Snapshot(state, error, connected_port, total, missed, malformed, resets,
                    rate, max(gaps, default=0.0), age, imu_rate, latest.state if latest else "—", tuple(stats),
                    latest.speed_source if latest else speed_source, firmware_version)


class SharedSensorMonitor:
    """Quan sát các khung đã nhận bởi CarConnection, không đọc/ghi hoặc sở hữu VehicleIO.

    CarConnection cấp một adapter mới cho mỗi kết nối; chủ đọc hiện tại (kết nối
    chung hoặc phiên Đỗ xe) gọi ``ingest(frames)`` sau mỗi lần poll/advance,
    CarConnection gọi ``finish`` khi đóng hoặc mất liên lạc. Dấu thời
    gian theo đồng hồ io để không làm mới dữ liệu cũ khi đổi tab.
    """

    def __init__(self, io, host: str, mode: str):
        if mode not in ("pi", "main", "sim"):
            raise ValueError("Không hỗ trợ chế độ kết nối chung")
        self.io = io
        self.host = host
        self.mode = "sim" if mode == "sim" else "main"
        self.clock = io.now
        hello = getattr(io, "hello", None)
        self.speed_source = (SPEED_SOURCE_SIMULATED if self.mode == "sim" else
                             getattr(hello, "speed_source", SPEED_SOURCE_UNKNOWN))
        self.firmware_version = "" if self.mode == "sim" else getattr(hello, "firmware_version", "")
        self.connected_port = "Mô phỏng local" if self.mode == "sim" else (getattr(io, "port", None) or host)
        self.state, self.error = "Đang đọc chung", ""
        self._rows: deque[Sample] = deque(maxlen=10000)
        self._lock = threading.Lock()
        self._active = True
        self.total = self.missed = self.malformed = self.resets = 0

    @property
    def running(self):
        return self._active and self.io.connected

    @property
    def stopping(self):
        return False  # Adapter không sở hữu cổng, không có thao tác stop() hay close().

    def ingest(self, frames):
        """Chỉ dùng telemetry đã giải mã; không poll(), không gửi lệnh từ tab cảm biến."""
        with self._lock:
            if not self.running:
                return
            now = self.clock()
            for frame in frames:
                at = frame.stamp.t
                if not frame.stamp.valid or not math.isfinite(at) or at > now:
                    continue
                last = self._rows[-1] if self._rows else None
                # wait_ready()/latest() có thể lặp trong lô poll sau. Không tính hai lần
                # và không đưa bản ghi đến muộn trước mẫu đã hiển thị.
                if last is not None and (at < last.at or
                        (at == last.at and not 0 < (frame.sequence - last.seq) & 0xffff < 0x8000)):
                    continue
                self._rows.append(from_telemetry(frame, at, speed_source=self.speed_source))
                self.total += 1
            stats = self.io.stats
            self.missed = stats.device_messages_missed + getattr(stats, "telemetry_unpolled_dropped", 0)
            self.malformed = self.io.parser.stats.errors + stats.bad_values + stats.link_errors

    def finish(self, reason: str = "Đã ngắt kết nối") -> None:
        with self._lock:
            self._active = False
            self._rows.clear()
            self.state = reason

    def snapshot(self) -> Snapshot:
        now = self.clock()
        with self._lock:
            rows = [r for r in self._rows if now - WINDOW_S <= r.at <= now] if self.running else []
            return _snapshot_from_rows(rows, now, state=self.state, error=self.error,
                                       connected_port=self.connected_port, total=self.total, missed=self.missed,
                                       malformed=self.malformed, resets=self.resets, speed_source=self.speed_source,
                                       firmware_version=self.firmware_version)

    def latest_sample(self) -> Sample | None:
        with self._lock:
            return self._rows[-1] if self.running and self._rows else None

    def samples_since(self, at: float) -> tuple[Sample, ...]:
        with self._lock:
            return tuple(row for row in self._rows if row.at >= at) if self.running else ()


class SensorMonitor:
    """Một phiên, chạy I/O nền và giữ cửa sổ tối đa 120 s. Không chọn tự động chế độ firmware."""

    def __init__(self, host: str, mode: str, *, port_factory: Callable | None = None, clock=time.monotonic):
        if mode not in ("diag", "main", "sim"):
            raise ValueError("Chế độ giám sát không hợp lệ")
        self.host, self.mode, self.clock = host, mode, clock
        self.port_factory = port_factory or self._open_pi
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._port = None
        self._rows: deque[Sample] = deque(maxlen=10000)
        self.state, self.error, self.connected_port = "Đang kết nối", "", ""
        self.speed_source = (SPEED_SOURCE_MT6701 if mode == "diag" else
                             SPEED_SOURCE_SIMULATED if mode == "sim" else SPEED_SOURCE_UNKNOWN)
        self.firmware_version = ""
        self.total = self.missed = self.malformed = self.resets = 0
        self._thread = threading.Thread(target=self._run, name="autopark-sensor-monitor", daemon=True)
        self._close_thread: threading.Thread | None = None

    @staticmethod
    def _open_pi(host):
        from autopark.transport.ssh_serial import SshSerialPort
        return SshSerialPort.to_pi(host, timeout=0.05)

    def start(self):
        self._thread.start()
        return self

    @property
    def running(self):
        # stop() có thể đóng SSH ở một luồng khác. SshSerialPort.close() đánh dấu
        # _closed trước khi chờ process thoát: close lần thứ hai trong _run/finally
        # có thể trả về sớm, nên phải giữ quyền cổng tới khi cả hai luồng kết thúc.
        with self._lock:
            close_thread = self._close_thread
        return self._thread.is_alive() or (close_thread is not None and close_thread.is_alive())

    @property
    def stopping(self):
        return self._stopping.is_set()

    def stop(self):
        self._stopping.set()
        # Không chờ SSH ở luồng UI: đóng cổng nền để hủy wait_ready/mất mạng.
        with self._lock:
            port = self._port
            if port is not None and self._close_thread is None:
                self._close_thread = threading.Thread(target=port.close, name="autopark-sensor-close", daemon=True)
                self._close_thread.start()

    def join(self, timeout=5.0):
        started = time.monotonic()
        self._thread.join(timeout)
        with self._lock:
            close_thread = self._close_thread
        if close_thread is not None:
            remaining = None if timeout is None else max(0.0, timeout - (time.monotonic() - started))
            close_thread.join(remaining)

    def _record(self, rows):
        with self._lock:
            for row in rows:
                self._rows.append(row)
                self.total += 1

    def _run(self):
        from autopark.transport.vehicle_io import SimVehicleIO, VehicleIOError
        io = None
        port = None
        try:
            if self.mode != "sim":
                port = self.port_factory(self.host)
                with self._lock:
                    self._port = port
                if self._stopping.is_set():
                    return
                self.connected_port = port.wait_ready()
            else:
                self.connected_port = "Mô phỏng local"
            self.state = "Đang đọc"
            if self.mode == "diag":
                parser = DiagnosticParser()
                read_port = MonitorPort(port, binary=False)
                opened = self.clock()
                while not self._stopping.is_set():
                    data = read_port.read(min(read_port.in_waiting or 1, 8192))
                    if data:
                        rows = parser.feed(data, self.clock())
                        self._record(rows)
                        self.missed, self.malformed, self.resets = parser.missed, parser.malformed, parser.resets
                    if self.total == 0 and self.clock() - opened > 10:
                        raise OSError("Không nhận được dòng DOC; kiểm tra đúng firmware kiểm tra cảm biến")
            else:
                if self.mode == "sim":
                    io = SimVehicleIO.from_files(PROJECT / "configs" / "vehicle_io_sim.json")
                    io.connect(timeout_s=4.0)
                else:
                    io = SensorTelemetryIO(MonitorPort(port, binary=True), telemetry_timeout_s=0.5,
                                           tof_channel_order=load_channel_order())
                    # USB mở lại có thể reset ESP32; driver thật khởi tạo trước khi lõi tiếp nhận HELLO.
                    # Giữ cổng mở, chờ boot rồi bắt tay; nếu lỡ gói đầu thì thử lại cùng cổng, tuyệt đối không ARM.
                    self.state = "Đang chờ ESP32 khởi động"
                    if self._stopping.wait(3.0):
                        return
                    try:
                        io.connect(timeout_s=4.0)
                    except VehicleIOError:
                        if self._stopping.wait(1.0):
                            return
                        io.connect(timeout_s=4.0)
                    with self._lock:
                        self.speed_source = getattr(io.hello, "speed_source", SPEED_SOURCE_UNKNOWN)
                        self.firmware_version = getattr(io.hello, "firmware_version", "")
                        self.state = "Đang đọc"
                opened = self.clock()
                while not self._stopping.is_set():
                    if io.now() - io.last_tx_time >= 0.2:
                        io.ping()
                    frames = io.advance(0.02) if self.mode == "sim" else io.poll(block=False)
                    self._record(from_telemetry(t, self.clock(), speed_source=self.speed_source) for t in frames)
                    self.missed = io.stats.device_messages_missed
                    self.malformed = io.parser.stats.errors + io.stats.bad_values + io.stats.link_errors
                    if not io.connected:
                        raise OSError("Mất liên lạc telemetry")
                    if self.total == 0 and self.clock() - opened > 5:
                        raise OSError("Đã nhận HELLO_ACK nhưng không có telemetry")
                    self._stopping.wait(0.02)
        except Exception as exc:
            if not self._stopping.is_set():
                self.error = str(exc) or type(exc).__name__
        finally:
            try:
                if io is not None:
                    io.close()  # chỉ đóng cổng, không gọi shutdown_io()/stop()/arm()
                elif port is not None:
                    port.close()
            except OSError as exc:
                if not self._stopping.is_set():
                    self.error = self.error or str(exc)
            finally:
                with self._lock:
                    self._port = None
                self.state = "Lỗi" if self.error else "Đã dừng"

    def snapshot(self) -> Snapshot:
        now = self.clock()
        with self._lock:
            rows = [r for r in self._rows if r.at >= now - WINDOW_S]
            total = self.total
            firmware_version = self.firmware_version
            speed_source = self.speed_source
        return _snapshot_from_rows(rows, now, state=self.state, error=self.error,
                                   connected_port=self.connected_port, total=total, missed=self.missed,
                                   malformed=self.malformed, resets=self.resets, speed_source=speed_source,
                                   firmware_version=firmware_version)

    def samples_since(self, at: float) -> tuple[Sample, ...]:
        """Bản ghi thô trong bộ nhớ hữu hạn, cùng đồng hồ nhận của monitor (không mở lại cổng)."""
        with self._lock:
            return tuple(row for row in self._rows if row.at >= at)

    def latest_sample(self) -> Sample | None:
        """Đọc mẫu cuối O(1) để chia sẻ hiển thị; người dùng phải kiểm tra tuổi và trạng thái phiên."""
        with self._lock:
            return self._rows[-1] if self._rows else None
