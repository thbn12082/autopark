"""Gói C1 nguyên vẹn và việc ưu tiên vòng quét giữa các mảnh ảnh."""
import io
import math

import pytest

from autopark.rig import remote_view_link as link, remote_view_sender as sender


def test_codec_and_benchmark():
    angles = tuple(math.radians((i - 500) * 22 / 64.) for i in range(1000))
    ranges = (1.2345, sender.math.nan) * 500
    for binary in (False, True):
        start = sender.time.perf_counter()
        for _ in range(200):
            data = sender.encode_scan(angles, ranges, binary)
        elapsed = sender.time.perf_counter() - start
        print("Nhị phân" if binary else "JSON", len(data), "byte", elapsed * 5000, "µs/vòng")
        scan = link._decode_scan(data, 1.0)
        assert scan.angles_rad == pytest.approx(angles, abs=1e-14)
        assert scan.ranges_m[::2] == ranges[::2]
        assert all(map(sender.math.isnan, scan.ranges_m[1::2]))
        if not binary:
            original = len(data)
    assert data.startswith(b"C1Q1") and len(data) == 4008 < original
    for bad in (data[:-1], data + b"x", b"C1Q1", data[:8] + b"\x00\x80" + data[10:], b'{"angles_rad":[1],"ranges_m":[]}'):
        try:
            link._decode_scan(bad, 1.0)
        except ValueError:
            continue
        raise AssertionError("Đã nhận vòng quét sai độ dài")


def test_priority(monkeypatch):
    monkeypatch.setattr(sender, "BINARY_C1", True)
    state = sender.Latest(("camera", "lidar"))
    state.active = True
    state.offer("lidar", 2, b"c1")
    events = []

    class Sink:
        def emit(self, kind, payload, **meta):
            events.append((kind, len(payload)))

    counts = dict.fromkeys(state.units, 0)
    sender.send_sensor(Sink(), ("camera", (1, 1, bytes(40000))), counts, state)
    assert events == [("camera", 32768), ("lidar", 2), ("camera", 7232)]
    assert counts == {"camera": 1, "lidar": 1}


def test_fragmented_image_preserves_timestamp_and_scan_order(monkeypatch):
    import json
    from types import SimpleNamespace

    from tests.test_remote_lidar_recording import packet
    head = link._MAGIC + packet("start", {})
    def frame(kind, data, **kw):
        return json.dumps(dict(kind=kind, nbytes=len(data), **kw)).encode() + b"\n" + data
    first = frame("camera", b"abc", seq=1, t_ns=5, tx_ns=7, more=True)
    second = frame("camera", b"xyz", seq=1, t_ns=5, tx_ns=7)
    data = sender.encode_scan([0.], [1.], True)
    scan = frame("lidar", data, seq=1, t_ns=6, tx_ns=8)
    stream = link.RemoteSensorLink("demo", camera_count=1)
    calls = []
    stream._odometry = SimpleNamespace()
    monkeypatch.setattr(stream, "_odometry_step", lambda *_: (None, 0))
    monkeypatch.setattr(stream, "_publish_fsd", lambda _, epoch, t, tx: calls.append((t, tx)))
    monkeypatch.setattr(link, "_decode_frame", lambda payload: calls.append(payload))
    with pytest.raises(ValueError, match="đóng trước"):
        stream._read(io.BytesIO(head+first+scan+second))
    assert calls == [(6, 8), b"abcxyz"]
    for bad in [packet("end", {}), frame("camera", b"x", seq=2, t_ns=5, tx_ns=7)]:
        with pytest.raises(ValueError, match="JPEG"):
            stream._read(io.BytesIO(head+first+bad))


def test_non_native_values_remain_lossless():
    data = sender.encode_scan((.1234567,), (.123456,), True)
    assert data.startswith(b"{")
    assert link._decode_scan(data, 1.).ranges_m == (.123456,)


def test_read_only_motor_flag(monkeypatch):
    from autopark.lidar.rplidar_c1 import RplidarC1Source, ProtocolError
    from autopark.lidar.rplidar_protocol import request
    reader = RplidarC1Source(None)
    responses = iter([bytes(4), (5).to_bytes(4, 'little'), b"x"])

    def query(packet, expected_type, timeout_s):
        assert packet == request(0xff, bytes(4)) and expected_type == 0xff
        try:
            return next(responses)
        except StopIteration:
            raise ProtocolError("không phản hồi")

    monkeypatch.setattr(reader, "_query", query)
    assert reader.motor_pwm_support() is False
    assert reader.motor_pwm_support() is True
    assert reader.motor_pwm_support() is None
    assert reader.motor_pwm_support() is None
    reader.started = True
    with pytest.raises(RuntimeError):
        reader.motor_pwm_support()
