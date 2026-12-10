"""Kết nối xe (thêm 26/11/2026): một kết nối tới bo ESP32 dùng chung cho cả cửa sổ AutoPark, và tab để mở/ngắt nó.

```
Kết nối xe (tab) ── CarConnection (một đối tượng cho cả app) ──┬── Lái tay: đặt command_source, đọc trạng thái
                                                               └── (các tab sau này)
CarConnection
├── Xe thật ..... ssh xe@<ip> → cầu nối trên Pi → USB → ESP32 (transport/ssh_serial.py)
├── Mô phỏng .... SimVehicleIO + FirmwareModel, không cần xe
└── nhịp 50 Hz .. đọc telemetry; có command_source thì gửi lệnh của nó, không thì chỉ PING giữ liên lạc
```

Kết nối chỉ HELLO và đọc telemetry, KHÔNG tự ARM. Chỉ thao tác Bật lái (ARM) rõ ràng mới cấp quyền gửi lệnh lái.
Mỗi lệnh có hạn ngắn (150–250 ms), nên app treo hay Wi-Fi rớt thì firmware tự về trung tính. `stop()` (DỪNG) gửi lệnh
dừng rồi DISARM; `arm()` (Bật lái) cho chạy lại. Tab Kết nối xe đóng (thoát app) thì kết nối được ngắt: xe về trung
tính, DISARM, đóng SSH.
"""
from __future__ import annotations

from concurrent.futures import Future
import math
from pathlib import Path
import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from autopark.transport.protocol import ResetReason, State
from autopark.transport.vehicle_io import SerialVehicleIO, SimVehicleIO, VehicleIO, VehicleIOError, VehicleLimits
from autopark.ui import theme

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SIM_CONFIG = PROJECT_ROOT / "configs" / "vehicle_io_sim.json"

TICK_MS = 20                      # 50 lệnh/giây, như thu_ban_pwm.py
PING_IDLE_S = 0.2
# Góc lái hết cỡ lấy từ giới hạn bo báo trong HELLO_ACK. Env esp32s3_16mb_pwm đặt nó bằng nửa tầm servo (1 mrad ≈ 1 µs
# quanh 1500; AP_MAX_STEER_MRAD, platformio.ini), nên vô lăng hết cỡ = servo ở mép giới hạn firmware. Chưa kết nối thì
# hiển thị theo giá trị này.
DEFAULT_STEER_LIMIT_RAD = 0.30
SERVO_CENTER_US = 1500
SERVO_US_PER_RAD = 1000
FALLBACK_MAX_SPEED_MPS = 0.30
LOG_LIMIT = 300
HANDOFF_TIMEOUT_S = 15.0          # không mở cổng mới nếu phiên cũ chưa nhả; cho phép người dùng hủy/thử lại

MODES = (("pi", "Xe thật"), ("sim", "Mô phỏng"))
VALIDITY_S = {"pi": 0.25, "sim": 0.15}
TELEMETRY_TIMEOUT_S = {"pi": 0.5, "sim": 0.3}
STEPS = {
    "pi": ("Raspberry Pi", "ESP32", "Xác nhận", "Dữ liệu"),
    "sim": ("Xe mô phỏng", "Khởi động", "Xác nhận", "Dữ liệu"),
}
STATE_TEXT = {State.BOOT: "đang khởi động", State.DISARMED: "tắt lái (DISARMED)", State.ARMED: "sẵn sàng (ARMED)",
              State.RUNNING: "đang nhận lệnh (RUNNING)", State.FAULT: "lỗi (FAULT)"}


# ------------------------------------------------------------------------------------------------ mở liên kết (nền)
class Connector:
    """Mở liên kết và nhận telemetry trong luồng nền (SSH có thể chờ người dùng gõ mật khẩu). Không tự ARM/clear fault.
    `step` là bước đang làm (chỉ số
    trong STEPS); `result` = (io, None) hoặc (None, lỗi) khi xong; `cancel()` đóng cổng đang chờ."""

    def __init__(self, mode: str, target: str, *, sim_config: Path = SIM_CONFIG):
        self.mode, self.target, self.sim_config = mode, target, sim_config
        self.result: tuple[VehicleIO | None, str | None] | None = None
        self.step = 0
        self.pi_port = ""                 # cổng ESP32 trên Pi, biết sau bước 2
        self.cancelled = False
        self._cancel_event = threading.Event()
        self._port = None
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="autopark-car-connect", daemon=True)

    def start(self) -> "Connector":
        self._thread.start()
        return self

    def run_now(self) -> tuple[VehicleIO | None, str | None]:
        self._run()
        return self.result

    def done(self) -> bool:
        return self.result is not None

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            self._cancel_event.set()
            io = self.result[0] if self.result is not None else None
        if io is not None:                  # vẫn chỉ là phiên quan sát, không gửi lệnh điều khiển
            try:
                io.close()
            except OSError:
                pass
        port = self._port
        if port is not None:
            try:
                port.close()
            except OSError:
                pass

    def _open(self) -> VehicleIO:
        timeout = TELEMETRY_TIMEOUT_S[self.mode]
        if self.mode == "sim":
            io = SimVehicleIO.from_files(self.sim_config, telemetry_timeout_s=timeout)
            self.step = 1
            return io
        from autopark.transport.ssh_serial import SshSerialPort
        from autopark.transport.tof_channels import load_channel_order

        tof_order = load_channel_order()

        port = SshSerialPort.to_pi(self.target)
        self._port = port
        if self.cancelled:
            port.close()
        port.wait_ready()                   # SSH (mật khẩu) rồi Pi mở ESP32; lời chào chỉ tới sau cả hai
        self.pi_port = port.port
        self.step = 2
        return SerialVehicleIO(port, port=f"ssh://xe@{self.target}{port.port}", telemetry_timeout_s=timeout,
                               tof_channel_order=tof_order)

    def _run(self) -> None:
        io = None
        try:
            io = self._open()
            self.step = 2
            # Mở USB có thể reset bo; tương tự SensorMonitor, đợi firmware khởi động và thử lại
            # HELLO trên CHÍNH cổng đó nếu gói đầu bị lỡ. Không reset/cấp quyền lái để "kết nối".
            if self.mode == "pi" and self._cancel_event.wait(3.0):
                raise VehicleIOError("Đã hủy")
            try:
                io.connect(timeout_s=4.0 if self.mode == "pi" else 2.0)
            except VehicleIOError:
                if self.mode != "pi" or self._cancel_event.wait(1.0):
                    raise
                io.connect(timeout_s=4.0)
            self.step = 3
            io.wait_ready(timeout_s=3.0)
            with self._lock:
                if not self.cancelled:
                    self.step = 4
                    self.result = (io, None)
                    return
            raise VehicleIOError("Đã hủy")
        except (OSError, ValueError, VehicleIOError) as exc:
            if io is not None:
                try:
                    io.close()
                except OSError:
                    pass
            elif self._port is not None:
                self._port.close()
            self.result = (None, "Đã hủy kết nối" if self.cancelled else (str(exc) or type(exc).__name__))


