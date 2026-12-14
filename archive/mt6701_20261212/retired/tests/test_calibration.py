"""Calibration evidence quality and read-only capture, without any hardware."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from types import SimpleNamespace

import pytest

from autopark.application.calibration import (analyse, collect_readonly, imu_report, integrate,
                                            tof_report, validate_rows, wheel_report, write_json)
from autopark.application.sensor_monitor import MonitorPort
from autopark.transport import protocol as P


def rows(sign=1):
    return [dict(sequence=i, device_time_ms=(0xfffffff0+50*i)&0xffffffff,
                 stamp=dict(t=i*.05, valid=True, source_id="test_fixture"), state=1, fault=0,
                 speed_ref_mps=0., effort=0., speed_mps=sign*.1 if 6<i<194 else 0.,
                 imu=dict(gyro_z_rad_s=0.), tof_m=[.2]*4, tof_healthy=[True]*4)
            for i in range(201)]


@pytest.mark.parametrize("sign,reference,expected_direction", [(1, 1., -1), (-1, 1., 1), (-1, -1., -1)])
def test_wheel_scale_and_sign_are_proposals_never_readiness(sign, reference, expected_direction):
    result = wheel_report(rows(sign), signed_distance_m=reference, um_per_rev=232478, direction=-1)
    assert result["measured_signed_m"] == pytest.approx(sign*.935)
    assert result["proposed_um_per_rev"] == round(232478/.935)
    assert result["proposed_direction"] == expected_direction
    assert result["ready"] is False


def test_identical_duplicates_and_board_clock_wrap_do_not_double_distance():
    data = rows()
    repeated = [item for row in data for item in (row, deepcopy(row))]
    assert validate_rows(repeated)[1][-1] == pytest.approx(10.)
    assert wheel_report(repeated, signed_distance_m=1., um_per_rev=232478, direction=1)["measured_signed_m"] == pytest.approx(.935)


@pytest.mark.parametrize("field,value", [("state", 3), ("fault", 1), ("effort", .01), ("speed_ref_mps", .1),
                                          ("speed_mps", None), ("speed_mps", math.nan),
                                          ("device_time_ms", 100), ("sequence", 1)])
def test_bad_or_active_measurement_cannot_produce_a_wheel_constant(field, value):
    data = rows()
    data[50][field] = value
    with pytest.raises(ValueError):
        wheel_report(data, signed_distance_m=1., um_per_rev=232478, direction=-1)


def test_conflicting_duplicate_missing_interval_and_backtracking_are_rejected():
    data = rows();data.insert(50, dict(data[50], speed_mps=.2))
    with pytest.raises(ValueError, match="trùng"):
        validate_rows(data)
    data = rows();del data[50:58]
    with pytest.raises(ValueError, match="Mất mẫu"):
        validate_rows(data)
    data = rows()
    for row in data[30:70]:row["speed_mps"] = -.1
    with pytest.raises(ValueError, match="đổi chiều"):
        wheel_report(data, signed_distance_m=1., um_per_rev=232478, direction=-1)


def test_zero_crossing_integral_keeps_distance_in_both_directions():
    signed, travel = integrate([1., -1.], [0., 2.])
    assert signed == 0. and travel == pytest.approx(1.)


@pytest.mark.parametrize("which", [0, -1])
def test_capture_must_contain_standstill_at_both_edges(which):
    data = rows();data[which]["speed_mps"] = .1
    with pytest.raises(ValueError, match="đứng yên"):
        wheel_report(data, signed_distance_m=1., um_per_rev=232478, direction=1)


def test_tof_reports_bias_without_applying_an_offset():
    data = rows()
    for i, row in enumerate(data):row["tof_m"][1] = .204 if i%2 else .206
    report = tof_report(data, index=1, reference_mm=200)
    assert report["bias_mm"] == pytest.approx(5., abs=.01)
    assert report["stddev_mm"] == pytest.approx(1., abs=.01)
    assert report["ready"] is False
    data[100]["tof_healthy"][1] = False
    with pytest.raises(ValueError, match="health"):
        tof_report(data, index=1, reference_mm=200)


def test_imu_checks_signed_rotation_not_absolute_localization():
    data = rows()
    for row in data:row["imu"]["gyro_z_rad_s"] = row["speed_mps"]*math.pi/.935/2
    report = imu_report(data, signed_angle_deg=90.)
    assert report["measured_deg"] == pytest.approx(90.) and report["sign_matches"]
    assert report["ready"] is False
    assert not imu_report(data, signed_angle_deg=-90.)["sign_matches"]


def evidence(tmp_path):
    raw = tmp_path/"telemetry.jsonl"
    raw.write_text("\n".join(json.dumps(row) for row in rows()), encoding="utf-8")
    meta = dict(complete=True, physical_capture=True, error="", speed_source="mt6701", frames=201,
                telemetry_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(), parser_errors=0,
                bad_values=0, link_errors=0, missed_messages=0, hello={"firmware_version":"1.4"})
    write_json(tmp_path/"capture.json", meta)
    return meta, dict(kind="wheel_distance", signed_distance_m=1., current_um_per_rev=232478,
                      current_direction=-1, reference_evidence="Synthetic unit-test fixture, not physical evidence")


@pytest.mark.parametrize("field,value", [("complete",False), ("physical_capture",False), ("error","lost"),
    ("speed_source","unknown"), ("parser_errors",1), ("bad_values",1), ("link_errors",1),
    ("missed_messages",1), ("frames",200), ("telemetry_sha256","wrong")])
def test_incomplete_or_tampered_evidence_is_refused(tmp_path, field, value):
    meta, measurement = evidence(tmp_path);meta[field] = value
    write_json(tmp_path/"capture.json", meta)
    with pytest.raises(ValueError):analyse(tmp_path, measurement)


def test_analysis_writes_no_configs_and_requires_reference_evidence(tmp_path):
    _, measurement = evidence(tmp_path)
    original = {p.name:p.read_bytes() for p in tmp_path.iterdir()}
    result = analyse(tmp_path, measurement)
    assert not result["ready"] and result["firmware_version"] == "1.4"
    assert original == {p.name:p.read_bytes() for p in tmp_path.iterdir()}
    measurement["reference_evidence"] = ""
    with pytest.raises(ValueError):analyse(tmp_path, measurement)


def test_analysis_accepts_auditable_startup_crc_without_hiding_capture_crc(tmp_path):
    meta, measurement = evidence(tmp_path)
    meta.update(parser_errors_scope='after_handshake', startup_parser_errors=1, parser_errors_total=1)
    write_json(tmp_path/'capture.json', meta)
    assert analyse(tmp_path, measurement)['measurement_valid']
    meta.update(parser_errors=1, parser_errors_total=2)
    write_json(tmp_path/'capture.json', meta)
    with pytest.raises(ValueError, match='lỗi/mất khung'):
        analyse(tmp_path, measurement)


@pytest.mark.parametrize('field,value', [('parser_errors_total',0),('startup_parser_errors',-1),
    ('parser_errors_total',True),('parser_errors_scope','unknown')])
def test_inconsistent_startup_error_accounting_is_refused(tmp_path, field, value):
    meta, measurement = evidence(tmp_path)
    meta.update(parser_errors_scope='after_handshake', startup_parser_errors=1, parser_errors_total=1)
    meta[field] = value
    write_json(tmp_path/'capture.json', meta)
    with pytest.raises(ValueError, match='không nhất quán'):
        analyse(tmp_path, measurement)


@dataclass
class Frame:
    state: int = 1
    fault: int = 0
    speed_ref_mps: float = 0.
    effort: float = 0.


class ReadOnlyFixture:
    def __init__(self):
        self.t = 0.;self.last_tx_time = 0.;self.actions = [];self.frames = [Frame()]
        self.stats = SimpleNamespace(bad_values=0, link_errors=0, device_messages_missed=0)
        self.parser = SimpleNamespace(stats=SimpleNamespace(errors=0))
    def now(self):return self.t
    def sleep(self, seconds):self.t += seconds
    def connect(self, **kwargs):
        self.actions.append("HELLO")
        @dataclass
        class Hello:
            state: int = 1
            speed_source: str = "mt6701"
        return Hello()
    def ping(self):self.actions.append("PING");self.last_tx_time = self.t
    def poll(self, **kwargs):return self.frames


def test_collector_only_handshakes_and_pings_and_stops_at_deadline():
    io = ReadOnlyFixture();captured = []
    report = collect_readonly(io, .6, captured.append, clock=io.now, sleep=io.sleep)
    assert .6 <= io.t < .61 and len(captured) == report["frames"]
    assert set(io.actions) == {"HELLO", "PING"}


def test_collector_refuses_active_board_or_missing_frames():
    io = ReadOnlyFixture();io.frames = [Frame(state=3)]
    with pytest.raises(ValueError, match="không còn"):
        collect_readonly(io, 2., lambda _:None, clock=io.now, sleep=io.sleep)
    io = ReadOnlyFixture();io.frames = []
    with pytest.raises(ValueError, match="1 s"):
        collect_readonly(io, 2., lambda _:None, clock=io.now, sleep=io.sleep)


def test_startup_crc_is_preserved_separately_from_acquisition_errors():
    io = ReadOnlyFixture()
    io.parser.stats.errors = 1
    report = collect_readonly(io, .6, lambda _:None, clock=io.now, sleep=io.sleep)
    assert report['parser_errors'] == 0 and report['startup_parser_errors'] == 1
    assert report['parser_errors_total'] == 1 and report['parser_errors_scope'] == 'after_handshake'


def test_new_crc_or_sequence_loss_during_capture_is_not_hidden():
    class ErrorDuringCapture(ReadOnlyFixture):
        injected = False
        def poll(self, **kwargs):
            if self.t > .2 and not self.injected:
                self.injected = True
                self.parser.stats.errors += 1
                self.stats.device_messages_missed += 1
            return super().poll(**kwargs)
    io = ErrorDuringCapture()
    io.parser.stats.errors = 1
    report = collect_readonly(io, .6, lambda _:None, clock=io.now, sleep=io.sleep)
    assert report['parser_errors'] == 1 and report['parser_errors_total'] == 2
    assert report['missed_messages'] == 1


@pytest.mark.parametrize("action", [P.Action.ARM, P.Action.DISARM, P.Action.CLEAR_FAULT])
def test_capture_wire_filter_cannot_send_actuator_requests(action):
    class Raw:
        def write(self, data):pytest.fail("Actuator request reached transport")
    guarded = MonitorPort(Raw(), binary=True)
    with pytest.raises(OSError):
        guarded.write(P.encode_frame(P.Request(1, 1, action)))
