'''Ghép kênh trace v2 và VehicleCore v1; không mở cổng hoặc cấp quyền chuyển động.'''
from __future__ import annotations

from collections import deque
import struct

from autopark.transport.protocol import cobs_decode, crc16_ccitt_false, frame_from_raw
from autopark.transport.diagnostic_recorder import _SPECS

_ZERO = bytes(1)
_HEADER = struct.Struct('<BBIH')
_ACK = struct.Struct('<BBBBII')
_DATA_SIZES = {kind: layout.size for kind, (layout, _) in _SPECS.items()}
_MAX_ENCODED, _MAX_QUEUE, _READ_LIMIT = 80, 128, 4096

def _integer(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{name} phải là số nguyên trong [{low}, {high}]')

def encode_request(session_id, sequence, op, argument=0) -> bytes:
    '''Mã hóa yêu cầu chặt; START phải ghi đúng 4000 ms, không tự sửa đối số.'''
    _integer(session_id, 1, 0xFFFFFFFF, 'session_id')
    _integer(sequence, 0, 0xFFFF, 'sequence')
    _integer(op, 1, 5, 'op')
    _integer(argument, 0, 0xFFFFFFFF, 'argument')
    if (op == 1 and argument != 4000) or (op in (2, 4, 5) and argument != 0):
        raise ValueError('Đối số không phù hợp thao tác trace')
    return frame_from_raw(_HEADER.pack(2, 0xB0, session_id, sequence)
                          + struct.pack('<BI', op, argument))

def _raw(frame):
    if not isinstance(frame, bytes) or not 2 <= len(frame) <= _MAX_ENCODED + 1:
        raise ValueError('Khung phải là bytes với độ dài hợp lệ')
    if not frame.endswith(_ZERO) or 0 in frame[:-1]:
        raise ValueError('Cần đúng một khung có delimiter cuối')
    packet = cobs_decode(frame[:-1])
    if len(packet) < _HEADER.size + 2:
        raise ValueError('Thiếu envelope hoặc CRC')
    raw = packet[:-2]
    if crc16_ccitt_false(raw) != int.from_bytes(packet[-2:], 'little'):
        raise ValueError('CRC trace không khớp')
    return raw

def decode_ack(frame: bytes) -> dict:
    '''Kiểm framing, CRC, độ dài và miền trường ACK; không tự xử lý phiên hay replay.'''
    raw = _raw(frame)
    if len(raw) != _HEADER.size + _ACK.size:
        raise ValueError('Sai độ dài ACK trace')
    version, kind, sid, sequence = _HEADER.unpack_from(raw)
    op, result, phase, reserved, capture_id, frame_count = _ACK.unpack_from(raw, _HEADER.size)
    if version != 2 or kind != 0xB1 or not sid:
        raise ValueError('Sai phiên bản, loại hoặc session ACK trace')
    if op not in range(1, 6) or result not in range(6) or phase not in range(3) or reserved:
        raise ValueError('Trường ACK trace ngoài miền hoặc reserved khác zero')
    return dict(session_id=sid, sequence=sequence, op=op, result=result, phase=phase,
                capture_id=capture_id, frame_count=frame_count)

class TraceTransport:
    '''Bọc cổng có sẵn; mỗi lần bơm chỉ đọc tối đa 4096 byte hiện có.

    Giữ nguyên cả khung v1 lỗi có giới hạn để parser v1 tự kiểm. Khung chưa nhận
    diện được phiên bản cũng đi tới parser đó. Queue trace giữ tối đa 128 khung;
    đầy thì bỏ khung mới và tăng diagnostic_errors, không ghi đè khung cũ. Bên
    gọi phải coi bộ đếm tăng là capture thất bại, không tự thử lại. Không lọc
    ACK lặp: việc kiểm phiên/sequence thuộc bên quản lý yêu cầu và decode_capture.
    '''
    def __init__(self, source, owns_source=True):
        self.source, self.owns_source = source, owns_source
        # Application sở hữu tệp; adapter chuyển nguyên byte trước khi kiểm/lọc.
        self.record_received = None
        self.diagnostic_errors = 0
        self._vehicle, self._partial = bytearray(), bytearray()
        self._diagnostics = deque()
        self._overflow = self._closed = False

    def _open(self):
        if self._closed:
            raise ValueError('TraceTransport đã đóng')

    def _dispatch(self, encoded):
        frame = encoded + _ZERO
        try:
            packet = cobs_decode(encoded)
        except ValueError:
            self._vehicle.extend(frame)
            return
        if not packet or packet[0] != 2:
            self._vehicle.extend(frame)
            return
        try:
            raw = _raw(frame)
            _, kind, identifier, _ = _HEADER.unpack_from(raw)
            if kind == 0xB1:
                decode_ack(frame)
            elif (kind not in _DATA_SIZES or not identifier
                  or len(raw) != _HEADER.size + _DATA_SIZES[kind]):
                raise ValueError('Khung dữ liệu trace không hợp lệ')
        except (ValueError, struct.error):
            self.diagnostic_errors += 1
            return
        if len(self._diagnostics) == _MAX_QUEUE:
            self.diagnostic_errors += 1
        else:
            self._diagnostics.append(frame)

    def _pump(self):
        # Chặn tích lũy v1 vô hạn khi bên gọi chỉ lấy trace mà không đọc telemetry.
        if self._closed or len(self._vehicle) >= _READ_LIMIT:
            return
        available = min(_READ_LIMIT, max(0, int(self.source.in_waiting)))
        if not available:
            return
        chunk = self.source.read(available)
        if self.record_received is not None:
            self.record_received(chunk)
        for byte in chunk:
            if byte == 0:
                if self._overflow:
                    self.diagnostic_errors += 1
                elif self._partial:
                    self._dispatch(bytes(self._partial))
                else:
                    self._vehicle.extend(_ZERO)
                self._partial.clear()
                self._overflow = False
            elif not self._overflow:
                if len(self._partial) == _MAX_ENCODED:
                    self._partial.clear()
                    self._overflow = True
                else:
                    self._partial.append(byte)

    @property
    def in_waiting(self):
        return 0 if self._closed else len(self._vehicle) + max(0, int(self.source.in_waiting))

    def read(self, n=1):
        '''Trả tối đa n byte v1 sẵn có; không chờ đủ khung hay đủ n byte.'''
        self._open()
        _integer(n, 0, 0x7FFFFFFF, 'n')
        if not n:
            return b''
        self._pump()
        result = bytes(self._vehicle[:n])
        del self._vehicle[:n]
        return result

    def write(self, data):
        self._open()
        return self.source.write(data)

    def take_diagnostics(self) -> list[bytes]:
        '''Bơm một lượt rồi lấy hết khung trace đã hoàn tất, gồm cả delimiter.'''
        self._pump()
        frames = list(self._diagnostics)
        self._diagnostics.clear()
        return frames

    def reset_input_buffer(self):
        '''Chỉ reset khi được gọi rõ ràng; giữ bộ đếm lỗi để không xóa bằng chứng.'''
        self._open()
        self.source.reset_input_buffer()
        self._vehicle.clear()
        self._partial.clear()
        self._diagnostics.clear()
        self._overflow = False

    def close(self):
        if not self._closed:
            self._closed = True
            if self.owns_source:
                self.source.close()
