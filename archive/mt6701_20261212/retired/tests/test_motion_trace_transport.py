'''Fixture dây độc lập và cổng giả; không truy cập phần cứng.'''
import binascii
import struct
import pytest

from autopark.transport.motion_trace import TraceTransport, decode_ack, encode_request
from autopark.transport.protocol import FrameParser

ZERO = bytes(1)

def wire(raw, broken=False):
    packet = raw + struct.pack('<H', binascii.crc_hqx(raw, 0xFFFF) ^ int(broken))
    assert len(packet) < 254
    return b''.join(bytes((len(part) + 1,)) + part for part in packet.split(ZERO)) + ZERO

def ack(sid=7, seq=9, op=2, result=0, phase=2, reserved=0, cid=42, count=4802,
        version=2, kind=0xB1, broken=False):
    return wire(struct.pack('<BBIHBBBBII', version, kind, sid, seq, op, result, phase,
                            reserved, cid, count), broken)

class FakePort:
    '''Cổng giả hỗ trợ đọc ngắn, ghi một phần, reset và quyền sở hữu.'''
    def __init__(self, data=b'', chunk=4096, write_limit=3):
        self.buffer, self.written = bytearray(data), bytearray()
        self.chunk, self.write_limit = chunk, write_limit
        self.read_sizes, self.resets, self.closes, self.closed = [], 0, 0, False
    @property
    def in_waiting(self):
        return len(self.buffer)
    def feed(self, data):
        self.buffer.extend(data)
    def read(self, n=1):
        if self.closed:
            raise ValueError('Cổng giả đã đóng')
        self.read_sizes.append(n)
        n = min(n, self.chunk, len(self.buffer))
        data = bytes(self.buffer[:n])
        del self.buffer[:n]
        return data
    def write(self, data):
        if self.closed:
            raise ValueError('Cổng giả đã đóng')
        n = min(len(data), self.write_limit)
        self.written.extend(data[:n])
        return n
    def reset_input_buffer(self):
        self.resets += 1
        self.buffer.clear()
    def close(self):
        self.closes += 1
        self.closed = True

@pytest.mark.parametrize('op,arg', [(1, 4000), (2, 0), (3, 0), (3, 0xFFFFFFFF), (4, 0), (5, 0)])
def test_request_independent_wire(op, arg):
    expected = wire(struct.pack('<BBIHBI', 2, 0xB0, 0x12345678, 65535, op, arg))
    assert encode_request(0x12345678, 65535, op, arg) == expected
    assert len(expected) <= 81

@pytest.mark.parametrize('args', [(0, 1, 2, 0), (True, 1, 2, 0), (1, -1, 2, 0),
    (1, 65536, 2, 0), (1, 1, 0, 0), (1, 1, 1, 3999), (1, 1, 4, 1),
    (1, 1, 3, -1), (1, 1, 3, 2**32), (1, 1.0, 2, 0), (1, 1, 2, False)])
def test_request_strict(args):
    with pytest.raises(ValueError):
        encode_request(*args)

def test_ack_exact():
    assert decode_ack(ack()) == dict(session_id=7, sequence=9, op=2, result=0, phase=2,
                                     capture_id=42, frame_count=4802)

@pytest.mark.parametrize('changes', [dict(sid=0), dict(op=0), dict(op=6), dict(result=6),
    dict(phase=3), dict(reserved=1), dict(version=1), dict(kind=0xB0), dict(broken=True)])
def test_ack_bad_fields(changes):
    with pytest.raises(ValueError):
        decode_ack(ack(**changes))

@pytest.mark.parametrize('frame', [ack()[:-1], ZERO + ack(), ack() + ZERO, bytes((2, 0)),
    wire(struct.pack('<BBIH', 2, 0xB1, 7, 9)), b'x' * 81 + ZERO])
def test_ack_bad_framing(frame):
    with pytest.raises(ValueError):
        decode_ack(frame)

def test_partial_interleaving_and_repeated_ack_preserved():
    frame = ack()
    vehicle = wire(struct.pack('<BBIHB', 1, 2, 7, 1, 4))
    port = FakePort(frame[:5])
    mux = TraceTransport(port)
    assert mux.in_waiting == 5 and mux.read(20) == b''
    assert mux.take_diagnostics() == []
    port.feed(frame[5:] + vehicle + frame)
    assert mux.read(2) == vehicle[:2]
    assert mux.in_waiting == len(vehicle) - 2
    assert mux.read(4096) == vehicle[2:]
    assert mux.take_diagnostics() == [frame, frame]
    assert mux.diagnostic_errors == 0

def test_malformed_v1_and_foreign_version_go_to_original_parser():
    raw = struct.pack('<BBIHB', 1, 2, 7, 1, 4)
    data = wire(raw) + wire(raw, True) + bytes((5, 1, 0))
    data += wire(bytes((3,)) + raw[1:]) + wire(raw + bytes((1,)))
    mux = TraceTransport(FakePort(data))
    preserved = mux.read(4096)
    assert preserved == data and mux.diagnostic_errors == 0
    parser = FrameParser()
    assert len(parser.feed(preserved)) == 1
    assert (parser.stats.crc, parser.stats.cobs, parser.stats.version, parser.stats.length) == (1, 1, 1, 1)

def test_reject_v2_corruption_unknown_type_and_wrong_length():
    invalid = ack(broken=True) + ack(kind=0xAF) + ack(reserved=1)
    invalid += wire(struct.pack('<BBIH', 2, 0xA2, 42, 1))
    invalid += encode_request(7, 10, 2)
    data = wire(struct.pack('<BBIHIB', 2, 0xA3, 42, 3, 12345, 1))
    mux = TraceTransport(FakePort(invalid + data))
    assert mux.read(4096) == b''
    assert mux.take_diagnostics() == [data] and mux.diagnostic_errors == 5

def test_oversize_drops_until_delimiter_and_reads_are_bounded():
    vehicle = wire(struct.pack('<BBIHB', 1, 2, 7, 1, 4))
    port = FakePort(b'x' * 5000 + ZERO + vehicle)
    mux = TraceTransport(port)
    assert mux.read(4096) == b''
    assert mux.read(4096) == vehicle and mux.diagnostic_errors == 1
    assert max(port.read_sizes) <= 4096

def test_queue_overflow_is_counted_and_never_replaces_old_frames():
    frames = [ack(seq=i) for i in range(129)]
    mux = TraceTransport(FakePort(b''.join(frames)))
    assert mux.read(4096) == b''
    assert mux.diagnostic_errors == 1 and mux.take_diagnostics() == frames[:128]
    assert mux.take_diagnostics() == []
    mux.reset_input_buffer()
    assert mux.diagnostic_errors == 1

@pytest.mark.parametrize('owned', [False, True])
def test_short_reads_reset_partial_write_and_close(owned):
    port = FakePort(ack(), chunk=1)
    mux = TraceTransport(port, owns_source=owned)
    assert mux.read(0) == b'' and port.read_sizes == []
    assert mux.read(5) == b'' and len(port.read_sizes) == 1
    mux.reset_input_buffer()
    assert port.resets == 1 and mux.take_diagnostics() == []
    port.chunk = 4096
    port.feed(ack(seq=10))
    assert mux.take_diagnostics() == [ack(seq=10)]
    assert mux.write(b'abcdef') == 3 and port.written == b'abc'
    mux.close()
    mux.close()
    assert port.closes == int(owned) and mux.in_waiting == 0
    with pytest.raises(ValueError):
        mux.read(1)