def shutdown_io(io: VehicleIO, *, strict_close: bool = False) -> None:
    """Về trung tính rồi đóng; chủ đóng nền có thể yêu cầu báo lỗi nếu chưa xác nhận nhả cổng."""
    try:
        if io.connected:
            io.stop()
            io.disarm(timeout_s=0.3)
    except (OSError, VehicleIOError):
        pass
    try:
        io.close()
    except OSError:
        if strict_close:
            raise


# ------------------------------------------------------------------------------------------------ kết nối dùng chung
class CarConnection(QObject):
    """Kết nối dùng chung; trạng thái và nhịp Qt ở UI, mở/đóng I/O ở worker có quyền cổng.

    Phiên tự đỗ đang mượn I/O vẫn đóng đồng bộ để không phát sinh hai chủ poll/gửi.
    """

    logged = Signal(str)
    armed = Signal()                      # các tab xóa phím/lệnh cũ trước khi gửi lệnh mới

    def __init__(self, *, connector_factory: Callable[[str, str], Connector] = Connector,
                 clock: Callable[[], float] = time.perf_counter, auto_tick: bool = True):
        super().__init__()
        self.connector_factory = connector_factory
        self.clock = clock
        self.mode = "pi"
        self.target = ""
        self.io: VehicleIO | None = None
        self.connector: Connector | None = None
        self.requested = False             # IP do người dùng yêu cầu; chỉ Ngắt kết nối mới xóa ý định này
        self._pending_connect = False      # đang đợi các phiên đọc riêng của app nhả cổng
        self._pending_at = -math.inf
        self._retiring_connector: Connector | None = None
        self.shared_sensor_monitor = None  # adapter chỉ đọc telemetry của chính io này
        self.pi_port = ""
        self.driving_allowed = False        # False sau DỪNG; Bật lái (ARM) mới cho chạy lại
        self.sensor_monitor_active = False  # trang giám sát giữ cổng riêng, không chen HELLO/ARM vào phiên đó
        self.sensor_monitor_reader = None   # chia sẻ bản ghi đang có, không mở thêm cổng ESP32
        self.sensor_monitor_pending = False # người dùng đang chờ phiên ToF nhả cổng để bắt đầu đo
        self._tof_overlay_owner = None      # một phiên đọc ToF riêng, khác với trang giám sát
        self._tof_overlay_stop = None       # chỉ được yêu cầu dừng phiên do chính lớp ToF này mở
        self._tof_overlay_lock = threading.Lock()  # watcher nền có thể nhả quyền cổng
        self.failed_step: int | None = None
        self.last_error = ""
        self.lost = False                   # đã kết nối rồi mất (khác với chưa từng kết nối)
        # Tab lái đặt hàm này: trả (tốc độ m/s có dấu, góc lái rad); bị kẹp theo giới hạn bo trước khi gửi.
        self.command_source: Callable[[], tuple[float, float]] | None = None
        self.last_command = (0.0, 0.0)
        self.lines: list[str] = []
        self._armed_at = -math.inf          # io.now() lúc ARM xong: telemetry cũ hơn mốc này chưa kịp báo ARMED
        # Quyền lái độc quyền của phiên Đỗ xe (07/12/2026): khi có chủ, nhịp 50 Hz không poll/gửi gì, Lái tay không gửi
        # được; VehicleLink của phiên đỗ tự poll, gửi lệnh và dừng xe trên chính io này (không mở cổng thứ hai).
        self._autopark_owner = None
        self._last_tick = clock()
        self._disconnect_future: Future[None] | None = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        if auto_tick:
            self.timer.start(TICK_MS)

    # ---- thông tin ----------------------------------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.io is not None and not self.disconnecting

    @property
    def disconnecting(self) -> bool:
        """Cổng vẫn được giữ trong lúc worker dừng/DISARM/đóng; không cấp cho reader mới."""
        future = self._disconnect_future
        return future is not None and (not future.done() or future.exception() is not None)

    @property
    def connecting(self) -> bool:
        return (self.disconnecting or self.connector is not None or self._pending_connect
                or (self._retiring_connector is not None and not self._retiring_connector.done()))

    @property
    def tof_overlay_active(self) -> bool:
        with self._tof_overlay_lock:
            return self._tof_overlay_owner is not None

    def reserve_tof_overlay(self, owner, stop_callback: Callable[[], None] | None = None) -> bool:
        """Dành cổng cho ToF chỉ đọc; không chen vào phiên lái hoặc phiên đo đang giữ cổng."""
        with self._tof_overlay_lock:
            if (self.requested or self.connected or self.connecting or self.sensor_monitor_active or self.sensor_monitor_pending
                    or (self.sensor_monitor_reader is not None and self.sensor_monitor_reader.running)
                    or self._tof_overlay_owner is not None):
                return False
            self._tof_overlay_owner = owner
            self._tof_overlay_stop = stop_callback
            return True

    def request_tof_overlay_stop(self) -> bool:
        """Nhường cổng cho trang cảm biến: chỉ yêu cầu đóng phiên ToF của app, không chờ I/O."""
        with self._tof_overlay_lock:
            callback = self._tof_overlay_stop if self._tof_overlay_owner is not None else None
        if not callable(callback):
            return False
        # Không giữ lock trong callback vì hủy probe có thể trả quyền cổng ngay.
        callback()
        return True

    def release_tof_overlay(self, owner) -> None:
        """Chỉ trả chỗ của đúng phiên. Luồng dọn nền gọi sau khi monitor đã đóng cổng."""
        with self._tof_overlay_lock:
            if self._tof_overlay_owner is owner:
                self._tof_overlay_stop = None
                self._tof_overlay_owner = None

    @property
    def is_sim(self) -> bool:
        return isinstance(self.io, SimVehicleIO)

    @property
    def limits(self) -> VehicleLimits | None:
        return self.io.hello.limits if self.io is not None and self.io.hello is not None else None

    def steer_limit(self) -> float:
        """Góc lái ứng với hết lái: giới hạn bo báo (firmware thật đặt bằng nửa tầm servo)."""
        return self.limits.max_steer_rad if self.limits is not None else DEFAULT_STEER_LIMIT_RAD

    def servo_us(self, steer_rad: float) -> int:
        """Xung servo (µs) mà firmware xuất cho góc lái này: 1500 + 1000·rad (main.cpp), kẹp theo giới hạn góc lái."""
        lim = self.steer_limit()
        return SERVO_CENTER_US + round(min(lim, max(-lim, steer_rad)) * SERVO_US_PER_RAD)

    def max_speed(self) -> float:
        return self.limits.max_speed_mps if self.limits is not None else FALLBACK_MAX_SPEED_MPS

    def board_state(self) -> State | None:
        """Trạng thái bo theo telemetry mới nhất; telemetry gửi trước lúc ARM xong (bo đã trả ACK OK) coi là ARMED."""
        latest = self.io.latest() if self.io is not None else None
        if latest is None:
            return None
        if latest.stamp.t < self._armed_at and latest.state == State.DISARMED:
            return State.ARMED
        return latest.state

    def can_drive(self) -> bool:
        return (not self.disconnecting and self.io is not None and self._autopark_owner is None and self.driving_allowed
                and not self.io.rearm_required and self.board_state() in (State.ARMED, State.RUNNING))

    def can_arm(self) -> bool:
        return (not self.disconnecting and self.io is not None and self._autopark_owner is None and self.io.connected
                and self.io.hello is not None and not self.io.hello.sensor_only and not self.can_drive())

    # ---- quyền lái của phiên Đỗ xe (07/12/2026) -----------------------------------------------------------------
    @property
    def autopark_active(self) -> bool:
        return self._autopark_owner is not None

    def autopark_blocker(self) -> str | None:
        """Lý do chưa cho phiên Đỗ xe mượn io (None = được)."""
        if self.disconnecting:
            return "Kết nối cũ chưa đóng xong; chưa cấp quyền lái hoặc mở cổng mới"
        if self.io is None or not self.io.connected:
            return "Chưa kết nối xe ở tab Kết nối xe"
        if isinstance(self.io, SimVehicleIO):
            return "Kết nối chung đang ở chế độ mô phỏng; Đỗ xe dùng bo mô phỏng riêng"
        if self.io.hello is None:
            return "Bo chưa trả lời HELLO"
        if self._autopark_owner is not None:
            return "Đỗ xe đang giữ quyền lái"
        latest = self.io.latest()               # trạng thái bo thật trong telemetry mới nhất (sau DỪNG là DISARMED)
        if self.driving_allowed or (latest is not None and latest.state in (State.ARMED, State.RUNNING)):
            return "Lái tay đang bật lái: bấm DỪNG ở tab Lái tay trước"
        if self.sensor_monitor_active:
            return "Trang Cảm biến ESP32 đang giữ cổng đo riêng"
        return None

    def acquire_autopark(self, owner) -> VehicleIO:
        """Cho phiên Đỗ xe mượn độc quyền io đang mở. Lỗi → RuntimeError với lý do tiếng Việt."""
        problem = self.autopark_blocker()
        if problem is not None:
            raise RuntimeError(problem)
        self._autopark_owner = owner
        self.driving_allowed = False
        self.last_command = (0.0, 0.0)
        self.log("Đỗ xe giữ quyền lái (Lái tay tạm khóa)")
        return self.io

    def release_autopark(self, owner) -> None:
        """Trả quyền lái. Phiên đỗ đã gửi enable=0 + DISARM trước khi trả; Lái tay phải Bật lái lại."""
        if self._autopark_owner is not owner:
            return
        self._autopark_owner = None
        self.driving_allowed = False
        self._last_tick = self.clock()
        self.log("Đỗ xe trả quyền lái")

    def step(self) -> int:
        return self.connector.step if self.connector is not None else (4 if self.io is not None else 0)

    def status(self) -> tuple[str, str]:
        """(chữ, sắc thái "ok"/"warn"/"bad"/"") cho ô trạng thái của mọi tab."""
        if self.disconnecting:
            return ("Không đóng được kết nối cũ", "bad") if self._disconnect_future.done() else (
                "Đang đóng kết nối cũ", "warn")
        if self._pending_connect:
            return "Đang chờ cổng ESP32 được nhả", "warn"
        if self._retiring_connector is not None and not self._retiring_connector.done():
            return "Đang đóng kết nối cũ", "warn"
        if self.connector is not None:
            wait = " · gõ mật khẩu Pi trong cửa sổ dòng lệnh" if self.mode == "pi" and self.connector.step == 0 else ""
            return f"Đang kết nối{wait}", "warn"
        if self.io is None:
            if self.lost:
                return "Mất kết nối", "bad"
            return ("Không kết nối được", "bad") if self.last_error else ("Chưa kết nối xe", "")
        if self._autopark_owner is not None:
            return "Đã kết nối · Đỗ xe đang giữ quyền lái", "warn"
        if self.can_drive():
            return "Đã kết nối · sẵn sàng lái", "ok"
        if self.io.rearm_required:
            if not self.io.telemetry_fresh():
                return "Mất liên lạc · tắt lái", "bad"
            if not self.io.hello.sensor_only:
                return "Đã có lại telemetry · tắt lái", "warn"
        latest = self.io.latest()
        if latest is not None and latest.state == State.FAULT:
            return f"Đã kết nối · lỗi bo: {latest.fault.name}", "bad"
        if self.io.hello.sensor_only:
            return "Đã kết nối · firmware chỉ đo", "ok"
        return "Đã kết nối · tắt lái", "ok"

    def log(self, text: str) -> None:
        line = f"{time.strftime('%H:%M:%S')}  {text}"
        self.lines.append(line)
        del self.lines[:-LOG_LIMIT]
        self.logged.emit(line)

    # ---- thao tác -----------------------------------------------------------------------------------------------
    def connect_to(self, mode: str, target: str) -> bool:
        if self.disconnecting or self.connected or self.connector is not None or self._pending_connect:
            return False
        if mode not in dict(MODES):
            self.log("Chế độ kết nối không hợp lệ.")
            return False
        if mode == "pi" and not target.strip():
            self.log("Chưa nhập địa chỉ IP của Pi.")
            return False
        # Các phiên không có chủ + cách dừng xác định không được cưỡng bức đóng.
        reader = self.sensor_monitor_reader
        if self.sensor_monitor_active and reader is None:
            self.log("Trang Cảm biến đang giữ cổng nhưng chưa xác định được phiên đọc để nhả.")
            return False
        with self._tof_overlay_lock:
            unknown_overlay = self._tof_overlay_owner is not None and not callable(self._tof_overlay_stop)
        if unknown_overlay:
            self.log("Phiên ToF đang giữ cổng nhưng không có quyền yêu cầu đóng.")
            return False
        self.mode, self.target = mode, target
        self.requested = True
        self.failed_step, self.last_error, self.lost, self.pi_port = None, "", False, ""
        # Đặt cờ connecting TRƯỚC callback nhả cổng để các tab không giành lại cổng vừa trả.
        self._pending_connect = True
        self._pending_at = self.clock()
        self.log(f"Kết nối {dict(MODES)[mode]}{'' if mode == 'sim' else ' ' + target}")
        try:
            if reader is not None and reader.running:
                self.log("Đang chuyển phiên đọc ESP32 của trang Cảm biến sang kết nối chung.")
                reader.stop()
            if self.tof_overlay_active:
                self.log("Đang nhả phiên ToF để mở kết nối chung.")
                self.request_tof_overlay_stop()
        except (OSError, RuntimeError) as exc:
            self._pending_connect = False
            self.last_error = f"Không nhả được cổng: {exc}"
            self.log(self.last_error)
            return True
        self._advance_connect()
        return True

    def _advance_connect(self) -> None:
        # Chờ hết hoạt động thực của các phiên cũ, không chỉ chờ nút Dừng trên UI.
        if self._retiring_connector is not None and self._retiring_connector.done():
            self._retiring_connector = None
        if not self._pending_connect:
            return
        if self.clock() - self._pending_at >= HANDOFF_TIMEOUT_S:
            self._pending_connect = False
            self.failed_step = 0
            self.last_error = "Cổng ESP32 chưa được nhả; chưa mở kết nối mới. Bấm kết nối để thử lại."
            self.log(self.last_error)
            return
        if self._retiring_connector is not None or self.sensor_monitor_pending or self.tof_overlay_active:
            return
        reader = self.sensor_monitor_reader
        if reader is not None:
            if reader.running:
                return
            self.sensor_monitor_reader = None
            self.sensor_monitor_active = False
        if self.sensor_monitor_active:
            return
        # Chỉ một luồng mở cổng mới. Giữ trạng thái pending trong lúc tạo connector để
        # các nguồn khác luôn thấy cổng đã được giữ chỗ.
        try:
            self.connector = self.connector_factory(self.mode, self.target).start()
        except (OSError, ValueError, RuntimeError) as exc:
            self.failed_step = 0
            self.last_error = str(exc) or type(exc).__name__
            self.log(f"Không bắt đầu kết nối: {self.last_error}")
        finally:
            self._pending_connect = False

    def _finish_shared_monitor(self, reason: str) -> None:
        if self.shared_sensor_monitor is not None:
            self.shared_sensor_monitor.finish(reason)
            self.shared_sensor_monitor = None

    def _close_central_io(self, io: VehicleIO, *, force_stop: bool = False, strict_close: bool = False) -> None:
        # Không phát COMMAND/DISARM vì thao tác đóng một phiên chưa từng ARM. Đỗ xe đang giữ quyền lái thì luôn dừng xe.
        if self._autopark_owner is not None:
            self._autopark_owner = None
            self.log("Ngắt kết nối khi Đỗ xe đang giữ quyền lái: dừng xe (enable=0 + DISARM)")
            shutdown_io(io, strict_close=strict_close)
        elif force_stop or self.driving_allowed or self.board_state() in (State.ARMED, State.RUNNING):
            shutdown_io(io, strict_close=strict_close)
        else:
            try:
                io.close()
            except OSError:
                if strict_close:
                    raise

    def disconnect(self) -> None:
        """Đóng đồng bộ cho CLI/chủ vòng đời; UI dùng request_disconnect để không chờ I/O."""
        future = self._disconnect_future
        if future is not None:
            future.result()
        self._disconnect_sync()

    def request_disconnect(self, *, lost: bool = False) -> Future[None]:
        """Khóa phát lệnh ngay, giữ quyền cổng và giao chuỗi dừng/đóng cho worker riêng."""
        if self.disconnecting:
            return self._disconnect_future
        result: Future[None] = Future()
        # Việc nhả cổng đã bắt đầu không thể hủy qua Future rồi coi cổng như chưa có chủ.
        result.set_running_or_notify_cancel()
        if self._autopark_owner is not None:
            # Phiên tự đỗ còn poll/gửi trên luồng UI: giữ đóng đồng bộ để không tạo hai chủ I/O.
            # Chỉ đưa nhánh này ra nền khi bộ điều khiển có thủ tục bàn giao riêng.
            self.disconnect()
            result.set_result(None)
            return result
        force_stop = self.driving_allowed
        self._disconnect_future = result
        self.requested = self.driving_allowed = False
        self.last_command = (0.0, 0.0)

        def release() -> None:
            try:
                self._disconnect_sync(force_stop=force_stop, strict_close=True)
            except BaseException as exc:
                self.last_error = f"Chưa đóng được kết nối: {exc}"
                self.log(self.last_error)
                result.set_exception(exc)
            else:
                self.lost = lost
                result.set_result(None)

        threading.Thread(target=release, name="autopark-disconnect", daemon=False).start()
        return result

    def _disconnect_sync(self, *, force_stop: bool = False, strict_close: bool = False) -> None:
        """Chỉ một chủ thao tác với I/O trong lúc đóng; các tab đã bị chặn bởi trạng thái đóng."""
        self.requested = False
        if self._pending_connect:
            self._pending_connect = False
            self.log("Hủy chờ kết nối")
        if self.connector is not None:
            old = self.connector
            self.connector = None
            # Một lần kết nối bị hủy vẫn có thể còn luồng đang đóng SSH/serial.
            old.cancel()
            if not old.done():
                self._retiring_connector = old
            self.log("Hủy kết nối")
        if self.io is not None:
            self._finish_shared_monitor("Đã ngắt kết nối")
            self._close_central_io(self.io, force_stop=force_stop, strict_close=strict_close)
            self.io = None
            self.log("Đã ngắt kết nối chung và tắt lái")
        self.failed_step, self.last_error, self.lost = None, "", False
        self.driving_allowed = False
        self._armed_at = -math.inf
        self.last_command = (0.0, 0.0)

    def shutdown(self) -> None:
        self.timer.stop()
        self.disconnect()

    def stop(self) -> None:
        """DỪNG: lệnh dừng rồi DISARM. Không gửi lệnh chạy nữa tới khi `arm()`."""
        self.driving_allowed = False
        self.last_command = (0.0, 0.0)
        if self.disconnecting or self.io is None:
            return
        try:
            self.io.stop()
            self.io.disarm(timeout_s=0.5)
            self.log("DỪNG: tắt lái (DISARM). Bấm Bật lái để chạy tiếp.")
        except VehicleIOError as exc:
            self.log(f"DỪNG: {exc}")

    def arm(self) -> bool:
        if self.disconnecting or self.io is None or self.io.hello is None:
            return False
        if self._autopark_owner is not None:
            self.log("Đỗ xe đang giữ quyền lái: không Bật lái tay.")
            return False
        if self.io.hello.sensor_only:
            self.log("Firmware chỉ đo: không cho Bật lái (ARM).")
            return False
        try:
            latest = self.io.latest()
            if latest is not None and latest.state == State.FAULT:
                self.io.clear_fault()
            self.io.arm()
        except VehicleIOError as exc:
            self.log(f"Không bật lái được: {exc}")
            return False
        self.driving_allowed = True
        self._armed_at = self.io.now()
        self.armed.emit()
        self.log("Bật lái (ARM)")
        return True

    # ---- nhịp 50 Hz ---------------------------------------------------------------------------------------------
    def _connector_finished(self) -> None:
        connector, self.connector = self.connector, None
        io, error = connector.result
        if io is None:
            self.failed_step = connector.step
            self.last_error = error or "lỗi không rõ"
            self.log(f"Không kết nối được ({STEPS[self.mode][min(connector.step, 3)]}): {self.last_error}")
            return
        self.io = io
        self.pi_port = connector.pi_port
        self.driving_allowed = False
        self._armed_at = -math.inf
        from autopark.application.sensor_monitor import SharedSensorMonitor
        self.shared_sensor_monitor = SharedSensorMonitor(io, self.target, self.mode)
        initial = io.take_new()
        if not initial and io.latest() is not None:
            initial = [io.latest()]
        self.shared_sensor_monitor.ingest(initial)
        info = io.hello
        self.log(f"Đã kết nối · firmware {info.firmware_version} · tốc độ tối đa {info.limits.max_speed_mps:.2f} m/s"
                 f" · lái tối đa {math.degrees(self.steer_limit()):.0f}° · chưa bật lái")

    def _lost_io(self, io: VehicleIO) -> None:
        self.log("Mất kết nối với bo. Bấm Kết nối để nối lại.")
        self._finish_shared_monitor("Mất liên lạc với ESP32")
        self.request_disconnect(lost=True)

    def tick(self) -> None:
        if self.disconnecting:
            return
        now = self.clock()
        dt = min(max(now - self._last_tick, 0.0), 0.1)
        self._last_tick = now
        self._advance_connect()
        if self.connector is not None and self.connector.done():
            self._connector_finished()
            self._last_tick = self.clock()
            return
        io = self.io
        if io is None:
            return
        if self._autopark_owner is not None:
            return                            # phiên Đỗ xe tự poll/gửi trên io này; không chen lệnh hay đọc mất khung
        try:
            if isinstance(io, SimVehicleIO):
                frames = io.advance(dt)
            else:
                frames = io.poll(block=False)
            if self.shared_sensor_monitor is not None:
                self.shared_sensor_monitor.ingest(frames)
            for event in io.events():
                self.log(f"{event.code}: {event.message}")
            if not io.connected:
                self._lost_io(io)
                return
            self._send(io)
        except VehicleIOError as exc:
            self.log(str(exc))
            if not io.connected:
                self._lost_io(io)

    def send_now(self) -> None:
        """Gửi lệnh của command_source ngay, không chờ nhịp 20 ms kế tiếp (tab lái gọi khi bấm/nhả phím ga)."""
        io = self.io
        if (self.disconnecting or io is None or not io.connected or isinstance(io, SimVehicleIO)   # mô phỏng: thời gian chỉ chạy theo nhịp
                or self._autopark_owner is not None):
            return
        try:
            self._send(io)
        except VehicleIOError as exc:
            self.log(str(exc))

    def _send(self, io: VehicleIO) -> None:
        if self.command_source is not None and self.can_drive():
            v, steer = self.command_source()
            if not math.isfinite(v) or not math.isfinite(steer):
                self.log("Lệnh lái không hữu hạn: dừng xe và khóa lái.")
                self.stop()
                return
            vmax, smax = self.max_speed(), self.steer_limit()
            v, steer = min(vmax, max(-vmax, v)), min(smax, max(-smax, steer))
            io.send(v, steer, validity_s=min(VALIDITY_S[self.mode], io.hello.limits.max_validity_s))
            self.last_command = (v, steer)
        else:
            self.last_command = (0.0, 0.0)
            if io.now() - io.last_tx_time >= PING_IDLE_S:
                io.ping()


