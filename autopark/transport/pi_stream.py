"""Luồng SSH của laptop. Không gọi Qt và không sở hữu cổng xe."""
import json
import subprocess
from collections import deque
from subprocess import PIPE, Popen, TimeoutExpired
from threading import Event, Lock, Thread
from time import monotonic

from autopark.transport.pi_console import encode


class PiStream:
    """Một phiên duy nhất. Không chuyển hàng đợi lệnh sang lần kết nối sau."""

    def __init__(self, command):
        self._lock = Lock()
        self._pending = self._packet = self._scan = self._review = None
        self._ui = self._scan_at = -float("inf")
        self._closed = Event()
        self._process = None
        self._errors = deque(maxlen=2)
        self._thread = Thread(target=self._run, args=(tuple(command),), name="pi-ssh", daemon=True)
        self._thread.start()

    @property
    def closed(self):
        return self._closed.is_set()

    @property
    def error(self):
        return self._errors[-1] if self._errors else "Mất kết nối Pi"

    def take(self, visible):
        with self._lock:
            self._ui = monotonic() if visible else -float("inf")
            packet, scan = self._packet, self._scan
            self._packet = self._scan = None
            return packet, scan

    def review(self, route):
        with self._lock:
            self._review = route

    def submit(self, msg):
        with self._lock:
            if self.closed:
                return False
            if self._pending and self._pending[1]["op"] == "stop" and msg["op"] != "stop":
                return False
            if msg["op"] != "start":
                self._review = None
            self._pending = monotonic(), dict(msg)
            return True

    def _reply(self, packet):
        # Chỉ gửi START một lần với bằng chứng mới và đường Qt đã hiển thị.
        now = monotonic()
        with self._lock:
            if self.closed:
                return None
            if packet.get("scan"):
                self._scan = (now, packet["scan"])
                self._scan_at = now
            self._packet = (now, packet)
            queued, self._pending = self._pending, None
            alive = now-self._ui < .15
            if queued:
                when, msg = queued
                if msg["op"] == "stop":
                    return msg
                if not alive or now-when >= .15:
                    return {"op":"stop"}
                if msg["op"] == "start" and (
                    not packet["ready"] or packet["running"] or packet["planning"]
                    or now-self._scan_at >= .25 or not self._review
                    or msg["review"] != self._review or self._review != packet["route"]
                    or packet["ticket"] != msg["ticket"] or packet["request_id"] != msg["request_id"]
                ):
                    return {"op":"stop"}
                return dict(msg, proof=packet["proof"])
            if not alive:
                self._review = None
                return {"op":"stop"} if packet["running"] else None
            pulse = dict(op="pulse", proof=packet["proof"])
            if self._review and self._review == packet["route"] and now-self._scan_at < .25:
                pulse["review"] = self._review
            return pulse

    def _stderr(self, pipe):
        for line in pipe:
            self._errors.append(line.decode("utf8", "replace").strip()[:150])

    def _run(self, command):
        try:
            with Popen(command, stdin=PIPE, stdout=PIPE, stderr=PIPE,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
                self._process = proc
                if self.closed:
                    proc.terminate()
                    return
                log = Thread(target=self._stderr, args=(proc.stderr,), daemon=True)
                log.start()
                try:
                    for line in proc.stdout:
                        if self.closed:
                            break
                        packet = json.loads(line)
                        if not isinstance(packet, dict) or not packet.get("proof"):
                            raise ValueError("Khung Pi không hợp lệ")
                        reply = self._reply(packet)
                        if reply is not None and not self.closed:
                            proc.stdin.write(encode(reply))
                            proc.stdin.flush()
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                    try:
                        proc.wait(.5)
                    except TimeoutExpired:
                        proc.kill()
                    log.join(.3)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._errors.append(str(exc))
        finally:
            self._closed.set()

    def close(self):
        self._closed.set()
        proc = self._process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
