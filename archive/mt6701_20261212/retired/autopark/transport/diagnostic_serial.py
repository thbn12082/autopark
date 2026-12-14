"""Adapter serial cho bộ ghi; không mở thiết bị khi import và không phát lệnh reset."""


def open_diagnostic_serial(device):
    import serial
    port = serial.Serial(port=None, baudrate=115200, timeout=.05, write_timeout=.5)
    # Đặt trước open, không bật rồi tắt DTR/RTS như trình nạp ESP32.
    port.dtr = False
    port.rts = False
    port.port = device
    try:
        port.open()
    except BaseException:
        port.close()
        raise
    return port
