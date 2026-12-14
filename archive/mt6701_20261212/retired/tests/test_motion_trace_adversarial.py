"""Kiểm thử ngoại tuyến bằng khung tự dựng; không mở cổng hay thực hiện chuyển động."""
from copy import deepcopy
import struct

import pytest

from autopark.transport.motion_trace import TraceTransport, decode_ack, encode_request
from autopark.transport.diagnostic_recorder import decode_capture
from autopark.evaluation.motion_trace import analyze_motion_trace


def _crc(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def _cobs(data):
    out = bytearray([0])
    index, code = 0, 1
    for byte in data:
        if byte == 0:
            out[index] = code
            index, code = len(out), 1
            out.append(0)
        else:
            out.append(byte)
            code += 1
            if code == 255:
                out[index] = code
                index, code = len(out), 1
                out.append(0)
    out[index] = code
    return bytes(out)


def _wire(version, kind, identity, sequence, payload, bad_crc=False):
    body = struct.pack('<BBIH', version, kind, identity, sequence) + payload
    crc = _crc(body) ^ int(bad_crc)
    return _cobs(body + struct.pack('<H', crc)) + b'\x00'


def _ack(sid=7, seq=9, op=2, result=0, phase=2, reserved=0, cid=17, count=37):
    return _wire(2, 0xB1, sid, seq, struct.pack('<BBBBII', op, result, phase, reserved, cid, count))


def _v1(seq=1, bad_crc=False):
    return _wire(1, 0x83, 7, seq, bytes(43), bad_crc)


class Source:
    """Nguồn giả trả ngay phần có sẵn và phát hiện yêu cầu đọc có thể chờ thêm byte."""
    def __init__(self, data=b'', chunk=4096):
        self.data, self.chunk = bytearray(data), chunk
        self.read_sizes, self.writes = [], []
        self.closes = self.resets = 0

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, n):
        assert 0 < n <= min(4096, len(self.data))
        self.read_sizes.append(n)
        count = min(n, self.chunk)
        result = bytes(self.data[:count])
        del self.data[:count]
        return result

    def write(self, data):
        self.writes.append(bytes(data))
        return min(3, len(data))

    def reset_input_buffer(self):
        self.resets += 1
        self.data.clear()

    def close(self):
        self.closes += 1


def _drain(mux, source):
    received = bytearray()
    for _ in range(source.in_waiting + mux.in_waiting + 10):
        if not mux.in_waiting:
            return bytes(received)
        received.extend(mux.read(4096))
    pytest.fail('Bộ tách khung không tiến triển với nguồn hữu hạn')


@pytest.mark.parametrize('op,arg', [(1, 4000), (2, 0), (3, 0), (3, 0xFFFFFFFF), (4, 0), (5, 0)])
def test_request_matches_independent_wire(op, arg):
    assert _crc(b'123456789') == 0x29B1
    expected = _wire(2, 0xB0, 0xFFFFFFFF, 65535, struct.pack('<BI', op, arg))
    assert encode_request(0xFFFFFFFF, 65535, op, arg) == expected
    assert encode_request(1, 0, 2) == _wire(2, 0xB0, 1, 0, struct.pack('<BI', 2, 0))


@pytest.mark.parametrize('args', [
    (0, 0, 2, 0), (-1, 0, 2, 0), (2**32, 0, 2, 0), (True, 0, 2, 0),
    (1, -1, 2, 0), (1, 65536, 2, 0), (1, False, 2, 0),
    (1, 0, 0, 0), (1, 0, 6, 0), (1, 0, True, 4000),
    (1, 0, 1, 0), (1, 0, 1, 3999), (1, 0, 1, 4001),
    (1, 0, 2, 1), (1, 0, 4, 1), (1, 0, 5, 1),
    (1, 0, 3, -1), (1, 0, 3, 2**32), (1, 0, 3, False),
    (1.0, 0, 2, 0), (1, 0, '2', 0), (1, 0, 3, 1.5),
])
def test_request_rejects_invalid_fields(args):
    with pytest.raises((ValueError, TypeError)):
        encode_request(*args)


