'''Giải mã nghiêm ngặt bản ghi chẩn đoán v2, hoàn toàn không thực hiện I/O.'''
from __future__ import annotations

import struct

from autopark.transport.protocol import crc16_ccitt_false, cobs_encode, cobs_decode

VERSION = 2
HEADER, RAW, CONTROL, EDGE, GUARD, END = range(0xA0, 0xA6)
_ZERO = bytes((0,))
_ENVELOPE = struct.Struct('<BBIH')
_SPECS = {
    HEADER: ('<IQIibbBB', 'boot_id started_us duration_us um_per_rev mt_direction esc_direction flags reset_reason'),
    RAW: ('<IiHBBIIIB', 't_us sample_us mean_raw hi lo read_errors glitches timing_errors flags'),
    CONTROL: ('<IiiqiIHHhBB', 't_us sample_us received_us counts speed_mm_s errors mean_raw pwm_requested_us effort_permille state flags'),
    EDGE: ('<IB', 't_us level'),
    GUARD: ('<II', 't_us loop_gap_ms'),
    END: ('<9IBI', 'ended_us raw_count control_count edge_count guard_count raw_dropped control_dropped edge_dropped guard_dropped reason rejected_commands'),
}
_SPECS = {kind: (struct.Struct(fmt), names.split()) for kind, (fmt, names) in _SPECS.items()}
_GROUPS = ((RAW, 'raw', 'raw', 4200), (CONTROL, 'control', 'control', 512),
           (EDGE, 'edges', 'edge', 512), (GUARD, 'guards', 'guard', 64))
_MAX_FRAMES = 2 + sum(group[3] for group in _GROUPS)

def _require(condition, message):
    if not condition:
        raise ValueError(message)

def _fields(kind, record):
    layout, names = _SPECS[kind]
    _require(isinstance(record, dict) and set(record) == set(names), 'Sai tập trường bản ghi')
    _require(all(type(record[name]) is int for name in names), 'Trường phải là số nguyên')
    try:
        layout.pack(*(record[name] for name in names))
    except (struct.error, OverflowError) as exc:
        raise ValueError('Trường vượt miền biểu diễn trên dây') from exc

def _validate_capture(capture):
    '''Kiểm cấu trúc và bất biến; reset_reason giữ nguyên mã u8 của bo.'''
    keys = {'capture_id', 'header', 'raw', 'control', 'edges', 'guards', 'end'}
    _require(isinstance(capture, dict) and set(capture) == keys, 'Thiếu hoặc thừa phần capture')
    cid = capture['capture_id']
    _require(type(cid) is int and 0 < cid <= 0xFFFFFFFF, 'capture_id không hợp lệ')
    h, end = capture['header'], capture['end']
    _fields(HEADER, h)
    _fields(END, end)
    duration = h['duration_us']
    _require(100000 <= duration <= 4000000, 'Thời lượng ngoài 100..4000 ms')
    _require(h['um_per_rev'] == 220980 and h['mt_direction'] in (-1, 1) and h['esc_direction'] == 1,
             'Cấu hình khác hồ sơ chẩn đoán ứng viên')
    _require(0 <= h['flags'] <= 7, 'Cờ HEADER không hợp lệ')
    _require(end['reason'] in (1, 2, 3), 'Lý do kết thúc không hợp lệ')
    _require(end['ended_us'] <= duration, 'Kết thúc vượt thời lượng')
    if end['reason'] == 1:
        _require(end['ended_us'] == duration, 'Deadline phải kết thúc tại thời lượng')
    for kind, key, prefix, capacity in _GROUPS:
        records = capture[key]
        _require(isinstance(records, list) and len(records) <= capacity, 'Vượt dung lượng hoặc sai danh sách')
        _require(end[prefix + '_count'] == len(records), 'Số lượng footer không khớp')
        previous = -1
        for record in records:
            _fields(kind, record)
            t = record['t_us']
            _require(previous <= t < duration and t <= end['ended_us'], 'Timestamp ngoài miền hoặc sai thứ tự')
            previous = t
            if kind in (RAW, CONTROL):
                _require(0 <= record['flags'] <= 3, 'Cờ bản ghi không hợp lệ')
                usable = record['flags'] & (2 if kind == RAW else 1)
                _require(not usable or record['mean_raw'] < 16384, 'Góc trung bình hợp lệ vượt 14 bit')
                _require(record['sample_us'] <= t and h['started_us'] + record['sample_us'] >= 0,
                         'Thời điểm mẫu không hợp lệ')
            if kind == CONTROL:
                _require(record['sample_us'] <= record['received_us'] <= t, 'Thời điểm nhận không hợp lệ')
                _require(record['state'] in range(5), 'Mã trạng thái không hợp lệ')
                _require(-1000 <= record['effort_permille'] <= 1000, 'Effort vượt miền permille')
            if kind == EDGE:
                _require(record['level'] in (0, 1), 'Mức cạnh phải là 0 hoặc 1')
    drops = [end[prefix + '_dropped'] for _, _, prefix, _ in _GROUPS]
    if end['reason'] == 3:
        _require(sum(drops) == 1 and end['ended_us'] < duration, 'Overflow phải dừng ngay lần đầu')
        # reason=3 cũng giữ bằng chứng mẫu không lưu được do sai miền/thời gian;
        # không bắt bộ đệm đầy rồi mới chấp nhận bản ghi lỗi này.
    else:
        _require(not any(drops), 'Có mất bản ghi nhưng không kết thúc do overflow')

