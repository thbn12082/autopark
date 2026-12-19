"""Đưa khung từ bo giả qua đúng luồng APB1, không mở cổng USB, mạng hay tiến trình."""

from queue import Queue
from types import SimpleNamespace

from autopark.transport.ssh_serial import SshSerialPort


def local_pi_stream(board):
    """Đầu dưới là FirmwareSerialLoopback. Chỉ thay tiến trình SSH ở biên."""
    packets = Queue()
    packets.put(b"APB1 offline-fixture\n")
    step = board.advance

    def publish():
        if not board.in_waiting:
            return
        data = board.read(board.in_waiting)
        # Chờ luồng đọc đưa đủ byte vào cổng trước khi đồng hồ giả đi tiếp.
        with wire._cond:
            size = len(wire._buf) + len(data)
            packets.put(data)
            assert wire._cond.wait_for(lambda: len(wire._buf) >= size, timeout=2.)

    def advance(ms):
        step(ms)
        publish()

    def close():
        board.close()
        packets.put(b"")

    def process(command, **kwargs):
        assert command == ["offline-fixture"]
        return SimpleNamespace(
            stdin=SimpleNamespace(write=board.write, flush=publish, close=close),
            stdout=SimpleNamespace(read=lambda size: packets.get(), close=lambda: None),
            wait=lambda timeout: 0,
        )

    wire = SshSerialPort(["offline-fixture"], popen=process, timeout=0, label="Pi giả trong bộ nhớ")
    assert wire.wait_ready(2.) == "offline-fixture"
    board.advance = advance
    receive = wire.read

    def read(size=1):
        # Không có bộ định giờ vật lý. Chỉ nhích đồng hồ khi chờ dữ liệu mới.
        if not wire.in_waiting:
            advance(board.read_advance_ms)
        return receive(size)

    wire.read = read
    return wire
