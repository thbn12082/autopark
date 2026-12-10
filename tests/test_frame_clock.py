"""Nhịp giao diện giữ phần lẻ thời gian, vẫn chặn khoảng treo và bỏ thời gian tạm dừng."""
import os
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from autopark.application.session import SessionState
from autopark.ui.frame_clock import FrameClock
from autopark.ui.main_window import MainWindow


@pytest.mark.parametrize('step_ns', [16_500_000, 16_666_667, 19_123_456])
@pytest.mark.parametrize('state', [SessionState.PREVIEW, SessionState.RUNNING])
def test_ticks_preserve_submillisecond_time_without_accumulated_drift(step_ns,state):
    now = [2_000_000_000]
    clock = FrameClock(lambda:now[0])
    advance = Mock()
    window = SimpleNamespace(_clock=clock,_release_shared_link=Mock(),slot_picker=SimpleNamespace(poll=lambda:False),
                             session=SimpleNamespace(state=state,simulating=True),_advance_preview=advance,
                             advance_by=advance,_poll_state_change=Mock())
    for _ in range(1200):
        now[0] += step_ns
        MainWindow._on_tick(window)
    assert sum(call.args[0] for call in advance.call_args_list) == pytest.approx(1200*step_ns/1e9,abs=1e-10)


def test_restart_discards_pause_and_long_tick_keeps_existing_limit():
    now = [0]
    clock = FrameClock(lambda:now[0])
    now[0] += 60_000_000_000
    clock.restart()
    now[0] += 16_750_000
    assert clock.restart() == pytest.approx(16.75)
    advance = Mock()
    window = SimpleNamespace(_clock=clock,_release_shared_link=Mock(),slot_picker=SimpleNamespace(poll=lambda:False),
                             session=SimpleNamespace(state=SessionState.PREVIEW),_advance_preview=advance,
                             _poll_state_change=Mock())
    now[0] += 2_000_000_000
    MainWindow._on_tick(window)
    advance.assert_called_once_with(.1)
    now[0] += 16_750_000
    MainWindow._on_tick(window)
    assert advance.call_args.args[0] == pytest.approx(.01675)