@pytest.mark.parametrize('result', range(6))
@pytest.mark.parametrize('phase,cid,count', [(0, 0, 0), (1, 17, 0), (2, 17, 37)])
def test_ack_exact_fields(result, phase, cid, count):
    frame = _ack(sid=0xFFFFFFFF, seq=65535, result=result, phase=phase, cid=cid, count=count)
    assert decode_ack(frame) == dict(session_id=0xFFFFFFFF, sequence=65535, op=2,
                                    result=result, phase=phase, capture_id=cid, frame_count=count)


def _bad_acks():
    valid = _ack()
    payload = struct.pack('<BBBBII', 2, 0, 2, 0, 17, 37)
    return [valid[:-1], b'\x00' + valid, valid + valid, valid + b'x', b'\x00',
            _wire(2, 0xB1, 7, 9, payload, True),
            _wire(1, 0xB1, 7, 9, payload), _wire(2, 0xB0, 7, 9, payload),
            _wire(2, 0xB1, 7, 9, payload[:-1]), _wire(2, 0xB1, 7, 9, payload + b'x'),
            _ack(sid=0), _ack(op=0), _ack(op=6), _ack(result=6), _ack(phase=3), _ack(reserved=1)]


@pytest.mark.parametrize('frame', _bad_acks())
def test_ack_rejects_framing_crc_length_and_ranges(frame):
    with pytest.raises((ValueError, TypeError)):
        decode_ack(frame)


@pytest.mark.parametrize('chunk', [1, 7, 4096])
def test_demux_preserves_v1_and_diagnostic_bytes(chunk):
    vehicle = [_v1(), _v1(2, True)]
    diagnostics = [_ack(), _wire(2, 0xA3, 17, 333, struct.pack('<IB', 12345, 1))]
    source = Source(vehicle[0] + diagnostics[0] + vehicle[1] + diagnostics[1], chunk)
    mux = TraceTransport(source)
    assert _drain(mux, source) == b''.join(vehicle)
    assert mux.take_diagnostics() == diagnostics
    assert mux.take_diagnostics() == []
    assert mux.diagnostic_errors == 0
    assert source.writes == [] and source.resets == 0


def test_partial_frame_and_empty_read_never_wait():
    frame = _v1()
    source = Source(frame[:-1])
    mux = TraceTransport(source)
    assert mux.read(0) == b'' and source.read_sizes == []
    assert _drain(mux, source) == b''
    assert mux.read(4096) == b'' and mux.take_diagnostics() == []
    source.data.extend(frame[-1:] + _ack())
    assert _drain(mux, source) == frame
    assert mux.take_diagnostics() == [_ack()]


def test_source_reads_bounded_and_in_waiting_tracks_vehicle_bytes():
    frame = _v1()
    source = Source(frame * 200)
    mux = TraceTransport(source)
    assert mux.in_waiting == len(frame) * 200
    first = mux.read(1)
    assert len(first) <= 1
    assert first + _drain(mux, source) == frame * 200
    assert source.read_sizes and max(source.read_sizes) <= 4096
    assert mux.in_waiting == 0


@pytest.mark.parametrize('bad', [
    _wire(2, 0xB1, 7, 9, struct.pack('<BBBBII', 2, 0, 2, 0, 17, 37), True),
    _wire(2, 0xFE, 7, 9, b''), _wire(2, 0xA3, 17, 9, b'x'),
    _ack(reserved=1), _ack(result=6), _ack(phase=3),
    b'\x01' * 81 + b'\x00',
])
def test_corruption_is_counted_and_resynchronizes(bad):
    source = Source(bad + _v1() + _ack())
    mux = TraceTransport(source)
    assert _drain(mux, source) == _v1()
    assert mux.take_diagnostics() == [_ack()]
    assert isinstance(mux.diagnostic_errors, int) and mux.diagnostic_errors >= 1


