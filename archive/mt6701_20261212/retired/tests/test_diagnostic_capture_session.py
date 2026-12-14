"""Phiên thu giả: không mở serial, SSH, Pi hoặc phát lệnh điều khiển xe."""
import struct

import pytest

from autopark.application.diagnostic_recorder import collect_capture, collect_neutral_power_check
from autopark.transport.protocol import cobs_encode, crc16_ccitt_false


def dump_bytes():
    # Dump rỗng hợp lệ về cấu trúc; analyzer phải báo thiếu khả năng quan sát.
    frames = []
    for sequence, kind, payload in (
        (0, 0xA0, struct.pack('<IQIibbBB', 3, 1000000, 100000, 220980, 1, 1, 3, 1)),
        (1, 0xA5, struct.pack('<9IBI', 100000, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0)),
    ):
        raw = struct.pack('<BBIH', 2, kind, 1, sequence)+payload
        frames.append(cobs_encode(raw+struct.pack('<H', crc16_ccitt_false(raw)))+b'\x00')
    return b''.join(frames)


class Clock:
    def __init__(self): self.t = 0.
    def now(self): return self.t
    def sleep(self, dt): self.t += dt


class Port:
    def __init__(self, dump=None, ready=True, idle=True):
        self.buffer = bytearray()
        self.pending = bytearray()
        self.commands = []
        self.closed = False
        self.dump = dump_bytes() if dump is None else dump
        self.ready, self.idle = ready, idle
        self.writes = 0

    def write(self, chunk):
        self.writes += 1
        if self.writes % 4 == 0: return 0
        chunk = chunk[:2]
        self.pending.extend(chunk)
        if b'\n' in self.pending:
            command, _, rest = self.pending.partition(b'\n')
            self.pending = bytearray(rest)
            self.commands.append(bytes(command))
            if command == b'HELLO':
                prefix = b'APDIAG1 READY neutral_only=1' if self.ready else b'OTHER READY'
                phase = b'IDLE' if self.idle else b'FROZEN'
                self.buffer.extend(prefix+b' phase='+phase+b' capture=0\n')
            elif command == b'STATUS':
                self.buffer.extend(b'APDIAG1 STATUS neutral_only=1 phase=FROZEN capture=1\n')
            elif command == b'DUMP': self.buffer.extend(self.dump)
        return len(chunk)

    def read(self, size):
        n = min(size, 13, len(self.buffer))
        result = bytes(self.buffer[:n])
        del self.buffer[:n]
        return result

    def close(self): self.closed = True


def collect(port, path, clock=None):
    clock = clock or Clock()
    return collect_capture(lambda: port, path, duration_ms=100, esc_off_confirmed=True,
                           clock=clock.now, sleep=clock.sleep)


def test_partial_writes_capture_without_control_commands(tmp_path):
    p = Port()
    target = tmp_path/'capture.bin'
    result = collect(p, target)
    assert p.commands == [b'HELLO', b'CAPTURE 100', b'STATUS', b'DUMP']
    assert p.closed and target.read_bytes() == dump_bytes()
    assert result['capture_complete'] and not result['data_quality_ok']
    assert result['motion_verified'] is False


def test_rom_prelude_is_preserved_before_fresh_handshake(tmp_path):
    p = Port()
    prelude = b'ESP-ROM:esp32s3-20210327\r\nBuild:Mar 27 2021\r\nentry 0x403c98d0\r\n'
    p.buffer.extend(prelude)
    target = tmp_path/'capture.bin'
    result = collect(p, target)
    assert target.with_name('capture.bin.startup.bin').read_bytes() == prelude
    assert target.read_bytes() == dump_bytes()
    assert p.commands == [b'HELLO', b'CAPTURE 100', b'STATUS', b'DUMP']
    assert result['capture_complete'] and p.closed


@pytest.mark.parametrize('ready,idle', [(False, True), (True, False)])
def test_wrong_firmware_or_existing_capture_never_starts(tmp_path, ready, idle):
    p = Port(ready=ready, idle=idle)
    with pytest.raises(ValueError): collect(p, tmp_path/'capture.bin')
    assert p.commands == [b'HELLO'] and p.closed