_shared: CarConnection | None = None


def shared_connection() -> CarConnection:
    """Cầu tương thích: mượn đúng kết nối do bootstrap sở hữu, không dựng reader thứ hai.

    Mã mới nhận kết nối từ AppServices. _shared chỉ giữ tên cũ cho mã ngoài gói còn đọc nó.
    """
    from autopark.bootstrap.desktop import default_services

    global _shared
    _shared = default_services().connection
    return _shared


# ------------------------------------------------------------------------------------------------ giao diện chung
def page_style(root: str) -> str:
    """Bảng kiểu chung của tab Kết nối xe và Lái tay; `root` là objectName của trang."""
    r = f"QWidget#{root}"
    return theme.TOOL_STYLE + f"""
{r} {{ background: {theme.BG}; }}
{r} QLabel {{ color: {theme.TEXT}; background: transparent; }}
{r} QLabel#pageTitle {{ font-size: 28px; font-weight: 600; }}
{r} QLabel#pageHint, {r} QLabel#pageNote {{ color: {theme.TEXT_DIM}; font-size: 12px; }}
{r} QLabel#section {{ color: {theme.TEXT_FAINT}; font-size: 10px; font-weight: 600; letter-spacing: 1.5px; }}
{r} QLabel#status {{ font-size: 13px; font-weight: 600; padding: 7px 14px; border-radius: 14px;
    background: #1b2a36; color: {theme.TEXT_DIM}; }}
{r} QLabel#status[tone="ok"] {{ background: #1f3a35; color: {theme.OK}; }}
{r} QLabel#status[tone="warn"] {{ background: #3b3122; color: {theme.WARN}; }}
{r} QLabel#status[tone="bad"] {{ background: #462d34; color: {theme.DANGER}; }}
{r} QLabel#teleKey {{ color: {theme.TEXT_FAINT}; font-size: 12px; }}
{r} QLabel#teleValue {{ font-family: {theme.MONO}; font-size: 13px; }}
{r} QLabel#stepIcon {{ font-family: {theme.MONO}; font-size: 14px; color: {theme.TEXT_FAINT}; }}
{r} QLabel#stepIcon[tone="ok"] {{ color: {theme.OK}; }}
{r} QLabel#stepIcon[tone="warn"] {{ color: {theme.WARN}; }}
{r} QLabel#stepIcon[tone="bad"] {{ color: {theme.DANGER}; }}
{r} QLabel#stepText {{ font-size: 13px; color: {theme.TEXT_DIM}; }}
{r} QFrame#panel {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER_SOFT}; border-radius: 18px; }}
{r} QFrame#banner {{ background: #1b2a36; border: 1px solid {theme.BORDER}; border-radius: 12px; }}
{r} QPushButton {{ color: {theme.TEXT}; background: {theme.SURFACE_2}; border: 1px solid {theme.BORDER};
    border-radius: 10px; padding: 10px 16px; }}
{r} QPushButton:hover {{ background: #243847; }}
{r} QPushButton:checked {{ background: {theme.SELECT}; color: {theme.ACCENT}; border-color: {theme.ACCENT}; }}
{r} QPushButton:focus {{ border-color: {theme.ACCENT}; }}
{r} QPushButton:disabled {{ color: #4d6373; border-color: #233441; }}
{r} QPushButton#primary {{ background: {theme.ACCENT}; color: #102344; border-color: {theme.ACCENT};
    font-size: 14px; font-weight: 600; padding: 12px 24px; }}
{r} QPushButton#primary:hover {{ background: #ABC7FF; }}
{r} QPushButton#primary:disabled {{ background: {theme.SURFACE_2}; color: {theme.TEXT_FAINT}; border-color: {theme.BORDER_SOFT}; }}
{r} QPushButton#stop {{ background: #462d34; border-color: #8e5159; color: #ffd4d1; font-size: 15px;
    font-weight: 600; padding: 14px 20px; border-radius: 12px; }}
{r} QPushButton#stop:hover {{ background: #62333c; }}
{r} QPushButton#stop:disabled {{ background: #281F2A; color: #9A8490; border-color: #44323D; }}
{r} QPushButton#arm {{ background: #1f3a35; border-color: #3d7a6a; color: {theme.ACCENT}; font-weight: 600; }}
{r} QPushButton#arm:disabled {{ background: {theme.SURFACE_2}; color: {theme.TEXT_FAINT}; border-color: {theme.BORDER_SOFT}; }}
{r} QLineEdit, {r} QComboBox {{ background: {theme.INPUT_BG}; color: {theme.TEXT}; border: 1px solid {theme.BORDER};
    border-radius: 9px; padding: 10px 12px; font-size: 14px; }}
{r} QPlainTextEdit {{ background: #101b24; color: {theme.TEXT_DIM}; border: 1px solid {theme.BORDER_SOFT};
    border-radius: 10px; font-family: {theme.MONO}; font-size: 11px; }}
"""


