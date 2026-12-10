"""Offline regressions for BEV data lifetime across observation sessions."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace
import time

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from autopark.perception.tof_overlay import TOF_MAX_AGE_S
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.ui.scan_view import ScanView
from autopark.ui.surround_view_panel import SurroundViewPanel
from tests.test_surround_view import _measured_renderer
from tests.test_tof_overlay_bev import frame


def test_bev_clear_starts_new_ground_memory_even_when_sensor_epoch_repeats(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("autopark.ui.surround_view_panel._RENDER_INTERVAL_S", 0)
    renderer = _measured_renderer(monkeypatch, ai_fill=False)
    panel = SurroundViewPanel(renderer_factory=lambda: renderer,
                              settings=QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat))
    rng = np.random.default_rng(42)
    frames = {port: rng.integers(0, 255, (720, 1280, 3), dtype=np.uint8) for port in (1, 2, 3, 4)}

    def render_at(x):
        panel.submit(frames, lidar_pose=(x, 0., 0.), pose_epoch=1)
        deadline = time.monotonic() + 5
        while panel._active is not None and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.003)
        assert panel._active is None and panel.canvas._pixmap is not None

    try:
        for step in range(6):
            render_at(.05 * step)
        assert renderer.memory_fraction > .05
        panel.clear()  # disconnect, switch source, or hide/show observation
        render_at(.25)  # a new receiver starts numbering its odometry at 1 again
        assert renderer.memory_fraction == 0.
    finally:
        panel.shutdown()
        panel._cleanup_future.result(timeout=5)
        panel.close()
        app.processEvents()


@pytest.mark.parametrize("age", [-.1, float("nan"), float("inf"), TOF_MAX_AGE_S + .01])
def test_bev_rejects_bad_tof_age_before_drawing_a_frame(age):
    app = QApplication.instance() or QApplication([])
    panel = SurroundViewPanel(tof_clock=lambda: 100.)
    try:
        panel.set_tof_overlay(replace(frame(), age_s=age))
        shown = panel.canvas._tof_overlay
        assert shown is not None and not shown.fresh
        assert all(not reading.arc_xy for reading in shown.readings)
    finally:
        panel.shutdown()
        panel._cleanup_future.result(timeout=5)
        panel.close()
        app.processEvents()


def test_empty_lidar_scan_renders_sensor_without_crashing():
    app = QApplication.instance() or QApplication([])
    errors = []

    class CheckedView(ScanView):
        def paintEvent(self, event):
            try:
                super().paintEvent(event)
            except Exception as exc:
                errors.append(exc)

    view = CheckedView(max_range=2.)
    try:
        view.resize(320, 320)
        view.set_scan(LidarScan(SourceStamp("offline", 1.), (), ()))
        image = view.grab().toImage()
        assert not errors
        assert image.pixelColor(160, 160).name() == "#8cf0d6"
    finally:
        view.close()
        app.processEvents()


@pytest.mark.parametrize("threshold", ["nan", "inf", "-1", "0", "1", "2"])
def test_costmap_rejects_invalid_threshold_before_loading_torch(threshold, monkeypatch, tmp_path):
    import sys
    from autopark.perception.costmap import main

    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(SystemExit) as error:
        main(["--checkpoint", str(tmp_path / "absent.pt"), "--image", str(tmp_path / "absent.png"),
              "--out", str(tmp_path / "out"), "--threshold", threshold])
    assert error.value.code == 2
    assert not (tmp_path / "out").exists()


@pytest.fixture
def fake_drive_connection():
    from types import SimpleNamespace
    from autopark.transport.protocol import State
    from autopark.ui.car_connection import CarConnection

    app = QApplication.instance() or QApplication([])

    class FakeIO:
        connected = True
        rearm_required = False
        last_tx_time = 0.
        hello = SimpleNamespace(limits=SimpleNamespace(max_speed_mps=.2, max_steer_rad=.4,
                                                       max_validity_s=.3))

        def __init__(self):
            self.sent = []
            self.stops = 0
            self.disarms = 0

        def latest(self):
            return SimpleNamespace(state=State.ARMED, stamp=SimpleNamespace(t=0.))

        def now(self):
            return 0.

        def poll(self, **kwargs):
            return []

        def events(self):
            return []

        def send(self, speed, steer, **kwargs):
            self.sent.append((speed, steer, kwargs))

        def stop(self):
            self.stops += 1

        def disarm(self, **kwargs):
            self.disarms += 1

    io = FakeIO()
    connection = CarConnection(auto_tick=False, clock=lambda: 0.)
    connection.io = io
    connection.mode = 'pi'
    connection.driving_allowed = True  # synthetic pre-existing permission, never call ARM
    try:
        yield connection, io
    finally:
        connection.io = None
        connection.shutdown()
        app.processEvents()


@pytest.mark.parametrize('trigger', ['send_now', 'tick'])
@pytest.mark.parametrize('command', [(bad, .1) for bad in (float('nan'), float('inf'), -float('inf'))]
                         + [(.1, bad) for bad in (float('nan'), float('inf'), -float('inf'))])
def test_nonfinite_drive_command_stops_and_requires_explicit_rearm(fake_drive_connection, trigger, command):
    connection, io = fake_drive_connection
    connection.command_source = lambda: command
    getattr(connection, trigger)()
    assert not io.sent, 'Invalid input must never turn into a clamped movement command'
    assert io.stops == 1 and io.disarms == 1
    assert not connection.driving_allowed and not connection.can_drive()
    assert connection.last_command == (0., 0.)
    assert any('không hữu hạn' in line for line in connection.lines)
    connection.command_source = lambda: (.1, .1)
    getattr(connection, trigger)()
    assert not io.sent, 'A later valid callback must not silently re-enable driving'


@pytest.mark.parametrize('command, expected', [((.1, -.1), (.1, -.1)), ((2., -2.), (.2, -.4)),
                                               ((-2., 2.), (-.2, .4))])
def test_finite_drive_commands_keep_valid_clamping(fake_drive_connection, command, expected):
    connection, io = fake_drive_connection
    connection.command_source = lambda: command
    connection.send_now()
    assert len(io.sent) == 1 and io.sent[0][:2] == expected
    assert io.sent[0][2]['validity_s'] <= io.hello.limits.max_validity_s
    assert io.stops == io.disarms == 0
    assert connection.last_command == expected and connection.can_drive()


def _tiny_cache(path, pixel):
    import json
    path.mkdir()
    images = np.full((2, 3, 4, 3), pixel, np.uint8)
    masks = np.full((2, 3, 4), 1, np.uint8)
    masks[:, 0, 0] = 0
    masks[:, 0, 1] = 255
    np.save(path / 'images.npy', images)
    np.save(path / 'masks.npy', masks)
    manifest = {'height': 3, 'width': 4, 'mapping_sha256': 'synthetic',
                'records': [{'index': i, 'group': str(i), 'pixels': {'0': 1, '1': 10, '255': 1}}
                            for i in range(2)], 'splits': {'train': [0], 'val': [1], 'test': []}}
    (path / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return {p.name: p.read_bytes() for p in path.iterdir()}


@pytest.mark.parametrize('alias', [False, True])
def test_combine_rejects_output_aliasing_source_before_any_write(tmp_path, alias):
    from autopark.perception.prepare_extra import main
    source = tmp_path / 'source'
    before = _tiny_cache(source, 73)
    out = source / '..' / source.name if alias else source
    with pytest.raises(SystemExit, match='trùng cache nguồn'):
        main(['combine', '--caches', str(source), '--out', str(out)])
    assert {p.name: p.read_bytes() for p in source.iterdir()} == before


def test_combine_distinct_output_preserves_sources_and_splits(tmp_path):
    import json
    from autopark.perception.prepare_extra import main
    first, second, output = (tmp_path / name for name in ('first', 'second', 'combined'))
    before = [_tiny_cache(first, 73), _tiny_cache(second, 129)]
    assert main(['combine', '--caches', str(first), str(second), '--out', str(output)]) == 0
    for source, saved in zip((first, second), before):
        assert {p.name: p.read_bytes() for p in source.iterdir()} == saved
    np.testing.assert_array_equal(np.load(output / 'images.npy'),
                                  np.concatenate([np.load(p / 'images.npy') for p in (first, second)]))
    np.testing.assert_array_equal(np.load(output / 'masks.npy'),
                                  np.concatenate([np.load(p / 'masks.npy') for p in (first, second)]))
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['splits'] == {'train': [0, 2], 'val': [1, 3], 'test': []}
