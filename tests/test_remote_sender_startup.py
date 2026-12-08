"""Camera/C1 startup order and cancellation, without devices or real sleeping."""
from types import SimpleNamespace

import pytest

from autopark.rig import remote_view_sender as sender


@pytest.fixture
def startup(monkeypatch):
    now = [0.]
    state = sender.Latest(("camera_1", "camera_2", "lidar"))
    opened = []
    output = SimpleNamespace(check=lambda: None)

    class Event:
        stopped = False
        def is_set(self): return self.stopped
        def set(self): self.stopped = True
        def wait(self, seconds):
            now[0] += seconds
            return self.stopped
    state.stop = Event()

    class Thread:
        def __init__(self, *, target, args, daemon):
            self.target, self.args = target, args
        def start(self): self.target(*self.args)

    def worker(s, label):
        opened.append((label, now[0]))
        s.offer(label, 1, b"sample")
    workers = [(label, worker, (label,)) for label in ("camera_1", "camera_2", "lidar")]
    monkeypatch.setattr(sender.threading, "Thread", Thread)
    monkeypatch.setattr(sender.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(sender, "power_flags", lambda: 0x50000)  # old history is allowed
    return state, output, workers, opened, now


def test_startup_waits_for_each_source_and_staggers_cameras(startup):
    state, output, workers, opened, now = startup
    threads = []
    sender.start_workers(state, output, workers, threads)
    assert opened == [("lidar", 0.), ("camera_1", .5), ("camera_2", 1.)]
    assert len(threads) == 3 and set(state.last) == set(state.units)
    assert not state.active  # main's all-source readiness check owns activation


def test_no_camera_starts_if_lidar_never_delivers_a_sample(startup):
    state, output, workers, opened, now = startup
    workers[-1] = ("lidar", lambda *_: opened.append(("lidar", now[0])), ())
    threads = []
    with pytest.raises(RuntimeError, match="timeout.*lidar"):
        sender.start_workers(state, output, workers, threads)
    assert len(threads) == 1 and [name for name,t in opened] == ["lidar"]


def test_worker_failure_keeps_cleanup_handle_and_stops_further_opens(startup):
    state, output, workers, opened, now = startup
    def fail(_):
        raise OSError("USB disconnected")
    workers[-1] = ("lidar", fail, ())
    threads = []
    with pytest.raises(RuntimeError, match="failed.*lidar"):
        sender.start_workers(state, output, workers, threads)
    assert len(threads) == 1 and state.stop.is_set() and not opened
    assert any("USB disconnected" in error for error in state.errors)


def test_power_fault_stops_before_the_next_camera_is_opened(startup, monkeypatch):
    state, output, workers, opened, now = startup
    monkeypatch.setattr(sender, "power_flags", lambda: 0x50005 if now[0] >= .5 else 0x50000)
    threads = []
    with pytest.raises(RuntimeError, match="power fault"):
        sender.start_workers(state, output, workers, threads)
    assert len(threads) == 1 and [name for name,t in opened] == ["lidar"]


def test_viewer_cancellation_does_not_open_any_device(startup):
    state, output, workers, opened, now = startup
    def disconnected():
        raise sender.ViewerDisconnected("closed")
    output.check = disconnected
    threads = []
    with pytest.raises(sender.ViewerDisconnected):
        sender.start_workers(state, output, workers, threads)
    assert not threads and not opened
