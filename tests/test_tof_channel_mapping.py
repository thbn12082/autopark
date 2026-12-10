"""Physical channel identity, validity and health move together; no device IO."""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest
from autopark.transport.protocol import State, TelemetryFlag, TelemetryMsg
from autopark.transport.tof_channels import (IDENTITY_ORDER, LOGICAL_KEYS, channel_order_for_port,
                                            load_channel_order, validate_channel_order)
from autopark.transport.vehicle_io import SerialVehicleIO, VehicleTelemetry
from autopark.application.sensor_monitor import from_telemetry, sensor_pin_description
from autopark.perception.tof_overlay import build_tof_overlay


def wire(mask=0xff):
    return TelemetryMsg(1, 5, 1234, int(State.DISARMED), 0, 0,
        int(TelemetryFlag.STEER_VALID | TelemetryFlag.SPEED_VALID | TelemetryFlag.LINK_OK),
        4, 30, 77, -100, 0, 0, 0, 11, 22, 33, mask, (110, 220, 330, 440), 0, 0, 0)


def decode(msg, order=(3, 2, 0, 1), health=True):
    io = SerialVehicleIO(None, clock=lambda: 1., tof_channel_order=order)
    io.hello = SimpleNamespace(tof_health_supported=health)
    return io._telemetry_from_message(msg, 1.)


def test_real_position_map_and_pin_descriptions_match_cover_identification():
    assert load_channel_order() == (3, 2, 0, 1)
    assert [sensor_pin_description(k) for k in LOGICAL_KEYS] == [
        'XSHUT 3V3 · I²C 0x33', 'XSHUT GPIO18 · I²C 0x32',
        'XSHUT GPIO21 · I²C 0x30', 'XSHUT GPIO2 · I²C 0x31']


@pytest.mark.parametrize('missing', range(4))
def test_invalid_wire_sample_stays_invalid_at_its_actual_position(missing):
    msg = wire(0xff & ~(1 << missing))
    tel = decode(msg)
    expected = tuple(None if i == missing else msg.tof_mm[i]/1000 for i in (3, 2, 0, 1))
    assert tel.tof_m == expected
    assert tel.tof_healthy == (True,)*4


@pytest.mark.parametrize('unhealthy', range(4))
def test_health_failure_blocks_the_same_physical_channel(unhealthy):
    tel = decode(wire(0xff & ~(1 << (4+unhealthy))))
    k = (3, 2, 0, 1).index(unhealthy)
    assert tel.tof_healthy[k] is False and tel.tof_m[k] is None
    assert sum(tel.tof_healthy) == 3


def test_unknown_health_is_not_invented_and_other_telemetry_is_untouched():
    msg = wire()
    raw = VehicleTelemetry.from_message(msg, 1., 'esp32_vehicle')
    mapped = decode(msg, health=False)
    assert mapped.tof_m == (.44, .33, .11, .22)
    assert mapped.tof_healthy is None
    assert replace(mapped, tof_m=raw.tof_m) == raw
    assert decode(msg, IDENTITY_ORDER, health=False) == raw


def test_sensor_cards_and_fsd_arcs_receive_canonical_positions():
    tel = decode(wire())
    sample = from_telemetry(tel, 1., speed_source='mt6701')
    assert [r.value for r in sample.readings[:4]] == [440.,330.,110.,220.]
    frame = build_tof_overlay(sample.readings[:4], source='test', firmware='1.5', fresh=True)
    assert [(r.label,r.distance_mm) for r in frame.readings] == [
        ('Trước',440.),('Giữa đuôi',330.),('Góc đuôi trái',110.),('Góc đuôi phải',220.)]


def test_virtual_socket_boards_keep_canonical_inputs():
    assert channel_order_for_port('socket://127.0.0.1:5555') == IDENTITY_ORDER
    assert channel_order_for_port('COM7') == (3,2,0,1)
    assert channel_order_for_port('ssh://xe@192.0.2.1') == (3,2,0,1)


@pytest.mark.parametrize('bad', [[0,0,2,3],[0,1,2],[False,1,2,3],[0,1,2,4],None,'3201'])
def test_invalid_order_rejected_before_opening_a_port(monkeypatch,bad):
    monkeypatch.setattr(SerialVehicleIO,'_port_opener',lambda *a:pytest.fail('Opened port before checking mapping'))
    with pytest.raises(ValueError):SerialVehicleIO.open('COM7',tof_channel_order=bad)


def test_config_requires_canonical_names_and_version(tmp_path):
    p=tmp_path/'channels.json'
    p.write_text(json.dumps({'schema_version':1,'logical_order':['rear','front','left','right'],
                            'logical_to_wire':[3,2,0,1]}))
    with pytest.raises(ValueError):load_channel_order(p)


@pytest.mark.parametrize('raw_index,speed,logical_index', [(3,.1,0),(2,-.1,1)])
def test_stop_guard_uses_actual_front_or_rear_channel(raw_index,speed,logical_index):
    from autopark.safety.tof_guard import tof_danger
    ranges=[900]*4; ranges[raw_index]=50
    tel=decode(replace(wire(),tof_mm=tuple(ranges)))
    danger=tof_danger(tel.tof_m,speed,speed,.5)
    assert danger is not None and danger.sensor==logical_index


def test_real_port_factories_take_mapping_but_do_not_open_deferred_port(monkeypatch):
    transport=SimpleNamespace(close=lambda:None)
    opened=[]
    def opener(*args):
        def create():opened.append(args[0]);return transport
        return create
    monkeypatch.setattr(SerialVehicleIO,'_port_opener',opener)
    deferred=SerialVehicleIO.deferred('COM7')
    assert deferred.tof_channel_order==(3,2,0,1) and not opened
    live=SerialVehicleIO.open('ssh://xe@192.0.2.1')
    assert live.tof_channel_order==(3,2,0,1) and len(opened)==1
    live.close();deferred.close()
