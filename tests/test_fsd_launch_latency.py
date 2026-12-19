"""Khởi hành 11:56, vòng C1 thứ hai có kết quả sau 93 ms."""
import pytest

from autopark.application.session import SessionState
from tests.test_fsd_c1_drive import Rig


@pytest.mark.parametrize("completed", [True, False])
def test_launch_wait_uses_only_fresh_successor(monkeypatch, completed):
    r = Rig(.5, breakaway=149)
    try:
        link, src = r.link, r.source
        link.parking_demo = True
        link._segment_launch = False
        link.on_trial_end = lambda *_: None
        r.session.start_run()
        for i in range(7):
            r.port.advance(20)
            if i == 0:
                r.scan()
            r.session.advance(.02)
        stamp = src.latest().t
        assert link.throttle.launch_extra > 0
        limit = link._command_expires_at
        r.port.advance(36)
        snapshot = src._snapshot
        waits = []

        def publish(step):
            def wait(seconds):
                assert .037 <= seconds <= .055001
                assert r.clock() + seconds <= limit - .020 + 1e-8
                count = len(r.port.written)
                waits.append(seconds)
                r.port.advance(37 if completed else int(seconds*1000))
                assert len(r.port.written) == count
                if completed:
                    snapshot(step)
                return completed

            monkeypatch.setattr(src, "threaded", True)
            monkeypatch.setattr(src._processing_done, "wait", wait)
            r.session.advance(.02)

        monkeypatch.setattr(src, "_snapshot", publish)
        src.on_scan(src.last_scan, t_perf=stamp+.1-src._io_offset)
        assert src.pump() == 1 and len(waits) == 1
        assert r.session.state == SessionState.RUNNING
        trace = link._control_trace[-1]
        if completed:
            assert link._speed_sample_t == pytest.approx(stamp+.1)
            assert trace["sample_age_ms"] == pytest.approx(93.)
            assert trace["validity_ms"] <= 100
            assert trace["fraction"] == pytest.approx(.54)
        else:
            assert not link.throttle.launch_available
            assert trace["fraction"] <= .52
    finally:
        r.close()
