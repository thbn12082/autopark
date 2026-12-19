"""Kênh JSON theo dòng trên SSH. Không có thông điệp ga, servo hay mở cổng."""
from collections import deque
from hashlib import sha256
import json
import math
from queue import Queue, Full, Empty
from secrets import token_hex
from threading import Event, Lock, Thread
from time import perf_counter

from autopark.domain.sensors import SourceStamp, LidarScan


def encode(msg):
    return (json.dumps(msg, ensure_ascii=False, allow_nan=False, separators=(",", ":"))+"\n").encode()


def plan_digest(request_id, ticket, plan):
    """Dấu vân tay của đích và các chặng theo đúng thứ tự vẽ, gắn với một lần duyệt."""
    body = json.dumps([request_id, ticket, plan], sort_keys=True, allow_nan=False,
                      separators=(",", ":"), ensure_ascii=False)
    return sha256(body.encode("utf8")).hexdigest()


def scan_payload(scan):
    return [[round(float(a), 6), round(float(r), 4) if math.isfinite(r) else None]
            for a, r in zip(scan.angles_rad, scan.ranges_m) if math.isfinite(a)]


def display_scan(points, at):
    return LidarScan(SourceStamp("pi_lidar", at, True, "lidar"),
                     tuple(a for a, _ in points),
                     tuple(float("nan") if r is None else r for _, r in points))


class PiConsole:
    """Một xác nhận gắn với một khung mới trên Pi. Không so hai đồng hồ Wi-Fi."""

    def __init__(self, clock=perf_counter, *, shutdown=None):
        self.shutdown = shutdown
        self.clock = clock
        self.pending = deque(maxlen=12)
        self.lock = Lock()
        self.actions = Queue(maxsize=4)
        self.closed = Event()
        self.cancelled = Event()
        self.deadline = -math.inf
        self.cutoff = -math.inf
        self.generation = 0
        self._review = None
        self._requests = {}
        self._stop_id = None
        self._last_reply = None
        self._max_roundtrip = self._max_silence = 0.
        self._late = self._replies = 0

    def begin_run(self):
        """Tách số đo của lượt mới. Không đổi quyền chạy hoặc hạn liên lạc."""
        with self.lock:
            self._max_roundtrip = self._max_silence = 0.
            self._late = self._replies = 0

    def health(self):
        with self.lock:
            age = self.clock()-self._last_reply if self._last_reply is not None else None
            return dict(replies=self._replies, rejected_proofs=self._late,
                        max_roundtrip_ms=round(self._max_roundtrip*1000, 2),
                        max_silence_ms=round(max(self._max_silence, age or 0.)*1000, 2),
                        last_reply_age_ms=round(age*1000, 2) if age is not None else None,
                        closed=self.closed.is_set(), cancelled=self.cancelled.is_set())

    def challenge(self, route=None):
        proof = token_hex(12)
        with self.lock:
            self.pending.append((proof, self.clock(), route))
        return proof

    def reviewed(self, route):
        with self.lock:
            return bool(route and route == self._review and self.allowed())

    def connected(self):
        # Sau DỪNG vẫn nhận phản hồi màn hình để giữ kết nối.
        return (not self.closed.is_set() and not (self.shutdown and self.shutdown.is_set())
                and self.clock() < self.deadline)

    def allowed(self):
        return not self.cancelled.is_set() and self.connected()

    def lease(self):
        """Chốt quyền của một lượt. Phản hồi sau khi mất sóng không phục hồi lượt cũ."""
        with self.lock:
            generation = self.generation
            valid = self.allowed()

        def permitted():
            with self.lock:
                return valid and self.generation == generation and self.allowed()
        return permitted

    def stopped_id(self):
        """Mã lần thu hồi gần nhất, chỉ còn hiệu lực trong trạng thái hủy."""
        with self.lock:
            return self._stop_id if self.cancelled.is_set() else None

    def stop(self, stop_id=None):
        with self.lock:
            # Luôn cắt quyền, kể cả khi gói DỪNG thiếu mã hoặc sai kiểu.
            self._stop_id = stop_id if isinstance(stop_id, str) and 1 <= len(stop_id) <= 48 else None
            self.cancelled.set()
            self.generation += 1
            self.cutoff = self.clock()
            self.pending.clear()
            self._review = None
            self.deadline = -math.inf

    def accept(self, packet):
        op = packet.get("op")
        if op == "stop":
            self.stop(packet.get("stop_id"))
            return
        if op not in ("pulse", "plan", "start"):
            raise ValueError("Lệnh FSD không hợp lệ")
        with self.lock:
            proof = packet.get("proof")
            sent, shown = next(((t, r) for p, t, r in self.pending if p == proof), (None, None))
            now = self.clock()
            if sent is None or not 0 <= now-sent < .20:
                self._late += 1
                return
            self._replies += 1
            self._max_roundtrip = max(self._max_roundtrip, now-sent)
            if self._last_reply is not None:
                self._max_silence = max(self._max_silence, now-self._last_reply)
            self._last_reply = now
            while self.pending:
                if self.pending.popleft()[0] == proof:
                    break
            if self.clock() >= self.deadline:
                self.generation += 1
                self._review = None
            if op == "start" and not self.allowed():
                return
            self.deadline = sent + .25
            if op == "pulse":
                if shown is not None and packet.get("review") == shown:
                    self._review = shown
                return
            if op == "plan":
                key = packet.get("request_id")
                if isinstance(key, str) and 1 <= len(key) <= 48:
                    if key in self._requests:
                        if self._requests[key] != packet.get("goal"):
                            self.cancelled.set()
                            self.generation += 1
                            self._review = None
                            raise ValueError("Mã yêu cầu bị dùng cho đích khác")
                        return
                    self._requests[key] = packet.get("goal")
                self._stop_id = None
                # Vô hiệu hóa ngay cả khi worker cũ chưa trả về. Xóa
                # lệnh cũ trước khi xếp yêu cầu mới nhất vào hàng đợi.
                self.generation += 1
                self._review = None
                self.cancelled.set()
                while True:
                    try:
                        self.actions.get_nowait()
                    except Empty:
                        break
            self.actions.put_nowait((sent, self.generation, packet))

    def action(self):
        try:
            sent, generation, packet = self.actions.get_nowait()
        except Empty:
            return None
        with self.lock:
            if (generation != self.generation or sent <= self.cutoff
                    or self.clock()-sent >= .20 or self.closed.is_set()):
                return None
            if packet["op"] == "plan":
                self.cancelled.clear()
            return packet

    def listen(self, stream):
        def read():
            try:
                while True:
                    line = stream.readline(2049)
                    if not line or len(line) > 2048:
                        break
                    self.accept(json.loads(line))
            except (OSError, ValueError, AttributeError, Full):
                pass
            finally:
                self.closed.set()
                self.stop()
        thread = Thread(target=read, name="fsd-ssh-input", daemon=True)
        thread.start()
        return thread


def remote_command(host, *, start_once=False):
    """Chỉ cho phép IP, tên người dùng và thư mục cài cố định."""
    from ipaddress import IPv4Address
    ip = str(IPv4Address(host))
    return ["ssh", "-T", "-o", "HostKeyAlias=10.12.194.1", "-o", "StrictHostKeyChecking=yes",
            "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=2",
            "-o", "ServerAliveCountMax=3", "xe@"+ip,
            "cd -P ~/autopark-pi/current && OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "
            "../venv/bin/python -B -u -m autopark.transport.pi_channel"
            + (" --start-once "+ip if start_once else "")]
