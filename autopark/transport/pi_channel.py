"""Kênh người dùng cục bộ trên Pi. Chỉ dịch vụ sở hữu hai cổng USB."""
import argparse
import os
import subprocess
import time
from ipaddress import IPv4Address
from pathlib import Path
import socket
import stat
import struct
from contextlib import contextmanager
from threading import Condition, Thread


def _address():
    uid = os.getuid()
    folder = Path("/run/user") / str(uid)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise PermissionError("Thư mục phiên không riêng tư")
    return str(folder/"autopark-fsd.sock")


def _check(peer):
    cred = struct.Struct("iII")
    raw = peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, cred.size)
    if cred.unpack(raw)[1] != os.getuid():
        raise PermissionError("Không cùng người dùng Pi")


@contextmanager
def listen():
    """Khóa trước khi mở USB, từ chối chủ phiên thứ hai kể cả lúc khởi động."""
    import fcntl
    path = _address()
    with open(path+".lock", "a") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(path):
            info = os.lstat(path)
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise PermissionError(path)
            os.unlink(path)
        server.bind(path)
        try:
            os.chmod(path, 0o600)
            server.listen(1)
            server.settimeout(.05)
            yield server
        finally:
            Path(path).unlink(missing_ok=True)


class LatestOutput:
    """Chỉ giữ khung mới nhất chưa gửi. Mất người đọc không chặn vòng lái."""
    def __init__(self, peer, wire):
        self.peer, self.wire = peer, wire
        self.cond = Condition()
        self.pending = None
        self.thread = Thread(target=self._send, name="fsd-publisher", daemon=True)

    def write(self, frame):
        with self.cond:
            self.pending = frame
            self.cond.notify()

    def flush(self):
        # Mỗi bản ghi JSON là một khung hoàn chỉnh.
        pass

    def _send(self):
        try:
            while not self.wire.closed.is_set():
                with self.cond:
                    self.cond.wait_for(lambda: self.pending is not None or self.wire.closed.is_set(), .1)
                    frame, self.pending = self.pending, None
                if frame is not None and not self.wire.closed.is_set():
                    self.peer.sendall(frame)
        except OSError:
            self.wire.stop()
            self.wire.closed.set()


@contextmanager
def connect_client(peer, wire):
    _check(peer)
    peer.settimeout(1.2)
    stream = peer.makefile("rb")
    output = LatestOutput(peer, wire)
    reader = wire.listen(stream)
    output.thread.start()
    try:
        yield output
    finally:
        wire.closed.set()
        wire.stop()
        try:
            peer.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        with output.cond:
            output.cond.notify_all()
        output.thread.join(1.5)
        reader.join(1.5)
        stream.close()


def attach():
    """Chuyển tiếp SSH. Mất phiên thì thoát, không mở hoặc cấu hình USB."""
    import select
    path = _address()
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(2.)
        peer.connect(path)
        _check(peer)
        peer.setblocking(False)
        os.set_blocking(1, False)
        fd = peer.fileno()
        tx = rx = b""
        while True:
            events = select.poll()
            events.register(0, 0 if tx else select.POLLIN)
            events.register(1, select.POLLOUT if rx else 0)
            events.register(fd, (0 if rx else select.POLLIN) | (select.POLLOUT if tx else 0))
            result = dict(events.poll())
            if any(mask & (select.POLLHUP | select.POLLERR | select.POLLNVAL) for mask in result.values()):
                return
            try:
                if result.get(0) and not (tx := os.read(0, 4096)):
                    return
                if result.get(fd, 0) & select.POLLIN and not (rx := peer.recv(65536)):
                    return
                if result.get(fd, 0) & select.POLLOUT:
                    tx = tx[peer.send(tx):]
                if result.get(1):
                    rx = rx[os.write(1, rx):]
            except BlockingIOError:
                continue


def start_once(host):
    """Chỉ khởi động theo lệnh mở lần đầu, không gọi từ vòng nối lại."""
    unit = "autopark-fsd.service"
    check = ["systemctl", "--user", "is-active", "--quiet", unit]
    if subprocess.run(check, timeout=3).returncode == 0:
        return _wait_for_socket()
    root = Path.cwd().resolve()
    python = root.parent/"venv"/"bin"/"python"
    if not python.is_file() or not (root/"autopark"/"bootstrap"/"pi_parking.py").is_file():
        raise RuntimeError("Thiếu bản cài Pi")
    subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit="+unit,
                    "--working-directory="+str(root), "--property=Restart=no",
                    "--setenv=OPENBLAS_NUM_THREADS=1", "--setenv=OMP_NUM_THREADS=1",
                    str(python), "-B", "-u", "-m", "autopark.bootstrap.pi_parking",
                    "--service", "--host", str(host)], timeout=6, check=True)
    _wait_for_socket()


def _wait_for_socket():
    """Dịch vụ vừa active chưa chắc đã mở xong đầu nối."""
    deadline = time.monotonic()+8.
    while time.monotonic() < deadline:
        if os.path.exists(_address()):
            return
        time.sleep(.05)
    raise RuntimeError("Chưa có dịch vụ Pi, xem journalctl --user -u autopark-fsd")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--start-once", type=IPv4Address)
    args = parser.parse_args()
    if args.start_once:
        start_once(args.start_once)
    attach()


if __name__ == "__main__":
    main()