def test_missing_footer_retains_bytes_and_closes(tmp_path):
    p = Port(dump=dump_bytes()[:-12])
    path = tmp_path/'partial.bin'
    with pytest.raises(TimeoutError): collect(p, path)
    assert path.read_bytes() == p.dump and p.closed
    assert b'CLEAR' not in p.commands and b'ARM' not in p.commands


def test_corrupt_footer_kept_as_failure(tmp_path):
    raw = bytearray(dump_bytes())
    raw[-3] ^= 1
    p = Port(dump=bytes(raw))
    path = tmp_path/'bad.bin'
    with pytest.raises(ValueError): collect(p, path)
    assert path.read_bytes() == bytes(raw) and p.closed


def test_requires_esc_off_before_open(tmp_path):
    opened = []
    with pytest.raises(ValueError):
        collect_capture(lambda: opened.append(1), tmp_path/'capture.bin')
    assert not opened and not (tmp_path/'capture.bin').exists()


def test_existing_file_never_overwritten_or_port_opened(tmp_path):
    target = tmp_path/'existing.bin'
    target.write_bytes(b'old evidence')
    opened = []
    with pytest.raises(FileExistsError):
        collect_capture(lambda: opened.append(1), target, esc_off_confirmed=True)
    assert not opened and target.read_bytes() == b'old evidence'


@pytest.mark.parametrize('duration', [True, 0, 99, 4001, float('nan')])
def test_bad_duration_does_not_open(tmp_path, duration):
    opened = []
    with pytest.raises(ValueError):
        collect_capture(lambda: opened.append(1), tmp_path/'capture.bin',
                        duration_ms=duration, esc_off_confirmed=True)
    assert not opened


@pytest.mark.parametrize('missing', ['esc_on_confirmed','wheels_raised_confirmed','operator_present_confirmed'])
def test_neutral_power_check_requires_all_current_confirmations(tmp_path, missing):
    flags=dict(esc_on_confirmed=True,wheels_raised_confirmed=True,operator_present_confirmed=True)
    flags[missing]=False
    opened=[]
    with pytest.raises(ValueError):
        collect_neutral_power_check(lambda: opened.append(1),tmp_path/'power.bin',expected_boot_id=3,**flags)
    assert not opened


def test_neutral_power_check_never_sends_drive_and_rejects_reset(tmp_path):
    from autopark.transport.diagnostic_recorder import decode_capture, encode_frame
    data=dump_bytes()
    # Giữ payload độc lập từ fixture, chỉ đổi thời lượng kế hoạch thành 4 s.
    from autopark.transport.protocol import cobs_decode
    frames=[cobs_decode(f) for f in data.split(b'\x00') if f]
    header=bytearray(frames[0][8:-2]);struct.pack_into('<I',header,12,4000000)
    end=bytearray(frames[1][8:-2]);struct.pack_into('<I',end,0,4000000)
    data=encode_frame(0xA0,1,0,bytes(header))+encode_frame(0xA5,1,1,bytes(end))
    assert decode_capture(data)['header']['boot_id']==3
    flags=dict(esc_on_confirmed=True,wheels_raised_confirmed=True,operator_present_confirmed=True)
    for expected in (3,4):
        p=Port(dump=data);clock=Clock();target=tmp_path/f'power{expected}.bin'
        if expected==3:
            result=collect_neutral_power_check(lambda:p,target,expected_boot_id=expected,
                clock=clock.now,sleep=clock.sleep,**flags)
            assert result['capture_complete'] and not result['motion_verified']
        else:
            with pytest.raises(ValueError,match='reset'):
                collect_neutral_power_check(lambda:p,target,expected_boot_id=expected,
                    clock=clock.now,sleep=clock.sleep,**flags)
        assert p.commands==[b'HELLO',b'CAPTURE 4000',b'STATUS',b'DUMP']
        assert target.read_bytes()==data and p.closed
