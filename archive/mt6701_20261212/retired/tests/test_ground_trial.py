"""Nhịp thử sàn trên byte mô phỏng; không phát lệnh tới xe thật."""
from dataclasses import replace
import json

import pytest

from autopark.application.ground_trial import run_ground_trial
from autopark.application.motion_trace import prepare_neutral_trace
from autopark.transport.protocol import Action, Command, FrameParser, HOST_TO_DEVICE, State
from autopark.transport.vehicle_io import VehicleIOError
from tests.test_motion_trace_application import link, control_requests


def prepare(tmp_path):
    board, io = link()
    board.fw.cfg = replace(board.fw.cfg, fw_minor=9, max_motion_ms=300,
        max_validity_ms=150, max_speed_mm_s=60, require_speed_feedback=False)
    proof = prepare_neutral_trace(io, tmp_path/'neutral', esc_off_confirmed=True,
        expected_firmware='1.9', sleep=board.sleep)
    return board, io, proof


def confirmations():
    return dict(esc_on_confirmed=True, vehicle_on_floor_confirmed=True,
                clear_area_confirmed=True, operator_present_confirmed=True)


def test_ground_trial_runs_once_and_does_not_invent_measured_motion(tmp_path):
    board, io, proof = prepare(tmp_path)
    before = len(board.writes)
    for kwargs in ({}, {'allow_trace_bench': True}, {'allow_threshold_bench': True}):
        with pytest.raises(VehicleIOError):
            io.arm(**kwargs)
    with pytest.raises(VehicleIOError):
        io.send(.06, 0)
    assert len(board.writes) == before
    result = run_ground_trial(proof, tmp_path/'run', sleep=board.sleep, **confirmations())
    assert result['controller_completed'], result
    assert result['trace']['capture_complete'] and result['capture_quality_ok']
    assert not result['physical_motion_verified'] and not result['speed_used_for_control']
    assert board.closed and proof.used and board.fw.state == State.DISARMED
    assert control_requests(board).count(Action.ARM) == 1
    messages = FrameParser(accept_types=HOST_TO_DEVICE).feed(b''.join(board.writes))
    commands = [m for m in messages if isinstance(m, Command) and m.enable]
    assert commands and all(m.speed_mm_s==60 and m.steer_mrad==0 and m.validity_ms<=150 for m in commands)
    with pytest.raises(ValueError):
        run_ground_trial(proof, tmp_path/'again', sleep=board.sleep, **confirmations())


@pytest.mark.parametrize('missing', list(confirmations()))
def test_missing_confirmation_does_not_arm(tmp_path, missing):
    board, io, proof = prepare(tmp_path)
    args = confirmations();args[missing] = False
    with pytest.raises(ValueError):
        run_ground_trial(proof, tmp_path/'run', sleep=board.sleep, **args)
    assert Action.ARM not in control_requests(board)
    io.close()


def test_cancel_during_motion_stops_and_does_not_retry(tmp_path):
    board, io, proof = prepare(tmp_path)
    result = run_ground_trial(proof, tmp_path/'run', sleep=board.sleep,
        cancelled=lambda: board.fw.effort_permille > 0, **confirmations())
    assert not result['controller_completed'] and 'dừng' in result['error']
    assert result['output_neutral_confirmed'] and board.closed
    assert control_requests(board).count(Action.ARM) == 1


def test_scheduler_pause_does_not_send_new_motion_after_expiry(tmp_path):
    board, io, proof = prepare(tmp_path)
    paused = False
    def sleep(seconds):
        nonlocal paused
        if not paused and board.fw.state == State.RUNNING:
            paused = True
            board.sleep(.2)
        else:
            board.sleep(seconds)
    result = run_ground_trial(proof, tmp_path/'run', sleep=sleep, **confirmations())
    assert paused and not result['controller_completed']
    assert board.fw.state == State.DISARMED and result['output_neutral_confirmed']
    events = [json.loads(x) for x in (tmp_path/'run/events.jsonl').read_text().splitlines()]
    assert sum(x['kind']=='command' for x in events)==1
