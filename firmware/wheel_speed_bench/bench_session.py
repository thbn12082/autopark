"""One-shot MT6701 bench control, requiring explicit operator GO.

Use only with an already-qualified bench firmware, a secured wheel-lift fixture,
and the operator beside the physical ESC cutoff. The ESC must be OFF through
the DRY test and PREP. This client never flashes or automatically sends SHOT.
"""

import datetime as dt
import json
import os
import queue
import re
import sys
import threading
import time
from dataclasses import dataclass


class SessionError(RuntimeError):
    pass


HEX8 = re.compile(r"[0-9a-fA-F]{8}\Z")
PHASES = {"IDLE", "DRY", "DRY_OK", "ARMING", "READY", "SHOT", "DONE", "FAULT"}


def fields(line):
    result = {}
    for part in line.split()[1:]:
        key, sep, value = part.partition("=")
        if not sep or not key or not value or key in result:
            raise SessionError(f"Malformed protocol line: {line!r}")
        result[key] = value
    return result


def require(mapping, key, allowed):
    value = mapping.get(key)
    if value not in allowed:
        raise SessionError(f"Invalid {key}: {value!r}")
    return value


def number(mapping, key):
    value = mapping.get(key, "")
    if not value.isdecimal():
        raise SessionError(f"Invalid integer {key}: {value!r}")
    return int(value)


@dataclass(frozen=True)
class Status:
    nonce: str
    phase: str
    dry: bool
    used: bool
    token: str

    @classmethod
    def parse(cls, line):
        data = fields(line)
        phase = require(data, "phase", PHASES)
        require(data, "configured", {"1"})
        require(data, "fault", {"0"})
        if phase == "FAULT":
            raise SessionError("Firmware reported FAULT")
        nonce, token = data.get("nonce", ""), data.get("token", "")
        if not HEX8.fullmatch(nonce) or int(nonce, 16) == 0 or not HEX8.fullmatch(token):
            raise SessionError("Invalid boot nonce or shot token")
        dry = require(data, "dry", {"0", "1"}) == "1"
        used = require(data, "used", {"0", "1"}) == "1"
        if dry != (phase not in {"IDLE", "DRY"}):
            raise SessionError(f"Inconsistent dry flag in {phase}")
        if used and phase not in {"READY", "SHOT", "DONE"}:
            raise SessionError(f"Unexpected used=1 in {phase}")
        if phase in {"SHOT", "DONE"} and not used:
            raise SessionError(f"Missing used=1 in {phase}")
        if phase == "READY" and not used and int(token, 16) == 0:
            raise SessionError("READY without a valid shot token")
        return cls(nonce.lower(), phase, dry, used, token.lower())


class JsonLog:
    def __init__(self, stream):
        self.stream = stream

    def write(self, direction, line, **extra):
        record = {
            "utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "monotonic_s": time.monotonic(),
            "direction": direction,
            "line": line,
            **extra,
        }
        self.stream.write(json.dumps(record, ensure_ascii=True) + "\n")
        self.stream.flush()


