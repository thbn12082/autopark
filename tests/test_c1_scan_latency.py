"""Đối chiếu tìm kiếm cục bộ và phép kiểm tra nguồn Pi, không mở thiết bị."""
import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from autopark.lidar.localize import localize, LocalizationMap
from autopark.perception.costmap import GridSpec, OCCUPIED
from autopark.rig import remote_view_sender as sender


@pytest.mark.parametrize("flat", [False, True])
@pytest.mark.parametrize("yaw", [0., .017, -.031])
def test_joint_matches_two_pass(flat, yaw):
    grid = GridSpec(-1., 1., -.8, .8, .02)
    cells = np.zeros(grid.shape, np.int8)
    cells[10:65, 80] = OCCUPIED
    cells[55, 30:80] = OCCUPIED
    if flat:
        cells.fill(OCCUPIED)
    fast = LocalizationMap(cells, grid)
    # 5000 nhỏ hơn cận trên nhưng vẫn đủ cho bước góc thực của bộ tia ngắn này.
    ref = LocalizationMap(cells, grid, replace(fast.config, max_candidates=5000))
    y = np.linspace(-.38, .26, 160)
    x = np.full_like(y, .61)
    args = (np.arctan2(y, x), np.hypot(x, y), (.01, 0., yaw))
    window = (.15, .15, np.deg2rad(10.))
    a = localize(fast, *args, window=window)
    b = localize(ref, *args, window=window)
    assert a.search["second_peak_checked"] and not b.search["truncated"]
    if flat:
        assert "second_peak" in a.reasons
        assert a.search["evaluated"] < b.search["evaluated"]
    da, db = a.to_dict(), b.to_dict()
    for d in (da, db):
        d.pop("time_ms")
        d["search"].pop("evaluated")
    assert da == db


def test_small_budget_does_not_hide_truncation():
    grid = GridSpec(-1., 1., -.8, .8, .02)
    cells = np.full(grid.shape, OCCUPIED, np.int8)
    ref = LocalizationMap(cells, grid)
    m = LocalizationMap(cells, grid, replace(ref.config, max_candidates=1))
    result = localize(m, np.linspace(0., np.pi, 160), np.full(160, .5), window=(.15, .15, .18))
    assert result.search["truncated"] and "search_truncated" in result.reasons


def test_c1_header_and_binary_stay_together():
    parts = []
    output = SimpleNamespace(write=lambda *args: parts.extend(args))
    sender.Output.emit(output, "lidar", b"\x00\n\xff", seq=9)
    line, data = parts[0].split(b"\n", 1)
    assert len(parts) == 1 and data == b"\x00\n\xff"
    assert json.loads(line) == {"kind": "lidar", "nbytes": 3, "seq": 9}


@pytest.mark.parametrize("flags", [0, 0x50000, 1, 4, None])
def test_monitor_only_blocks_after_deadline(monkeypatch, flags):
    state = sender.Latest(("lidar",))
    state.active = True
    now = [0.]
    state.power_due = 2.
    monkeypatch.setattr(sender, "time", SimpleNamespace(
        monotonic=lambda: now[0], monotonic_ns=lambda: int(now[0] * 1e9)))

    def wait(seconds):
        if now[0]:
            return True
        now[0] += seconds
        return False

    def probe():
        assert now[0] == pytest.approx(1.8)
        state.offer("lidar", 100, b"a")
        assert state.take(lidar_only=True)[1][2] == b"a"
        now[0] = 2.
        state.offer("lidar", 200, b"b")
        assert state.take(lidar_only=True) is None
        state.offer("lidar", 300, b"c")
        if flags is None:
            raise OSError("Lỗi đọc nguồn")
        return flags

    monkeypatch.setattr(state.stop, "wait", wait)
    monkeypatch.setattr(sender, "power_flags", probe)
    sender.monitor_power(state, 0.)
    if flags in (0, 0x50000):
        assert not state.stop.is_set() and not state.errors
        assert state.take() == ("lidar", (3, 300, b"c"))
        assert state.power_due == pytest.approx(3.8)
    else:
        assert state.stop.is_set() and state.errors
        assert state.take() is None


def test_shutdown_interrupts_probe_delay(monkeypatch):
    state = sender.Latest(("lidar",))
    state.halt()
    monkeypatch.setattr(sender, "power_flags", lambda: pytest.fail("Đã đóng phiên"))
    sender.monitor_power(state, 0.)