def encode_frame(kind: int, capture_id: int, sequence: int, payload: bytes) -> bytes:
    '''Đóng một frame phục vụ kiểm thử; không kiểm ngữ nghĩa nội dung payload.'''
    _require(type(kind) is int and kind in _SPECS, 'Loại frame không hợp lệ')
    _require(type(capture_id) is int and 0 < capture_id <= 0xFFFFFFFF, 'capture_id không hợp lệ')
    _require(type(sequence) is int and 0 <= sequence <= 0xFFFF, 'Sequence không hợp lệ')
    _require(isinstance(payload, bytes) and len(payload) == _SPECS[kind][0].size, 'Sai độ dài payload')
    raw = _ENVELOPE.pack(VERSION, kind, capture_id, sequence) + payload
    packet = raw + struct.pack('<H', crc16_ccitt_false(raw))
    encoded = cobs_encode(packet) + _ZERO
    _require(len(packet) <= 64 and len(encoded) <= 80, 'Frame vượt giới hạn')
    return encoded

def decode_capture(data: bytes) -> dict:
    '''Chỉ nhận một dump đầy đủ; cho phép byte zero dẫn đầu, không nhận lời thoại.'''
    _require(isinstance(data, bytes), 'Dump phải là bytes')
    stream = data.lstrip(_ZERO)
    _require(bool(stream) and stream.endswith(_ZERO), 'Dump rỗng hoặc thiếu delimiter cuối')
    frames = stream[:-1].split(_ZERO)
    _require(2 <= len(frames) <= _MAX_FRAMES, 'Số frame không hợp lệ')
    result = {'capture_id': 0, 'header': None, 'raw': [], 'control': [],
              'edges': [], 'guards': [], 'end': None}
    destinations = {kind: (key, capacity) for kind, key, _, capacity in _GROUPS}
    previous_kind = HEADER
    for index, encoded in enumerate(frames):
        _require(0 < len(encoded) < 80, 'Frame rỗng hoặc vượt giới hạn encoded')
        try:
            packet = cobs_decode(encoded)
        except (ValueError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError('COBS không hợp lệ') from exc
        _require(isinstance(packet, (bytes, bytearray)) and 10 <= len(packet) <= 64, 'Sai độ dài raw')
        raw = packet[:-2]
        _require(crc16_ccitt_false(raw) == int.from_bytes(packet[-2:], 'little'), 'CRC không khớp')
        version, kind, cid, sequence = _ENVELOPE.unpack_from(raw)
        _require(version == VERSION, 'Chỉ nhận giao thức chẩn đoán v2')
        _require(kind in _SPECS, 'Loại frame không biết')
        _require(sequence == index and cid != 0, 'Sequence hoặc capture_id không hợp lệ')
        layout, names = _SPECS[kind]
        _require(len(raw) == _ENVELOPE.size + layout.size, 'Sai độ dài payload')
        _require(kind >= previous_kind, 'Sai thứ tự các loại bản ghi')
        previous_kind = kind
        if index == 0:
            _require(kind == HEADER, 'Frame đầu phải là HEADER')
            result['capture_id'] = cid
        _require(cid == result['capture_id'], 'Xen kẽ capture_id')
        record = dict(zip(names, layout.unpack_from(raw, _ENVELOPE.size)))
        if kind == HEADER:
            _require(index == 0, 'HEADER bị lặp')
            result['header'] = record
        elif kind == END:
            _require(index == len(frames) - 1, 'END phải là frame cuối')
            result['end'] = record
        else:
            key, capacity = destinations[kind]
            _require(len(result[key]) < capacity, 'Bản ghi vượt dung lượng cố định')
            result[key].append(record)
    _require(result['end'] is not None, 'Thiếu footer END')
    _validate_capture(result)
    return result
