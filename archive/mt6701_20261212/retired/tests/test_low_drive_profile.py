"""Commissioning profile: real protocol frames, synthetic inputs, no hardware."""
from dataclasses import replace
import json
from unittest.mock import Mock
import pytest
from autopark.transport.firmware_model import FirmwareConfig,FirmwareInputs,FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback,ManualClock
from autopark.transport.vehicle_io import SerialVehicleIO,VehicleIOError
from autopark.transport.protocol import State
from autopark.application.motion_bench import main

def make_link():
    clock=ManualClock()
    cfg=replace(FirmwareConfig(),fw_minor=5,boot_hold_ms=0,close_speed_loop=False,
                deadzone_comp_permille=0,ff_permille_per_mps=2000,max_effort_permille=80,stall_effort_permille=80)
    fw=FirmwareModel(cfg,now_ms=0)
    port=FirmwareSerialLoopback(fw,clock,inputs=lambda _:FirmwareInputs(speed_valid=True,steer_valid=True))
    return SerialVehicleIO(port,clock=clock),port,fw

def test_low_drive_requires_explicit_arm_and_cannot_send_without_grant():
    io,port,fw=make_link()
    try:
        hello=io.connect()
        assert hello.speed_source=='mt6701' and hello.low_drive_bench and not hello.sensor_only
        before=list(port.written)
        with pytest.raises(VehicleIOError,match='thử ga thấp'):io.arm()
        with pytest.raises(VehicleIOError,match='thử ga thấp'):io.send(.01,0)
        assert port.written==before
        port.advance(10)
        io.arm(allow_low_drive_bench=True)
        io.send(.01,0)
        port.advance(100)
        io.poll(block=False)
        assert io.latest().effort==.02
        io.stop()
        io.disarm()
        port.advance(100)
        io.poll(block=False)
        assert fw.state==State.DISARMED and io.latest().effort==0
        before=list(port.written)
        with pytest.raises(VehicleIOError,match='thử ga thấp'):io.send(.01,0)
        assert port.written==before
    finally:io.close()

def test_new_session_revokes_low_drive_arm_grant():
    io,port,fw=make_link()
    try:
        io.connect();port.advance(10);io.arm(allow_low_drive_bench=True)
        io.connect()
        before=list(port.written)
        with pytest.raises(VehicleIOError):io.arm()
        with pytest.raises(VehicleIOError):io.send(.005,0)
        assert port.written==before and fw.state==State.DISARMED
    finally:io.close()

@pytest.mark.parametrize('mode,mm,effort,pulse',[
    ('neutral',None,0,1500),('forward',1,2,1501),('forward',5,10,1505),
    ('forward',20,40,1520),('forward',50,80,1540),('reverse',5,-10,1495),('reverse',50,-80,1460)])
def test_dry_plan_shows_profile_and_requested_pwm_without_opening(mode,mm,effort,pulse,monkeypatch,capsys):
    monkeypatch.setattr(SerialVehicleIO,'open',Mock(side_effect=AssertionError('must stay offline')))
    args=['--profile','low-drive','--mode',mode]
    if mm is not None:args+=['--speed-mm-s',str(mm)]
    assert main(args)==0
    plan=json.loads(capsys.readouterr().out)
    assert not plan['opens_connection'] and plan['required_firmware']=='1.5'
    assert plan['expected_effort_permille']==effort and plan['requested_esc_us']==pulse
    assert plan['plan']['speed_abort_mps']==.15 and plan['plan']['validity_s']==.15

@pytest.mark.parametrize('args',[
    ['--mode','forward','--speed-mm-s','0'],['--mode','reverse','--speed-mm-s','-1'],
    ['--mode','forward','--speed-mm-s','51'],['--mode','neutral','--speed-mm-s','5'],
    ['--profile','low-drive','--mode','left']])
def test_invalid_bench_selection_never_opens_device(args,monkeypatch):
    opener=Mock(side_effect=AssertionError('invalid request opened device'))
    monkeypatch.setattr(SerialVehicleIO,'open',opener)
    with pytest.raises(SystemExit):main(args+['--execute','--wheels-raised','--pi','unused','--out','unused'])
    opener.assert_not_called()