class Session:
    """Pure state machine plus an injected serial writer. No timer sends SHOT."""

    def __init__(self, port, log, clock=time.monotonic, announce=print):
        self.port = port
        self.log = log
        self.clock = clock
        self.announce = announce
        self.stage = "WAIT_IDLE"
        self.deadline = clock() + 10.0
        self.last_status_at = None
        self.status_count = 0
        self.go_after_status = None
        self.status = None
        self.nonce = None
        self.token = None
        self.dry_result = False
        self.dry_blocks = []
        self.go_deadline = None
        self.shot_sent = False
        self.shot_result = None
        self.capture_end = None
        self.done_status = False
        self.stop_sent = False

    def send(self, line):
        self.log.write("tx", line)
        data = (line + "\n").encode("ascii")
        if self.port.write(data) != len(data):
            raise SessionError("Incomplete serial write (never retransmitting SHOT)")

    def stop(self, reason):
        if self.stop_sent:
            return
        self.stop_sent = True
        # STOP must still be attempted if the log is unavailable.
        try:
            self.log.write("event", "ABORT", reason=str(reason), stage=self.stage)
            self.log.write("tx", "STOP")
        except Exception:
            pass
        try:
            self.port.write(b"STOP\n")
        except Exception as exc:
            try:
                self.log.write("event", "STOP_WRITE_FAILED", reason=str(exc))
            except Exception:
                pass
        self.announce("ABORT: " + str(reason) + "; turn the ESC OFF immediately.")

    def check_deadline(self):
        now = self.clock()
        if now >= self.deadline:
            raise SessionError(f"Timeout in {self.stage}")
        if self.last_status_at is not None and now - self.last_status_at > 2.0:
            raise SessionError("BENCH_STATUS heartbeat lost")

    def handle_user(self, line):
        # This function only records GO; a NEW valid READY heartbeat sends SHOT.
        self.log.write("operator", "EOF" if line is None else line)
        if line is None:
            raise SessionError("Operator stdin closed")
        if line == "STOP":
            raise SessionError("Operator requested STOP")
        if line != "GO" or self.stage != "WAIT_GO" or self.go_after_status is not None:
            raise SessionError("Expected one explicit GO while READY")
        self.check_deadline()
        if self.status is None or self.status.phase != "READY" or self.status.used:
            raise SessionError("GO received without a current unused READY state")
        self.go_after_status = self.status_count
        self.log.write("event", "GO_ACCEPTED_WAITING_FRESH_READY")

    def _maybe_prepare(self):
        if self.stage == "WAIT_DRY" and self.dry_result and self.status.phase == "DRY_OK":
            if self.dry_blocks != ["NEUTRAL"] * 4:
                raise SessionError("Incomplete or unexpected dry block evidence")
            self.stage = "WAIT_READY"
            self.deadline = self.clock() + 10.0
            self.go_deadline = self.clock() + 170.0
            self.send(f"PREP {self.nonce}")
            self.announce("DRY_OK. PREP sent; ESC must still be OFF.")

    def _maybe_finish(self):
        raise NotImplementedError("Use MtSession to decode MT6701 samples")

    def _handle_status(self, status):
        self.check_deadline()
        old = self.status
        self.status = status
        self.last_status_at = self.clock()
        self.status_count += 1
        if self.nonce is not None and status.nonce != self.nonce:
            raise SessionError("Board reboot / boot nonce changed")
        if not self.shot_sent and status.used:
            raise SessionError("Shot already consumed before this session's GO")
        if self.stage == "WAIT_IDLE":
            if status.phase != "IDLE" or status.used or status.dry:
                raise SessionError("Expected a fresh IDLE boot")
            self.nonce = status.nonce
            self.stage = "WAIT_DRY"
            self.deadline = self.clock() + 10.0
            self.send(f"DRY {self.nonce}")
            self.announce("DRY sent once. Keep ESC OFF.")
        elif self.stage == "WAIT_DRY":
            phases = ["IDLE", "DRY", "DRY_OK"]
            if status.phase not in phases or phases.index(status.phase) < phases.index(old.phase):
                raise SessionError("Unexpected dry phase transition")
            self._maybe_prepare()
        elif self.stage == "WAIT_READY":
            phases = ["DRY_OK", "ARMING", "READY"]
            if status.phase not in phases or phases.index(status.phase) < phases.index(old.phase):
                raise SessionError("Unexpected PREP phase transition")
            if status.phase == "READY":
                self.token = status.token
                self.stage = "WAIT_GO"
                self.deadline = self.go_deadline
                self.announce("READY: Operator only: switch ESC ON, confirm stationary wheels, "
                              "normal neutral calibration, and physical cutoff in reach. "
                              "Then type GO and press Enter. Type STOP or close input to abort.")
        elif self.stage == "WAIT_GO":
            if status.phase != "READY" or status.used or status.token != self.token:
                raise SessionError("READY invalidated before GO")
            if self.go_after_status is not None and self.status_count > self.go_after_status:
                # Commit locally BEFORE the only write attempt. No replay path.
                self.shot_sent = True
                self.stage = "WAIT_CAPTURE"
                self.deadline = self.clock() + 8.0
                self.send(f"SHOT {self.token}")
                self.announce("SHOT sent ONCE after explicit GO. Stay at the ESC cutoff.")
        elif self.stage == "WAIT_CAPTURE":
            phases = ["READY", "SHOT", "DONE"]
            if status.phase not in phases or phases.index(status.phase) < phases.index(old.phase):
                raise SessionError("Unexpected shot phase transition")
            if old.used and not status.used:
                raise SessionError("Firmware cleared consumed latch")
            if status.phase == "READY" and not status.used and status.token != self.token:
                raise SessionError("Shot token changed during request")
            if status.phase == "DONE":
                self.done_status = True
                self._maybe_finish()
        else:
            raise SessionError(f"Unexpected status in {self.stage}")

    def receive(self, line):
        self.log.write("rx", line)
        self.check_deadline()
        tag = line.split(maxsplit=1)[0] if line else ""
        if tag == "BENCH_STATUS":
            self._handle_status(Status.parse(line))
        elif tag == "BLOCK":
            data = fields(line)
            kind = require(data, "kind", {"NEUTRAL", "SHOT"})
            require(data, "pass", {"1"})
            require(data, "rises", {"40"})
            require(data, "falls", {"40"})
            require(data, "bad", {"0"})
            require(data, "idle_low", {"1"})
            if self.stage == "WAIT_DRY":
                self.dry_blocks.append(kind)
            elif kind == "SHOT" and not self.shot_sent:
                raise SessionError("Unexpected SHOT block before GO")
        elif tag == "DRY_RESULT":
            if self.stage != "WAIT_DRY" or self.dry_result:
                raise SessionError("Unexpected/repeated DRY_RESULT")
            require(fields(line), "pass", {"1"})
            self.dry_result = True
            self._maybe_prepare()
        elif tag in {"BENCH_FAULT", "FAULT", "ERROR", "STOPPED", "REJECT"}:
            raise SessionError(f"Firmware rejected session: {line}")
        # Boot/debug lines are logged, but never accepted as a state transition.