def test_queue_overflow_is_visible_and_vehicle_channel_survives():
    frames = [_ack(seq=seq) for seq in range(140)]
    source = Source(b''.join(frames) + _v1())
    mux = TraceTransport(source)
    assert _drain(mux, source) == _v1()
    kept = mux.take_diagnostics()
    assert len(kept) <= 128 and mux.diagnostic_errors > 0
    indices = [frames.index(frame) for frame in kept]
    assert indices == sorted(set(indices))
    assert mux.take_diagnostics() == []


def test_reset_is_explicit_and_clears_partial_and_diagnostic_buffers():
    source = Source(_ack() + _v1()[:-1])
    mux = TraceTransport(source)
    assert source.resets == 0 and _drain(mux, source) == b''
    mux.reset_input_buffer()
    assert source.resets == 1 and mux.take_diagnostics() == []
    source.data.extend(_v1(2) + _ack(seq=10))
    assert _drain(mux, source) == _v1(2)
    assert mux.take_diagnostics() == [_ack(seq=10)]


@pytest.mark.parametrize('owned', [False, True])
def test_partial_write_and_idempotent_ownership(owned):
    source = Source()
    mux = TraceTransport(source, owns_source=owned)
    data = _wire(2, 0xB0, 7, 1, struct.pack('<BI', 2, 0))
    assert mux.write(data) == 3 and source.writes == [data]
    mux.close()
    mux.close()
    assert source.closes == int(owned)


def test_default_ownership_closes_source_once():
    source = Source()
    mux = TraceTransport(source)
    mux.close()
    mux.close()
    assert source.closes == 1


def _frames(full=True):
    """Tạo bằng chứng tổng hợp; cả dạng dây lẫn CRC đều độc lập mã sản phẩm."""
    cid, duration = 17, 4000000 if full else 100000
    frames = []
    def add(kind, fmt, *values):
        frames.append(_wire(2, kind, cid, len(frames), struct.pack(fmt, *values)))
    add(0xA0, '<IQIibbBB', 123, 1000000, duration, 220980, 1, 1, 2, 1)
    raw_count = 4000 if full else 35
    for index in range(raw_count):
        t = index * 1000
        add(0xA1, '<IiHBBIIIB', t, t, 8192, 128, 0, 0, 0, 0, 3)
    if full:
        for t in range(0, duration, 10000):
            pulse = 400000 <= t < 600000
            add(0xA2, '<IiiqiIHHhBB', t, t, t, 0, 0, 0, 8192,
                1520 if pulse else 1500, 53 if pulse else 0, 3 if pulse else 1, 3)
        for t in range(0, duration, 20000):
            width = 1520 if 400000 <= t < 600000 else 1500
            add(0xA3, '<IB', t, 1)
            add(0xA3, '<IB', t + width, 0)
    add(0xA5, '<9IBI', duration, raw_count, 400 if full else 0, 400 if full else 0,
        0, 0, 0, 0, 0, 1, 0)
    return frames


def test_paged_dump_preserves_global_sequence_and_capture_identity():
    frames = _frames(False)
    source = Source()
    mux = TraceTransport(source)
    reconstructed = []
    for request_seq, offset in enumerate(range(0, len(frames), 32), 1):
        ack = _ack(seq=request_seq, op=3, count=len(frames))
        source.data.extend(ack + b''.join(frames[offset:offset + 32]) + _v1(request_seq))
        assert _drain(mux, source) == _v1(request_seq)
        diagnostics = mux.take_diagnostics()
        assert diagnostics[0] == ack
        reconstructed.extend(diagnostics[1:])
    assert reconstructed == frames
    capture = decode_capture(b''.join(reconstructed))
    assert capture['capture_id'] == 17 and len(capture['raw']) == 35
    assert source.writes == [] and mux.diagnostic_errors == 0
    for damaged in [frames[:-1], frames[:10] + frames[11:], frames[:10] + frames[9:]]:
        with pytest.raises(ValueError):
            decode_capture(b''.join(damaged))


@pytest.fixture(scope='module')
def capture():
    return decode_capture(b''.join(_frames()))


