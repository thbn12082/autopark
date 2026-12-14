"""Soak metrics and combined-session safety without physical devices."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import numpy as np
import pytest

from autopark.application.sensor_monitor import Reading, Sample, SENSOR_KEYS
from autopark.application.system_soak import run_soak
from autopark.rig.stream_metrics import StreamMetrics
from autopark.rig.remote_view_link import RemoteSensorLink, _MAGIC


def test_one_camera_diagnostic_never_counts_as_four_ready():
    from autopark.application.system_soak import _streams_ready
    sensor = SimpleNamespace(total=1, error="")
    metrics = dict(status="live", sources={"camera": dict(count=1), "lidar": dict(count=1)})
    assert _streams_ready(metrics, sensor, camera_count=1)
    assert not _streams_ready(metrics, sensor)


@pytest.mark.parametrize('count', [True, 0, 2, 5])
def test_camera_count_rejected_before_probe(tmp_path, count):
    with pytest.raises(ValueError, match="camera"):
        run_soak('unused', tmp_path / 'unused', camera_count=count,
                 probe=lambda _: pytest.fail('invalid plan accessed hardware'))
    assert not (tmp_path / 'unused').exists()


def test_source_metrics_count_gaps_and_keep_clock_meanings_distinct():
    m = StreamMetrics(["camera_1"])
    m.observe("camera_1", 2, 1_000_000_000, 1_010_000_000, 10.0)
    m.observe("camera_1", 4, 1_100_000_000, 1_120_000_000, 10.2)
    m.observe("camera_1", 5, 1_200_000_000, 1_210_000_000, 10.3)
    result = m.summary(10.4)["sources"]["camera_1"]
    assert result["count"] == 3 and result["sequence_gaps"] == 1
    assert result["receive_rate_hz"] == pytest.approx(2/.3)
    assert result["pi_stamp_rate_hz"] == pytest.approx(10.0)
    assert result["max_receive_gap_s"] == pytest.approx(.2)
    assert result["age_since_receive_s"] == pytest.approx(.1)
    assert result["p95_recent_pi_to_send_ms"] > 10


def packet(kind, payload, **header):
    if not isinstance(payload, bytes):
        payload = json.dumps(payload).encode("ascii")
    return json.dumps({"kind": kind, "nbytes": len(payload), **header}).encode("ascii")+b"\n"+payload


def test_remote_stream_measurements_count_decoded_frames_not_ui_polling(monkeypatch):
    from autopark.rig import remote_view_link
    link = RemoteSensorLink("10.0.0.2", camera_count=1, check_esp32=False)
    monkeypatch.setattr(remote_view_link, "_decode_frame", lambda _: np.zeros((720,1280,3), np.uint8))
    monkeypatch.setattr(link, "_odometry_step", lambda *_: (None, 0))
    scan = {"angles_rad": [0.0], "ranges_m": [1.0]}
    data = (_MAGIC+packet("start", {"target_camera_fps": 30})+
            packet("camera", b"jpeg", seq=1, t_ns=10, tx_ns=20)+
            packet("camera", b"jpeg", seq=3, t_ns=30, tx_ns=40)+
            packet("lidar", scan, seq=1, t_ns=10, tx_ns=21)+
            packet("end", {"sent": {"camera": 2, "lidar": 1}, "ok": True, "errors": []}))
    link._read(io.BytesIO(data))
    m = link.measurements()
    assert m["sources"]["camera"]["count"] == 2
    assert m["sources"]["camera"]["sequence_gaps"] == 1
    assert m["sources"]["lidar"]["count"] == 1
    assert m["start"]["target_camera_fps"] == 30 and m["end"]["ok"]


def probe_data(busy=None):
    return {"ok": True, "hostname": "autopark-pi", "esp32": ["/dev/ttyACM0"], "lidar": ["/dev/ttyUSB0"],
            "video_nodes": ["/dev/video0"], "busy": busy or {}, "power_flags": 0}


def test_recovered_voltage_does_not_hide_a_new_power_failure():
    from autopark.application.system_soak import power_observation
    before = probe_data()
    after = {**probe_data(), "power_flags": 0x50000}
    result = power_observation(before, after)
    assert not result["ok"] and result["new_history_flags"] == 0x50000
    assert power_observation(after, after)["ok"]  # historical flags alone


def test_kernel_detects_repeated_failure_with_unchanged_history_flags():
    from autopark.application.system_soak import power_observation
    kernel = dict(available=True, boot_id="same-boot", undervoltage_events=1,
                  usb_overcurrent_events=8, usb_disconnect_events=6)
    before = {**probe_data(), "power_flags": 0x50000, "kernel_health": kernel}
    after = {**before, "kernel_health": {**kernel, "undervoltage_events": 2, "usb_disconnect_events": 7}}
    result = power_observation(before, after)
    assert not result["ok"] and result["new_history_flags"] == 0
    assert result["new_events"]["undervoltage_events"] == 1
    assert power_observation(before, before)["ok"]
    assert not power_observation(before, {**before, "kernel_health": {**kernel, "boot_id": "reboot"}})["ok"]


def test_power_observation_fails_closed_when_final_probe_missing():
    from autopark.application.system_soak import power_observation
    assert not power_observation(probe_data(), {"ok": False})["ok"]


def test_busy_device_blocks_without_any_connection(tmp_path):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("must not open device")
    r = run_soak("127.0.0.1", tmp_path / "blocked", duration_s=2,
        probe=lambda _: probe_data({"/dev/ttyUSB0": "123"}), link_factory=forbidden, monitor_factory=forbidden)
    assert r["blocked"] and not r["completed"] and not r["actuation"]


@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize("new_power_fault", [False, True])
def test_combined_measurement_preserves_unknown_sensor_and_closes_owned_sessions(tmp_path, missing, new_power_fault):
    now = [0.0]
    def clock(): return now[0]
    def sleep(seconds): now[0] += seconds

    class Link:
        def __init__(self, host, *, camera_count, check_esp32, duration_s):
            assert camera_count == 4 and check_esp32 is False
            self.closed = False
        def start(self): pass
        def measurements(self):
            streams = {}
            for name in ["camera_1", "camera_2", "camera_3", "camera_4", "lidar"]:
                rate = 10 if name == "lidar" else 20
                streams[name] = {"count": int(now[0]*rate)+1, "sequence_gaps": 0,
                                 "age_since_receive_s": .02, "max_receive_gap_s": 1/rate}
            return {"status": "live", "detail": "ok", "sources": streams, "start": {}, "end": None}
        def close(self): self.closed = True

    class Monitor:
        def __init__(self, host, mode):
            assert mode == "main"
            self.running = False
        def start(self): self.running = True
        def snapshot(self):
            return SimpleNamespace(total=int(now[0]*20)+1,error="",missed=0,malformed=0,resets=0,
                board="DISARMED / NONE",age=.01,max_gap=.05)
        def samples_since(self, start):
            readings = tuple(Reading(None if missing and i==0 else 100, "mm", not(missing and i==0)) for i in range(len(SENSOR_KEYS)))
            return [Sample(i/20,i,readings,state="DISARMED / NONE",speed_source="none") for i in range(int(now[0]*20)+1) if i/20 >= start]
        def stop(self): self.running = False
        def join(self,_): pass

    refs = {}
    def lf(*a,**k): refs["link"] = Link(*a,**k);return refs["link"]
    def mf(*a,**k): refs["monitor"] = Monitor(*a,**k);return refs["monitor"]
    probes = iter([probe_data(), {**probe_data(), "power_flags": 0x50000 if new_power_fault else 0}])
    r = run_soak("127.0.0.1", tmp_path / "soak", duration_s=2, probe=lambda _:next(probes), link_factory=lf,
                 monitor_factory=mf, clock=clock, sleep=sleep)
    assert r["completed"] and r["overlap_s"] == pytest.approx(2)
    assert r["observation_ok"] == (not missing and not new_power_fault)
    assert r["all_sensors_reported"] is not missing
    assert r["power_observation"]["ok"] is not new_power_fault
    assert r["streams"]["lidar"]["overlap_rate_hz"] == pytest.approx(10)
    assert r["esp32"]["readings"]["bno085"]["health_known"] == 0
    assert refs["link"].closed and not refs["monitor"].running