def operator_reader(events):
    """Low-level stdin reader; early input is rejected, daemon never drives serial."""
    pending = bytearray()
    try:
        while True:
            chunk = os.read(sys.stdin.fileno(), 1024)
            if not chunk:
                events.put(None)
                return
            pending.extend(chunk)
            while b"\n" in pending:
                line, _, rest = pending.partition(b"\n")
                pending = bytearray(rest)
                events.put(line.rstrip(b"\r").decode("ascii", errors="replace"))
            if len(pending) > 128:
                events.put("INVALID_OPERATOR_INPUT")
                return
    except Exception:
        events.put(None)


def run(port, log, session_factory=Session):
    session = session_factory(port, log, announce=lambda message: print(message, flush=True))
    events = queue.Queue()
    pending = bytearray()
    def drain_operator():
        while True:
            try:
                line = events.get_nowait()
            except queue.Empty:
                break
            session.handle_user(line)
    try:
        # Read early only to reject premature/buffered GO or EOF. No user input is
        # accepted until the operator has the READY prompt. Never generate GO here.
        threading.Thread(target=operator_reader, args=(events,), daemon=True).start()
        while session.stage != "COMPLETE":
            session.check_deadline()
            # Check operator events BEFORE processing the next serial heartbeat.
            drain_operator()
            pending.extend(port.read(max(1, min(port.in_waiting, 4096))))
            while b"\n" in pending:
                line, _, rest = pending.partition(b"\n")
                pending = bytearray(rest)
                drain_operator()
                session.receive(line.rstrip(b"\r").decode("ascii", errors="replace"))
                if session.stage == "COMPLETE":
                    break
            if len(pending) > 8192:
                raise SessionError("Serial line exceeded capture limit")
        return 0
    except BaseException as exc:
        session.stop(exc if not isinstance(exc, KeyboardInterrupt) else "KeyboardInterrupt")
        return 1
