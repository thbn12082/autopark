"""Physical ESP32 wire channels -> canonical front/rear/left/right samples.

Raw protocol decoding and simulation keep their original channel order. Real
device factories load this mapping once per connection, before opening a port.
"""
import json
from pathlib import Path

IDENTITY_ORDER = (0, 1, 2, 3)
LOGICAL_KEYS = ('tof_front', 'tof_rear', 'tof_left', 'tof_right')
CHANNELS_PATH = Path(__file__).resolve().parents[2] / 'configs/tof_channels.json'
WIRE_XSHUT = (21, 2, 18, None)


def validate_channel_order(order):
    if (not isinstance(order, (list, tuple)) or len(order) != 4
            or any(type(i) is not int for i in order) or sorted(order) != list(IDENTITY_ORDER)):
        raise ValueError('Bảng ToF phải gán đủ bốn kênh 0..3, không trùng hoặc thiếu')
    return tuple(order)


def load_channel_order(path=CHANNELS_PATH):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or type(data.get('schema_version')) is not int or data['schema_version'] != 1:
        raise ValueError('Phiên bản bảng gán kênh ToF không hợp lệ')
    if data.get('logical_order') != list(LOGICAL_KEYS):
        raise ValueError('Thứ tự logic ToF phải là trước, giữa đuôi, góc trái, góc phải')
    return validate_channel_order(data.get('logical_to_wire'))


def channel_order_for_port(port):
    # Socket ports are virtual/QEMU boards whose synthetic inputs are already canonical.
    return IDENTITY_ORDER if str(port).lower().startswith('socket://') else load_channel_order()


def pin_description(key):
    wire = load_channel_order()[LOGICAL_KEYS.index(key)]
    pin = WIRE_XSHUT[wire]
    return f"XSHUT {'3V3' if pin is None else 'GPIO' + str(pin)} · I²C 0x{0x30 + wire:02X}"
