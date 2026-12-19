"""Bản chạy trực tiếp không cần tốc độ đo; ga không được gắn nhãn vận tốc thực."""
from dataclasses import replace
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from autopark.transport.firmware_model import FirmwareConfig,FirmwareInputs,FirmwareModel
from autopark.transport.loopback import FirmwareSerialLoopback,ManualClock
from autopark.transport.vehicle_io import SerialVehicleIO,SPEED_SOURCE_NONE
from autopark.transport.protocol import State
from autopark.ui.car_connection import CarConnection
from autopark.ui.manual_drive import ManualDriveWindow


def test_real_protocol_manual_page_drives_without_speed_feedback():
    app=QApplication.instance() or QApplication([])
    clock=ManualClock()
    cfg=replace(FirmwareConfig(),fw_minor=11,boot_hold_ms=0,max_speed_mm_s=250,
        max_steer_mrad=450,max_accel_mm_s2=1500,max_decel_mm_s2=1500,stop_decel_mm_s2=1500,
        ff_permille_per_mps=1000,deadzone_comp_permille=0,max_effort_permille=250,
        close_speed_loop=False,require_speed_feedback=False,max_motion_ms=0)
    fw=FirmwareModel(cfg,now_ms=0)
    port=FirmwareSerialLoopback(fw,clock,inputs=lambda _:FirmwareInputs(speed_valid=False,steer_valid=True))
    io=SerialVehicleIO(port,clock=clock,telemetry_period_ms=20)
    connection=CarConnection(auto_tick=False,clock=clock)
    page=None
    try:
        hello=io.connect();port.advance(40);io.poll(block=False)
        assert hello.manual_drive and hello.speed_source==SPEED_SOURCE_NONE
        assert io.latest().speed_mps is None
        connection.io=io;connection.mode='pi'
        page=ManualDriveWindow(connection);page.timer.stop()
        assert page.speed.maximum()==100 and page.speed_label.text()=='80%'
        assert page.drive.speed_mps==pytest.approx(.2)
        assert page.speed.singleStep() == page.speed.pageStep() == page.speed.tickInterval() == 10
        for value in range(101):
            page.speed.setValue(value)
            chosen = (value+9)//10*10
            assert page.speed.value() == chosen
            assert page.speed_label.text() == f"{chosen}%"
            assert page.drive.speed_mps == pytest.approx(.25*chosen/100)
        page.speed.setValue(80)
        assert connection.arm()
        port.advance(20);connection.tick()
        page.set_key(Qt.Key.Key_Space,True)
        for _ in range(100):
            port.advance(20);connection.tick()
        assert fw.state==State.RUNNING and fw.effort_permille==200
        assert io.latest().speed_mps is None
        page.set_key(Qt.Key.Key_Space,False)
        for _ in range(12):
            port.advance(20);connection.tick()
        assert fw.effort_permille==0
        page.emergency_stop();port.advance(200);io.poll(block=False)
        assert fw.state==State.DISARMED and fw.effort_permille==0
    finally:
        if page is not None:page.close()
        connection.shutdown()


def test_no_sensor_does_not_become_zero_measured_speed():
    from autopark.application.sensor_monitor import sensor_keys,SENSOR_KEYS
    assert sensor_keys(SPEED_SOURCE_NONE)==SENSOR_KEYS
    assert SENSOR_KEYS == ("bno085",)  # Cấu hình 1.13 đã bỏ các mắt ToF.
