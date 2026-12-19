"""Đối chiếu số lệnh và hạn DISARM qua gói thật trên cổng giả."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from autopark.application import fsd_control
from autopark.transport.firmware_model import MANUAL_DRIVE_113, FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback, ManualClock
from autopark.transport.protocol import Ack, Action, FrameParser, MsgType, Request, Result, State, encode_frame
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleIOError


@pytest.fixture
def channel():
    clock = ManualClock()
    fw = FirmwareModel(replace(MANUAL_DRIVE_113, boot_hold_ms=0))
    port = FirmwareSerialLoopback(fw, clock)
    io = SerialVehicleIO(port, clock=clock, telemetry_period_ms=20)
    io.connect()
    port.advance(40)
    io.poll(False)
    io.arm()
    port.advance(20)
    io.poll(False)
    assert io.latest().state == State.ARMED
    yield io, port
    io.close()


@pytest.mark.parametrize("case", ["normal", "stale", "timeout", "disconnect", "new_session", "fault", "decay"])
def test_worker_requires_feedback_after_disarm_ack(channel, monkeypatch, case):
    io, port = channel
    io.disarm(.2)
    receipt = io.disarm_report()
    # Lượt 12:04 ghi nhầm khung RUNNING tới ngay trước ACK làm trạng thái cuối.
    receipt.update(board_state="RUNNING", effort=.15, telemetry_t=receipt["ack_t"] - .002)
    result = dict(disarm_ack=True, disarm_evidence=receipt, board_state="RUNNING", esp32_via_pi=True)
    sent = len(port.written)
    read = io.disarm_report

    def report(seq):
        assert seq == receipt["ack_seq"]
        frame = read(seq)
        if case == "new_session":
            frame["session"] ^= 1
        if case == "stale":
            return dict(receipt, board_state="DISARMED", effort=0., fault=0)
        if "telemetry_t" in frame:
            if case == "fault":
                frame["fault"] = 1
            if case == "decay" and frame["telemetry_t"] - receipt["ack_t"] < .05:
                frame["effort"] = .01
        return frame

    def tick(seconds):
        port.advance(max(1, round(1000 * seconds)))
        if case == "timeout":
            port.rx.clear()
        if case == "disconnect":
            port.unplug()

    monkeypatch.setattr(fsd_control, "sleep", tick)
    monkeypatch.setattr(io, "disarm_report", report)
    loop = fsd_control.FsdControlLoop(SimpleNamespace(run_link=SimpleNamespace(io=io)))
    loop._capture(result, (), ())
    assert loop.result[0] is result
    assert io.now() <= receipt["deadline"] + .001
    assert len(port.written) == sent and result["disarm_ack"]
    assert result["neutral_confirmed"] == (case in ("normal", "decay"))
    if result["neutral_confirmed"]:
        sample = result["disarm_evidence"]
        assert sample["telemetry_t"] > receipt["ack_t"]
        assert sample["device_ms"] > receipt["baseline_ms"]
        assert result["board_state"] == "DISARMED" and sample["effort"] == 0
        assert io.take_new()
        if case == "decay":
            assert sample["telemetry_t"] - receipt["ack_t"] >= .05
    elif case == "fault":
        assert result["disarm_evidence"]["fault"]
    else:
        assert result["board_state"] is None


def test_frozen_io_clock_still_releases_worker(channel, monkeypatch):
    io, port = channel
    io.disarm(.2)
    receipt = io.disarm_report()
    sent = len(port.written)
    result = dict(disarm_ack=True, disarm_evidence=receipt)
    # Đồng hồ cổng giả đứng hẳn, đồng hồ luồng điều khiển vẫn chạy.
    wall = ManualClock()
    monkeypatch.setattr(fsd_control, "perf_counter", wall)
    monkeypatch.setattr(fsd_control, "sleep", lambda dt: wall.advance_ms(max(1, round(dt*1000))))
    fsd_control._confirm_neutral(io, result)
    assert .199 <= wall() <= .201 and len(port.written) == sent
    assert not result["neutral_confirmed"] and result["board_state"] is None


def test_missing_ack_never_confirms_neutral(channel):
    io, port = channel
    io.disarm(.2)
    port.advance(40)
    io.poll(False)
    stale = io.disarm_report()
    assert stale["board_state"] == "DISARMED"
    sent, now = len(port.written), io.now()
    result = dict(disarm_ack=False, disarm_evidence=stale)
    fsd_control._confirm_neutral(io, result)
    assert not result["neutral_confirmed"] and not result["disarm_ack"]
    assert len(port.written) == sent and io.now() == now


def test_receipt_and_newer_board_state(channel):
    io, port = channel
    io.disarm(.2)
    before = io.disarm_report()
    assert before['ack'] and before['ack_seq'] == before['sequences'][0]
    assert before['ack_state'] == State.DISARMED
    assert 'board_state' not in before
    port.advance(40)
    io.poll(False)
    after = io.disarm_report()
    assert after['board_state'] == 'DISARMED' and after['device_ms'] > before['baseline_ms']
    assert not after['effort'] and not after['fault']
    io.arm()
    assert not io.disarm_report()


@pytest.mark.parametrize('bad', ['missing', 'foreign', 'command', 'wrongseq'])
def test_lost_first_ack_one_disarm_retry_only(channel, monkeypatch, bad):
    io, port = channel
    sent, write = [], port.write

    def filter_ack(data):
        req, = FrameParser().feed(data)
        assert isinstance(req, Request) and req.action == Action.DISARM
        sent.append(req.sequence)
        n = write(data)
        if len(sent) == 1:
            ack, = FrameParser().feed(bytes(port.rx))
            assert isinstance(ack, Ack)
            port.rx.clear()
            if bad != 'missing':
                changes = dict(foreign=dict(session_id=req.session_id ^ 1), command=dict(acked_type=MsgType.COMMAND),
                               wrongseq=dict(acked_sequence=(req.sequence+31) % 65536))
                port.rx.extend(encode_frame(replace(ack, **changes[bad])))
        return n

    monkeypatch.setattr(port, 'write', filter_ack)
    start = io.now()
    io.disarm(.2)
    report = io.disarm_report()
    assert report['sequences'] == sent and len(set(sent)) == 2 and report['ack_seq'] == sent[1]
    assert .099 <= io.now() - start <= .2
    assert report['ack'] and not io._waiting and not io._acks and not io._req_sent


def test_late_ack_never_counts_as_success(channel, monkeypatch):
    io, port = channel
    sent = []
    def no_reply(data):
        req, = FrameParser().feed(data)
        sent.append(req.sequence)
        return len(data)
    monkeypatch.setattr(port, "write", no_reply)
    t = io.now()
    io.rearm_required = True
    with pytest.raises(VehicleIOError, match="DISARM"):
        io.disarm(.2)
    assert len(sent) == 2 and io.now() - t <= .211
    port.advance(20)
    io.poll(False)
    io._on_message(Ack(io.session_id, (io._last_dev_seq+1) % 65536, MsgType.REQUEST,
                       sent[0], Result.OK, State.DISARMED, 0), io.now())
    r = io.disarm_report()
    assert not r["ack"] and r["late_result"] == Result.OK and io.rearm_required
    assert r['board_state'] == 'ARMED'
    assert not io._waiting and not io._req_sent and not io._acks
    assert 'DISARM_ACK_LATE' in {e.code for e in io.events()}


def test_write_failure_does_not_leave_waiter(channel):
    io, port = channel
    port.unplug()
    with pytest.raises(VehicleIOError):
        io.disarm(.2)
    assert not io._waiting and not io._req_sent and not io._acks
    assert not io.disarm_report()['ack']


def test_ssh_bridge_accepts_stop_while_output_blocked():
    """Khi đường trả dữ liệu SSH đầy, vẫn nhận STOP và giữ thứ tự byte."""
    from unittest.mock import Mock
    from autopark.transport.ssh_serial import BRIDGE_SOURCE

    device = Mock(in_waiting=3)
    device.fileno.return_value = 4
    device.read.return_value = b'abc'
    device.write.return_value = 4
    chunks = iter([b'STOP', b''])
    events = iter([([4], [], []), ([0], [], []), ([], [1], []), ([], [1], []), ([0], [], [])])
    output = []
    def send(fd, data):
        output.append(bytes(data))
        if len(output) == 1:
            raise BlockingIOError
        device.write.assert_called_once_with(b'STOP')
        return 1 if len(output) == 2 else len(data)
    def poll(readers, writers, errors, timeout):
        ready, writable, _ = next(events)
        assert 0 in readers
        assert not writable or writers == [1]
        return ready, writable, []
    fake = dict(serial=SimpleNamespace(Serial=lambda *a, **kw: device, SerialException=OSError),
                os=SimpleNamespace(write=send, set_blocking=Mock(), read=lambda *_: next(chunks)),
                select=SimpleNamespace(select=poll), fcntl=SimpleNamespace(ioctl=Mock()),
                termios=SimpleNamespace(TIOCEXCL=0), time=SimpleNamespace(monotonic=lambda: 0.))
    env = dict(fake, find_port=lambda: 'mock', say=Mock(),
               __builtins__={**vars(__import__('builtins')), '__import__': lambda name, *args: fake[name]})
    src = BRIDGE_SOURCE[BRIDGE_SOURCE.index("def main():"):BRIDGE_SOURCE.index("sys.exit(main())")]
    exec(compile(src, "bridge-test", "exec"), env)
    assert env['main']() == 0
    assert output == [b'abc', b'abc', b'bc']
    device.close.assert_called_once()
