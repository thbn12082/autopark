"""Placement wizard captures from synthetic in-process RemoteSensorLink, never SSH/hardware."""
from __future__ import annotations

import math
import json

import pytest

pytest.importorskip("numpy")
pytest.importorskip("cv2")

from autopark.application.lidar_capture import PlacementCapture
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.lidar.recording import read_recording
from autopark.rig.remote_view_link import RemoteSensorLink


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def _scan(link, clock, elapsed, seq, *, pi_elapsed=None, ranges=(1.0, 2.0, 3.0)):
    clock.now = 100.0 + elapsed
    scan = LidarScan(SourceStamp("pi_lidar", clock.now), (0.0, 1.0, 2.0), ranges)
    if seq > 0:
        stamp_ns = round((42.0 + (elapsed if pi_elapsed is None else pi_elapsed)) * 1e9)
        link._record_scan(scan, stamp_ns)
    link._update(status="live", scan=scan, scan_at=clock.now, scan_seq=seq)


def _capture(root, *, duration=15.0, minimum=10.0, min_scans=80):
    link = RemoteSensorLink("10.0.0.2", check_esp32=False)
    clock = Clock()
    _scan(link, clock, 0.0, 0)
    cap = PlacementCapture(link, root, duration_s=duration, min_duration_s=minimum,
                           min_scans=min_scans, clock=clock).start()
    return link, clock, cap


def _feed(link, clock, cap, number, *, start=1, step=0.1):
    for i in range(start, start + number):
        _scan(link, clock, i * step, i)
        cap.poll(link)


def test_recording_owner_is_strict_legacy_compatible_and_close_flushes(tmp_path):
    link = RemoteSensorLink("10.0.0.2", check_esp32=False)
    clock = Clock()
    token, other = object(), object()
    path = link.start_lidar_recording(tmp_path / "wizard", owner=token)
    _scan(link, clock, 0.1, 1)
    assert link.lidar_recording_count() == link.lidar_recording_count(owner=token) == 1
    assert link.lidar_recording_count(owner=None) is None
    assert link.lidar_recording_count(owner=other) is None
    with pytest.raises(RuntimeError):
        link.stop_lidar_recording()
    with pytest.raises(RuntimeError):
        link.stop_lidar_recording(owner=other)
    with pytest.raises(RuntimeError):
        link.start_lidar_recording(tmp_path / "other")
    assert link.lidar_recording_count(owner=token) == 1
    link.close()
    assert path.exists() and len(read_recording(path)) == 1
    assert link.lidar_recording_count() is None


def test_legacy_recorder_not_stopped_by_new_owner(tmp_path):
    link = RemoteSensorLink("10.0.0.2", check_esp32=False)
    clock = Clock()
    path = link.start_lidar_recording(tmp_path / "legacy")
    _scan(link, clock, 0.1, 1)
    assert link.lidar_recording_count(owner=None) == 1
    with pytest.raises(RuntimeError):
        link.stop_lidar_recording(owner=object())
    assert link.stop_lidar_recording() == (path, 1)
    assert link.stop_lidar_recording() is None


def test_15_second_capture_accepts_file_and_metadata_without_cameras(tmp_path):
    link, clock, cap = _capture(tmp_path)
    first = cap.poll(link)
    assert first.state == "recording" and first.remaining_s == 15.0
    assert first.path.parent == tmp_path / "partial"
    _feed(link, clock, cap, 149)
    assert cap.poll(link).state == "recording"
    _scan(link, clock, 15.0, 150)
    result = cap.poll(link)
    assert result.state == "done" and result.accepted and result.count == 150
    assert result.path.parent == tmp_path and result.path.is_file()
    assert result.path.with_suffix(".json").is_file()
    assert not first.path.exists() and not first.path.with_suffix(".json").exists()
    assert result == cap.poll(link) == cap.cancel()  # terminal snapshots are idempotent
    rec = read_recording(result.path)
    assert len(rec) == 150
    assert rec.meta["placement_static_requested"] is True  # not proof of a stationary car
    assert rec.meta["capture_mode"] == "wizard_placement"
    assert rec.meta["mirror"] is False
    assert list(tmp_path.rglob("*.jpg")) == []
    assert link.lidar_recording_count() is None
    # A subsequent placement never overwrites the first file.
    previous = result.path.read_bytes()
    _scan(link, clock, 16.0, 151)
    follow = PlacementCapture(link, tmp_path, clock=clock).start()
    assert follow.poll(link).path.name != result.path.name
    follow.cancel()
    assert result.path.read_bytes() == previous


def test_cancelled_capture_is_saved_but_not_available_as_latest_placement(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 37)
    result = cap.cancel()
    assert result.state == "cancelled" and not result.accepted and result.count == 37
    assert result.path.parent == tmp_path / "partial"
    assert len(read_recording(result.path)) == 37
    assert not list(tmp_path.glob("*.npz"))
    assert link.lidar_recording_count() is None
    assert link.snapshot().status == "live"  # no device/stream shutdown