def panel(title: str | None = None) -> QFrame:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(18, 14, 18, 16)
    layout.setSpacing(10)
    if title:
        layout.addWidget(section(title))
    return frame


def section(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("section")
    return label


def set_tone(label: QLabel, text: str, tone: str) -> None:
    if label.text() != text:
        label.setText(text)
    if label.property("tone") != tone:
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)


def value_grid(rows: tuple[tuple[str, str], ...]) -> tuple[QGridLayout, dict[str, QLabel]]:
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(5)
    values: dict[str, QLabel] = {}
    for row, (key, label) in enumerate(rows):
        k = QLabel(label)
        k.setObjectName("teleKey")
        v = QLabel("—")
        v.setObjectName("teleValue")
        v.setWordWrap(True)
        v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(k, row, 0)
        grid.addWidget(v, row, 1)
        values[key] = v
    grid.setColumnStretch(1, 1)
    return grid, values


# ------------------------------------------------------------------------------------------------ tab Kết nối xe
class CarConnectionPage(QWidget):
    """Tab Kết nối xe: chọn xe thật/mô phỏng, nhập IP Pi, kết nối/ngắt, xem từng bước và thông tin bo."""

    def __init__(self, connection: CarConnection, host: str = "", *, settings: QSettings | None = None):
        super().__init__()
        self.connection = connection
        self.settings = settings
        self.setObjectName("carConnection")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_style("carConnection"))

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(24)
        head = QHBoxLayout()
        title = QLabel("Kết nối xe")
        title.setObjectName("pageTitle")
        self.status = QLabel("")
        self.status.setObjectName("status")
        head.addWidget(title)
        head.addSpacing(14)
        head.addWidget(self.status)
        head.addStretch(1)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(14)

        form = panel("KẾT NỐI VỚI XE")
        fl = form.layout()
        fl.setContentsMargins(24, 24, 24, 24)
        form_title = QLabel("Bắt đầu tại đây")
        form_title.setObjectName("pageTitle")
        fl.addWidget(form_title)
        fl.addSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.mode_box = QComboBox()
        for key, label in MODES:
            self.mode_box.addItem(label, key)
        self.mode_box.currentIndexChanged.connect(self._mode_changed)
        self.host = QLineEdit(host or self._setting("host", ""))
        self.host.setPlaceholderText("Địa chỉ IP của Raspberry Pi")
        self.host.setMinimumWidth(180)
        self.host.setAccessibleName("Địa chỉ IP Raspberry Pi")
        self.host.returnPressed.connect(self.toggle)
        self.connect_button = QPushButton("Kết nối")
        self.connect_button.setObjectName("primary")
        self.connect_button.clicked.connect(self.toggle)
        self.cancel_request_button = QPushButton("Ngắt Pi")
        self.cancel_request_button.setToolTip("Dừng cả luồng quan sát dùng chung khi ESP32 không kết nối được")
        self.cancel_request_button.clicked.connect(self._disconnect_request)
        row.addWidget(self.mode_box)
        row.addWidget(self.host, 1)
        row.addWidget(self.connect_button)
        row.addWidget(self.cancel_request_button)
        fl.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("pageNote")
        self.note.setWordWrap(True)
        fl.addWidget(self.note)
        left.addWidget(form)

        steps = panel("TRẠNG THÁI KẾT NỐI")
        step_strip = QHBoxLayout()
        step_strip.setSpacing(16)
        self.step_rows: list[tuple[QLabel, QLabel]] = []
        for _ in range(4):
            line = QHBoxLayout()
            icon = QLabel("○")
            icon.setObjectName("stepIcon")
            icon.setFixedWidth(22)
            text = QLabel("")
            text.setObjectName("stepText")
            line.addWidget(icon)
            line.addWidget(text, 1)
            step_strip.addLayout(line, 1)
            self.step_rows.append((icon, text))
        steps.layout().addLayout(step_strip)
        self.error = QLabel("")
        self.error.setObjectName("pageNote")
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.DANGER};")
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        steps.layout().addWidget(self.error)
        left.addWidget(steps)
        quick_links = QHBoxLayout()
        quick_links.setSpacing(12)
        for text, key, glyph in (("Quan sát xe", "quan_sat_pi", "eye"),
                                 ("Cảm biến", "cam_bien_esp32", "sensor"),
                                 ("Lái tay", "lai_tay", "wheel")):
            button = QPushButton(text)
            button.setIcon(theme.icon(glyph))
            button.setMinimumHeight(52)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, k=key: self._go(k))
            quick_links.addWidget(button, 1)
        left.addLayout(quick_links)

        actions = panel("LÁI")
        al = actions.layout()
        buttons = QHBoxLayout()
        self.arm_button = QPushButton("Bật lái (ARM)")
        self.arm_button.setObjectName("arm")
        self.arm_button.setToolTip("Kết nối chỉ đọc telemetry; Bật lái mới cấp quyền gửi lệnh điều khiển")
        self.arm_button.clicked.connect(self.connection.arm)
        self.stop_button = QPushButton("DỪNG · tắt lái")
        self.stop_button.setObjectName("stop")
        self.stop_button.clicked.connect(self.connection.stop)
        self.drive_button = QPushButton("Mở tab Lái tay")
        self.drive_button.clicked.connect(lambda: self._go("lai_tay"))
        buttons.addWidget(self.arm_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        buttons.addWidget(self.drive_button)
        al.addLayout(buttons)
        left.addWidget(actions)
        self.actions_panel = actions
        left.addStretch(1)
        body.addLayout(left, 5)

        right = QVBoxLayout()
        right.setSpacing(14)
        board = panel("BO ESP32")
        grid, self.board = value_grid((("where", "Đường đi"), ("firmware", "Firmware"), ("boot", "Lần khởi động"),
                                       ("state", "Trạng thái"), ("fault", "Lỗi"), ("stop", "Lý do dừng gần nhất"),
                                       ("supply", "Điện áp")))
        board.layout().addLayout(grid)
        right.addWidget(board)
        self.board_panel = board
        limits = panel("GIỚI HẠN BO BÁO")
        grid, self.limit_values = value_grid((("speed", "Tốc độ tối đa"), ("steer", "Góc lái tối đa"),
                                              ("validity", "Hạn một lệnh"), ("link", "Mất liên lạc sau")))
        limits.layout().addLayout(grid)
        right.addWidget(limits)
        self.limits_panel = limits
        link = panel("LIÊN LẠC")
        grid, self.link_values = value_grid((("telemetry", "Telemetry"), ("rtt", "Trễ ACK"),
                                             ("frames", "Khung gửi / nhận"), ("errors", "Mất / lỗi")))
        link.layout().addLayout(grid)
        right.addWidget(link)
        self.link_panel = link
        right.addStretch(1)
        body.addLayout(right, 0)          # cột phải chỉ còn khung ẩn (07/12/2026)
        body_widget = QWidget()
        body_widget.setLayout(body)
        body_widget.setMaximumWidth(1000)
        centered = QHBoxLayout()
        centered.setContentsMargins(0, 20, 0, 0)
        centered.addStretch(1)
        centered.addWidget(body_widget, 10)
        centered.addStretch(1)
        root.addLayout(centered, 1)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(LOG_LIMIT)
        self.log.setFixedHeight(130)
        for line in connection.lines:
            self.log.appendPlainText(line)
        connection.logged.connect(self.log.appendPlainText)
        root.addWidget(self.log)
        # 07/12/2026: theo yêu cầu người dùng, tab chỉ hiện khung KẾT NỐI và CÁC BƯỚC. Bật lái/DỪNG ở tab Lái tay; các
        # khung bo, giới hạn, liên lạc và nhật ký vẫn được cập nhật nhưng ẩn.
        for hidden in (self.actions_panel, self.board_panel, self.limits_panel, self.link_panel, self.log):
            hidden.setVisible(False)

        index = max(0, self.mode_box.findData(connection.mode if connection.connected else self._setting("mode", "pi")))
        self.mode_box.setCurrentIndex(index)
        self._mode_changed(index)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self.refresh()

    def _tick(self) -> None:
        # CarConnection owns its independent 20 ms reader/STOP path. Only skip painting here.
        if self.isVisible():
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    # ---- cài đặt -----------------------------------------------------------------------------------------------
    def _setting(self, key: str, default: str) -> str:
        if self.settings is None:
            return default
        try:
            value = self.settings.value(f"ket_noi_xe/{key}", default)
            return value if isinstance(value, str) else default
        except Exception:
            return default

    def _save_setting(self, key: str, value: str) -> None:
        if self.settings is not None:
            try:
                self.settings.setValue(f"ket_noi_xe/{key}", value)
            except Exception:
                pass

    def _go(self, key: str) -> None:
        window = self.window()
        if hasattr(window, "show_page"):
            window.show_page(key)

    # ---- thao tác -----------------------------------------------------------------------------------------------
    def _mode(self) -> str:
        return self.mode_box.currentData() or "pi"

    def _mode_changed(self, _index: int) -> None:
        mode = self._mode()
        self.host.setVisible(mode == "pi")
        self.note.setText(
            "Dữ liệu tự đồng bộ mọi tab. Kết nối chưa bật lái."
            if mode == "pi" else "Thử trên laptop, không điều khiển xe thật.")
        self.note.setToolTip("Nếu SSH yêu cầu mật khẩu Pi, nhập trong cửa sổ dòng lệnh đã mở ứng dụng.")
        if not self.connection.connected and not self.connection.connecting:
            self._show_steps(mode, 0, None)

    def toggle(self) -> None:
        if self.connection.connected or self.connection.connecting:
            self.connection.request_disconnect()
        else:
            mode, target = self._mode(), self.host.text().strip()
            if self.connection.connect_to(mode, target if mode == "pi" else "sim"):
                self._save_setting("mode", mode)
                if mode == "pi":
                    self._save_setting("host", target)
        self.refresh()

    def _disconnect_request(self) -> None:
        self.connection.request_disconnect()
        self.refresh()

    # ---- hiển thị -----------------------------------------------------------------------------------------------
    def _show_steps(self, mode: str, done: int, failed: int | None) -> None:
        for k, (icon, text) in enumerate(self.step_rows):
            text.setText(STEPS[mode][k])
            if failed is not None and k == failed:
                set_tone(icon, "✗", "bad")
            elif k < done:
                set_tone(icon, "✓", "ok")
            elif k == done and self.connection.connecting:
                set_tone(icon, "…", "warn")
            else:
                set_tone(icon, "○", "")

    def refresh(self) -> None:
        c = self.connection
        set_tone(self.status, *c.status())
        busy = c.connecting or c.connected
        self.connect_button.setText("Hủy" if c.connecting else ("Ngắt kết nối" if c.connected else "Kết nối"))
        # Nếu ESP32 lỗi nhưng Pi/camera vẫn có thể hoạt động, giữ nút ngắt riêng cho ý định kết nối chung.
        self.cancel_request_button.setVisible(c.requested and not busy)
        self.mode_box.setEnabled(not busy)
        self.host.setEnabled(not busy)
        mode = c.mode if busy or c.failed_step is not None else self._mode()
        failed = c.failed_step if not busy else None
        self._show_steps(mode, c.step() if failed is None else failed, failed)
        self.error.setText(c.last_error if not busy and c.last_error else "")
        self.error.setVisible(bool(self.error.text()))
        self.arm_button.setEnabled(c.can_arm())
        self.stop_button.setEnabled(c.connected)

        io = c.io
        if io is None:
            for values in (self.board, self.limit_values, self.link_values):
                for label in values.values():
                    label.setText("—")
            return
        if c.is_sim:
            self.board["where"].setText("mô phỏng trên laptop")
        else:
            self.board["where"].setText(f"laptop → SSH xe@{c.target} → Pi {c.pi_port or '?'} → ESP32")
        info = io.hello
        self.board["firmware"].setText(info.firmware_version)
        reset = ResetReason(info.reset_reason).name if info.reset_reason in ResetReason._value2member_map_ else "?"
        self.board["boot"].setText(f"boot_id {info.boot_id:08x} · reset {reset}")
        latest = io.latest()
        state = c.board_state()
        self.board["state"].setText(STATE_TEXT.get(state, "chưa có telemetry"))
        if latest is not None:
            self.board["fault"].setText(latest.fault.name if latest.fault else "không")
            stopped = latest.state != State.RUNNING
            self.board["stop"].setText(latest.stop_reason.name if latest.stop_reason and stopped else "—")
            self.board["supply"].setText("chưa đo" if latest.supply_v is None else f"{latest.supply_v:.2f} V")
        lim = info.limits
        self.limit_values["speed"].setText(f"{lim.max_speed_mps:.2f} m/s")
        servo = "" if c.is_sim else f" (servo {c.servo_us(-lim.max_steer_rad)}–{c.servo_us(lim.max_steer_rad)} µs)"
        self.limit_values["steer"].setText(f"{math.degrees(lim.max_steer_rad):.0f}°{servo}")
        self.limit_values["validity"].setText(f"{lim.max_validity_s * 1000:.0f} ms (app dùng "
                                              f"{min(VALIDITY_S[c.mode], lim.max_validity_s) * 1000:.0f} ms)")
        self.limit_values["link"].setText(f"{lim.link_timeout_s * 1000:.0f} ms")
        s = io.stats
        age = "—" if latest is None else f"{max(0.0, io.now() - latest.stamp.t) * 1000:.0f} ms trước"
        self.link_values["telemetry"].setText(f"{age} · chu kỳ {info.telemetry_period_s * 1000:.0f} ms")
        self.link_values["rtt"].setText("—" if s.ack_rtt_s is None else
                                        f"{s.ack_rtt_s * 1000:.0f} ms (lớn nhất {s.ack_rtt_max_s * 1000:.0f} ms)")
        self.link_values["frames"].setText(f"{s.frames_sent} / {s.messages_received}")
        self.link_values["errors"].setText(f"mất {s.device_messages_missed} · lỗi cổng {s.link_errors}")

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.connection.shutdown()              # thoát app: xe về trung tính, DISARM, đóng SSH
        event.accept()
