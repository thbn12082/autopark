"""Phiên thu chẩn đoán trung tính; mặc định CLI chỉ phân tích tệp ngoại tuyến."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

from autopark.transport.protocol import cobs_decode
from autopark.transport.diagnostic_recorder import decode_capture
from autopark.evaluation.diagnostic_recorder import analyze_capture


def collect_capture(port_factory, destination, *, duration_ms=4000, esc_off_confirmed=False,
                    clock=time.monotonic, sleep=time.sleep):
    """Sở hữu một phiên cổng; giữ tệp thô kể cả lỗi, không CLEAR/ARM/reset hoặc tự thử lại."""
    if esc_off_confirmed is not True:
        raise ValueError('Cần xác nhận ESC tắt trước khi thu bản chẩn đoán trung tính')
    return _collect_capture(port_factory, destination, duration_ms=duration_ms, clock=clock, sleep=sleep)


def collect_neutral_power_check(port_factory, destination, *, expected_boot_id,
                                esc_on_confirmed=False, wheels_raised_confirmed=False,
                                operator_present_confirmed=False,
                                clock=time.monotonic, sleep=time.sleep):
    """Chỉ quan sát bản khóa trung tính sau xác nhận nguồn/người vận hành; không ARM."""
    if not all(value is True for value in (esc_on_confirmed, wheels_raised_confirmed, operator_present_confirmed)):
        raise ValueError('Kiểm nguồn ở trung tính cần xác nhận ESC bật, bánh kê cao và người ở cạnh')
    if type(expected_boot_id) is not int or not 0 < expected_boot_id <= 0xFFFFFFFF:
        raise ValueError('Cần boot ID của phiên trung tính đã kiểm trước khi bật ESC')
    return _collect_capture(port_factory, destination, duration_ms=4000, clock=clock,
                            sleep=sleep, expected_boot_id=expected_boot_id)


def _collect_capture(port_factory, destination, *, duration_ms, clock, sleep, expected_boot_id=None):
    """Luồng thu chung; chỉ hai cửa vào có kiểm trạng thái nguồn gọi hàm này."""
    if type(duration_ms) is not int or not 100 <= duration_ms <= 4000:
        raise ValueError('Thời gian ghi phải trong 100..4000 ms')
    destination = Path(destination)
    # Tạo độc quyền trước khi mở thiết bị; không ghi đè lần đo trước.
    startup_path = destination.with_name(destination.name + '.startup.bin')
    with destination.open('xb') as output, startup_path.open('xb') as startup:
        port = port_factory()
        try:
            # USB có thể còn dòng ROM sau nạp/reset. Giữ toàn bộ phần mở đầu,
            # chờ tối thiểu 0,5 s và một quãng yên trước HELLO mới; không xóa buffer.
            begin = clock()
            quiet_until = begin + .05
            startup_size = 0
            while True:
                data = port.read(4096)
                if data:
                    startup.write(data)
                    startup_size += len(data)
                    quiet_until = clock() + .05
                    if startup_size > 16384:
                        raise ValueError('Phần mở đầu USB quá dài; đã lưu để điều tra')
                now = clock()
                if now >= begin + .5 and now >= quiet_until:
                    break
                if now >= begin + 2:
                    raise TimeoutError('USB chưa yên sau khởi động; không bắt đầu ghi')
                if not data:
                    sleep(.005)
            startup.flush()

            def write_all(command):
                deadline = clock() + 2
                offset = 0
                while offset < len(command):
                    if clock() >= deadline:
                        raise TimeoutError('Không gửi hết yêu cầu chẩn đoán')
                    n = port.write(command[offset:])
                    if type(n) is not int or not 0 <= n <= len(command)-offset:
                        raise ValueError('Cổng trả số byte ghi không hợp lệ')
                    offset += n
                    if not n:
                        sleep(.005)

            def line():
                result = bytearray()
                deadline = clock() + 3
                while clock() < deadline:
                    chunk = port.read(1)
                    if chunk:
                        result.extend(chunk)
                        if len(result) > 191:
                            raise ValueError('Lời chào quá dài hoặc sai firmware')
                        if chunk == b'\n':
                            return result.decode('ascii').strip()
                    else:
                        sleep(.005)
                raise TimeoutError('Không nhận được trạng thái bộ ghi')

            def fields(text, kind):
                prefix = f'APDIAG1 {kind} '
                if not text.startswith(prefix):
                    raise ValueError('Firmware không phải bộ ghi chẩn đoán trung tính: '+text)
                pairs = text[len(prefix):].split()
                data = dict(item.split('=', 1) for item in pairs)
                if len(data) != len(pairs) or data.get('neutral_only') != '1':
                    raise ValueError('Lời chào không xác nhận khóa trung tính')
                return data

            write_all(b'HELLO\n')
            ready = fields(line(), 'READY')
            if ready.get('phase') != 'IDLE':
                raise ValueError('Bộ ghi còn dữ liệu cũ hoặc đang thu; không tự xóa')
            write_all(f'CAPTURE {duration_ms}\n'.encode('ascii'))
            deadline = clock() + duration_ms/1000 + .25
            while clock() < deadline:
                sleep(min(.02, deadline-clock()))
            write_all(b'STATUS\n')
            status = fields(line(), 'STATUS')
            if status.get('phase') != 'FROZEN' or int(status.get('capture', '0')) <= 0:
                raise ValueError('Lượt thu chưa đóng băng hợp lệ')
            write_all(b'DUMP\n')
            data = bytearray()
            frame = bytearray()
            finished = False
            deadline = clock() + 30
            while clock() < deadline and not finished:
                chunk = port.read(4096)
                if not chunk:
                    sleep(.005)
                    continue
                output.write(chunk)
                data.extend(chunk)
                if len(data) > 425000:
                    raise ValueError('Dump vượt giới hạn bộ đệm đã khai báo')
                for i, value in enumerate(chunk):
                    if value:
                        frame.append(value)
                        if len(frame) > 80:
                            raise ValueError('Khung dump quá dài')
                    elif frame:
                        raw = cobs_decode(bytes(frame))
                        frame.clear()
                        if len(raw) >= 2 and raw[0:2] == bytes((2, 0xA5)):
                            if i != len(chunk)-1:
                                raise ValueError('Có dữ liệu thừa sau footer')
                            finished = True
                # CRC, sequence và footer được xác minh đầy đủ bởi decoder bên dưới.
            output.flush()
            if not finished:
                raise TimeoutError('Dump thiếu footer; tệp thô được giữ để điều tra')
            capture = decode_capture(bytes(data))
            if capture['capture_id'] != int(status['capture']):
                raise ValueError('Dump không thuộc lượt vừa ghi')
            if capture['header']['duration_us'] != duration_ms*1000:
                raise ValueError('Thời lượng dump khác yêu cầu')
            if expected_boot_id is not None and capture['header']['boot_id'] != expected_boot_id:
                raise ValueError('ESP32 đã reset giữa kiểm trung tính và bật nguồn; giữ log để điều tra')
            return analyze_capture(capture)
        finally:
            port.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    offline = commands.add_parser('analyze', help='Chỉ đọc tệp, không mở thiết bị')
    offline.add_argument('input', type=Path)
    live = commands.add_parser('capture', help='Ghi trung tính sau khi xác nhận ESC tắt')
    live.add_argument('output', type=Path)
    live.add_argument('--port', required=True)
    live.add_argument('--duration-ms', type=int, default=4000)
    live.add_argument('--esc-off-confirmed', action='store_true')
    args = parser.parse_args(argv)
    if args.action == 'analyze':
        result = analyze_capture(decode_capture(args.input.read_bytes()))
    else:
        from autopark.transport.diagnostic_serial import open_diagnostic_serial
        result = collect_capture(lambda: open_diagnostic_serial(args.port), args.output,
                                 duration_ms=args.duration_ms,
                                 esc_off_confirmed=args.esc_off_confirmed)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['capture_complete'] and result['data_quality_ok'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