def test_stale_scan_aborts_and_preserves_partial(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 30)
    clock.now += 1.0
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"
    assert len(read_recording(result.path)) == 30
    assert link.snapshot().status == "live"
    assert link.lidar_recording_count() is None


def test_replaced_link_never_stops_other_link_recording(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 22)
    other = RemoteSensorLink("10.0.0.3")
    old_record = other.start_lidar_recording(tmp_path / "other")
    result = cap.poll(other)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"
    assert link.lidar_recording_count() is None
    assert other.lidar_recording_count() == 0
    assert other.stop_lidar_recording() == (old_record, 0)


def test_closed_link_preserves_partial_and_reports_correct_count(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 20)
    _scan(link, clock, 2.1, 21)  # not yet seen by wizard poll
    link.close()
    result = cap.poll(None)
    assert result.state == "error" and not result.accepted
    assert result.count == 21 and len(read_recording(result.path)) == 21
    assert result.path.parent == tmp_path / "partial"


def test_same_link_restarted_is_not_accepted(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 32)
    link._update(stream_generation=link.snapshot().stream_generation + 1)
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"


def test_short_explicit_finish_rejects_even_with_enough_scans(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 90, step=0.03)
    result = cap.finish(link)
    assert result.state == "error" and not result.accepted
    assert result.count == 90 and result.path.parent == tmp_path / "partial"


def test_explicit_finish_can_accept_sufficient_capture(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 100)
    result = cap.finish(link)
    assert result.state == "done" and result.accepted and result.count == 100
    assert result.path.parent == tmp_path


def test_insufficient_scan_count_rejected_after_full_duration(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 75, step=0.2)
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted and result.count == 75
    assert result.path.parent == tmp_path / "partial"


def test_file_gap_rejected_even_when_poll_missed_gap(tmp_path):
    link, clock, cap = _capture(tmp_path)
    for i in range(1, 151):
        # One source-side gap may have been hidden by late arrival. Laptop observations stay fresh.
        _scan(link, clock, i / 10, i, pi_elapsed=i / 10 + (1.0 if i >= 80 else 0.0))
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted and result.count == 150
    assert result.path.parent == tmp_path / "partial"


def test_empty_range_data_rejected(tmp_path):
    link, clock, cap = _capture(tmp_path)
    for i in range(1, 151):
        _scan(link, clock, i / 10, i, ranges=(math.nan, math.nan, math.nan))
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"


def test_returns_outside_default_map_range_rejected(tmp_path):
    link, clock, cap = _capture(tmp_path)
    for i in range(1, 151):
        _scan(link, clock, i / 10, i, ranges=(0.01, 0.2, 6.0))
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"


def test_usable_scans_are_counted_after_preview_warmup(tmp_path):
    link, clock, cap = _capture(tmp_path)
    for i in range(1, 151):
        _scan(link, clock, i / 10, i, ranges=(1.0, 2.0, 3.0) if i <= 10 else (math.nan,) * 3)
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"


def test_sidecar_must_match_capture_before_promotion(tmp_path, monkeypatch):
    link, clock, cap = _capture(tmp_path)
    for i in range(1, 151):
        _scan(link, clock, i / 10, i)
    original_stop = link.stop_lidar_recording

    def stop_bad_meta(*, owner=None):
        path, count = original_stop(owner=owner)
        meta = path.with_suffix(".json")
        contents = json.loads(meta.read_text(encoding="utf-8"))
        contents["scans"] = 1
        meta.write_text(json.dumps(contents), encoding="utf-8")
        return path, count

    monkeypatch.setattr(link, "stop_lidar_recording", stop_bad_meta)
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted
    assert result.path.parent == tmp_path / "partial"


def test_foreign_recorder_not_terminated_after_own_capture_stopped_elsewhere(tmp_path):
    link, clock, cap = _capture(tmp_path)
    _feed(link, clock, cap, 15)
    # Simulate a change outside the wizard. The next poll must not stop a newer recorder.
    saved, count = link.stop_lidar_recording(owner=cap._owner)
    assert count == 15
    foreign = link.start_lidar_recording(tmp_path / "foreign")
    result = cap.poll(link)
    assert result.state == "error" and not result.accepted and result.path == saved
    assert link.lidar_recording_count(owner=None) == 0
    assert link.stop_lidar_recording() == (foreign, 0)


def test_start_requires_fresh_scan_and_no_existing_recorder(tmp_path):
    clock = Clock()
    link = RemoteSensorLink("10.0.0.2")
    with pytest.raises(RuntimeError):
        PlacementCapture(link, tmp_path, clock=clock).start()
    _scan(link, clock, 0.0, 0)
    clock.now += 1.0
    with pytest.raises(RuntimeError):
        PlacementCapture(link, tmp_path, clock=clock).start()
    _scan(link, clock, 1.0, 0)
    path = link.start_lidar_recording(tmp_path / "legacy")
    with pytest.raises(RuntimeError):
        PlacementCapture(link, tmp_path, clock=clock).start()
    assert link.stop_lidar_recording() == (path, 0)