def _report(capture):
    before = deepcopy(capture)
    result = analyze_motion_trace(capture)
    assert capture == before
    assert result['motion_verified'] is False and result['esc_connector_verified'] is False
    assert result['pwm_match_status'] in ('pass', 'fail', 'unknown')
    assert isinstance(result['speed_replay'], dict) and isinstance(result['quality_failures'], list)
    assert 'limits' in result and 'explanation' in result
    return result


def test_matching_pulse_proves_only_gpio_comparison(capture):
    report = _report(capture)
    assert report['capture_complete'] is True and report['data_quality_ok'] is True
    assert report['pwm_exercised'] is True and report['pwm_match_status'] == 'pass'


def test_neutral_capture_is_not_motion_acceptance(capture):
    data = deepcopy(capture)
    for row in data['control']:
        row.update(pwm_requested_us=1500, effort_permille=0, state=1)
    for index in range(0, len(data['edges']), 2):
        data['edges'][index + 1]['t_us'] = data['edges'][index]['t_us'] + 1500
    report = _report(data)
    assert report['pwm_exercised'] is False and report['pwm_match_status'] == 'pass'


@pytest.mark.parametrize('remove_requested', [False, True])
def test_non_neutral_requires_requested_and_observed_pulses(capture, remove_requested):
    data = deepcopy(capture)
    if remove_requested:
        for row in data['control']:
            row['pwm_requested_us'] = 1500
    else:
        for index in range(0, len(data['edges']), 2):
            data['edges'][index + 1]['t_us'] = data['edges'][index]['t_us'] + 1500
    report = _report(data)
    assert report['pwm_exercised'] is False and report['pwm_match_status'] == 'fail'
    assert report['data_quality_ok'] is False and report['quality_failures']


@pytest.mark.parametrize('offset,status', [(8, 'pass'), (9, 'fail')])
def test_width_tolerance_boundary(capture, offset, status):
    data = deepcopy(capture)
    for index in range(0, len(data['edges']), 2):
        if 400000 <= data['edges'][index]['t_us'] < 600000:
            data['edges'][index + 1]['t_us'] += offset
    assert _report(data)['pwm_match_status'] == status


@pytest.mark.parametrize('offset,good', [(100, True), (101, False)])
def test_period_tolerance_boundary(capture, offset, good):
    data = deepcopy(capture)
    for index in (40, 41):
        data['edges'][index]['t_us'] += offset
    assert _report(data)['data_quality_ok'] is good


@pytest.mark.parametrize('damage', ['missing_edge', 'repeated_level', 'raw_gap', 'control_gap', 'counter', 'guard'])
def test_quality_damage_cannot_pass(capture, damage):
    data = deepcopy(capture)
    if damage == 'missing_edge':
        data['edges'].pop(41)
    elif damage == 'repeated_level':
        data['edges'][42]['level'] = 0
    elif damage == 'raw_gap':
        del data['raw'][10:20]
    elif damage == 'control_gap':
        del data['control'][20:25]
    elif damage == 'counter':
        for row in data['raw'][100:]:
            row['read_errors'] = 1
    else:
        data['guards'] = [dict(t_us=500000, loop_gap_ms=101)]
    for key, prefix in [('raw', 'raw'), ('control', 'control'), ('edges', 'edge'), ('guards', 'guard')]:
        data['end'][prefix + '_count'] = len(data[key])
    report = _report(data)
    assert report['data_quality_ok'] is False and report['quality_failures']


@pytest.mark.parametrize('flags', [0, 1, 3])
def test_motion_requires_setup_and_clear_neutral_only_bit(capture, flags):
    data = deepcopy(capture)
    data['header']['flags'] = flags
    report = _report(data)
    assert report['data_quality_ok'] is False and report['quality_failures']


def test_signed_speed_all_states_and_invalid_samples_are_retained(capture):
    data = deepcopy(capture)
    for state, row in enumerate(data['control'][:5]):
        row['state'] = state
    data['control'][2].update(flags=0, speed_mm_s=-7, counts=-1)
    data['raw'][20]['flags'] = 0
    _report(data)
