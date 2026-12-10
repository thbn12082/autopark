"""Dropped V4L2 frames never count as fresh camera data or valid JPEGs."""
import io
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from autopark.rig import remote_view_sender as sender


def part(payload, length=None, content_type=b'image/jpeg'):
    size=str(len(payload)).encode() if length is None else length
    return b'--ffmpeg\r\nContent-type: '+content_type+b'\r\nContent-length: '+size+b'\r\n\r\n'+payload+b'\r\n'


def test_empty_frame_between_images_preserves_framing():
    data=part(b'one')+part(b'')+part(b'two')
    assert list(sender.mjpeg_packets(io.BytesIO(data))) == [b'one',b'',b'two']


@pytest.mark.parametrize('length',[b'',b'-1',b'NaN',b'abc',str(sender.PAYLOAD_LIMIT+1).encode()])
def test_missing_invalid_or_oversize_length_is_still_rejected(length):
    with pytest.raises(ValueError,match='content type or length'):
        list(sender.mjpeg_packets(io.BytesIO(part(b'',length))))


def test_empty_wrong_content_type_is_not_a_dropped_jpeg():
    with pytest.raises(ValueError):list(sender.mjpeg_packets(io.BytesIO(part(b'',content_type=b'text/plain'))))


def test_truncated_nonempty_frame_still_fails():
    with pytest.raises(EOFError):list(sender.mjpeg_packets(io.BytesIO(part(b'abc',b'100'))))


@pytest.mark.parametrize('payloads',[[b'',b'good',b''],[b'',b'',b'']])
def test_worker_never_publishes_empty_frame_or_refreshes_its_age(monkeypatch,payloads):
    state=sender.Latest(('camera_1',));state.active=True
    pipe=io.BytesIO(b''.join(part(p) for p in payloads))
    child=SimpleNamespace(stdout=pipe,poll=lambda:0,wait=Mock(),terminate=Mock(),kill=Mock())
    monkeypatch.setattr(sender.subprocess,'Popen',lambda *a,**kw:child)
    with pytest.raises(RuntimeError,match='stopped delivering'):
        sender.camera_worker(state,'camera_1','unused',30)
    assert state.published['camera_1']==sum(bool(p) for p in payloads)
    assert ('camera_1' in state.last)==any(payloads)
    assert state.camera_input['camera_1']['empty']==payloads.count(b'')
    assert pipe.closed
    if any(payloads):assert state.slots['camera_1'][2]==b'good'
