"""Offline regressions for device cleanup; all I/O is injected or help-only."""
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from autopark.transport.ssh_serial import SshSerialPort


@pytest.mark.parametrize("first_write", [0, None])
def test_ssh_write_without_progress_fails_before_retry(first_write):
    # A second write raises a different error so the old zero-write loop cannot
    # hang the test process. No SSH process or serial port is created.
    writer = Mock(side_effect=[first_write, AssertionError("retried stalled pipe")])
    port = object.__new__(SshSerialPort)
    port._cond = threading.Condition()
    port._closed, port._ready, port._ended = False, True, None
    port._buf = bytearray()
    port.label = "fake Pi"
    port._process = SimpleNamespace(stdin=SimpleNamespace(write=writer, flush=Mock()))
    with pytest.raises(OSError, match="không nhận dữ liệu"):
        port.write(b"command")
    writer.assert_called_once()


def test_ssh_partial_write_still_finishes_every_byte():
    chunks = []

    def write(data):
        chunks.append(bytes(data[:2]))
        return min(2, len(data))

    port = object.__new__(SshSerialPort)
    port._cond = threading.Condition()
    port._closed, port._ready, port._ended = False, True, None
    port._buf = bytearray()
    port.label = "fake Pi"
    flush = Mock()
    port._process = SimpleNamespace(stdin=SimpleNamespace(write=write, flush=flush))
    assert port.write(b"abcde") == 5
    assert b"".join(chunks) == b"abcde"
    flush.assert_called_once()


@pytest.mark.parametrize("entry", [
    ["-m", "firmware.wheel_speed_bench.mt_session"],
    ["firmware/wheel_speed_bench/mt_session.py"],
])
def test_mt_bench_help_supports_module_and_script_entrypoints(entry):
    result = subprocess.run([sys.executable, "-X", "utf8", *entry, "--help"],
                            cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, text=True, encoding="utf-8", timeout=10)
    assert result.returncode == 0, result.stderr
    assert "--port" in result.stdout and "--log" in result.stdout


def test_restarting_observation_discards_previous_odometry(monkeypatch):
    from autopark.lidar import scan_odometry
    from autopark.rig.remote_view_link import RemoteSensorLink

    link = RemoteSensorLink("example.invalid", check_esp32=False)
    link._odometry = SimpleNamespace(update=lambda *args: SimpleNamespace(
        status="OK", x=42., y=0., theta=0.))
    link._odometry_epoch = 3
    link._odometry_failures = 2
    monkeypatch.setattr(scan_odometry, "ScanOdometry", lambda: SimpleNamespace(
        update=lambda *args: SimpleNamespace(status="INIT", x=0., y=0., theta=0.)))
    # Replace the entire network worker: this must never launch SSH.
    monkeypatch.setattr(link, "_run", lambda: None)
    link.start()
    link._thread.join(timeout=1)
    assert not link._thread.is_alive()
    pose, epoch = link._odometry_step(SimpleNamespace(angles_rad=(0.,), ranges_m=(1.,)), 1_000_000_000)
    assert pose == (0., 0., 0.)
    assert epoch == 4
    assert link.snapshot().stream_generation == 1
