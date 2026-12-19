"""Đối chiếu khoảng chờ phản hồi ARM đầu lượt 08:34:27, không gửi lệnh."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from autopark.application.fsd_vehicle_link import FsdVehicleLink
from autopark.control import ControlStop
from autopark.transport.protocol import State, Fault


def initial_frame():
    tel = SimpleNamespace(state=State.ARMED, last_cmd_seq=3280, fault=Fault.NONE,
                          stamp=SimpleNamespace(t=468.052766, valid=True),
                          link_ok=True, estop_input=False, effort=0., speed_ref_mps=0.,
                          steer_rad=0., imu=SimpleNamespace(gyro_z_rad_s=0.))
    io = SimpleNamespace(now=lambda: 468.068110, latest=lambda: tel,
                         hello=SimpleNamespace(telemetry_period_s=.02))
    return SimpleNamespace(io=io, _run_cmd_seqs={3479,3480}, _running=True,
                           _first_track_at=468.048166, _running_seen=False,
                           _pending=[], _halted=False, refresh=Mock(),
                           params=SimpleNamespace(max_state_age_s=.1))


def test_cho_bo_tra_dung_so_lenh_dau_tien():
    link = initial_frame()
    tel = link.io.latest()
    def receive():
        tel.state = State.RUNNING
        tel.last_cmd_seq = 3479
        tel.stamp.t = 468.069
        link.io.now = lambda: 468.070
    link.refresh.side_effect = receive
    FsdVehicleLink._await_first_running(link, 468.090)
    link.refresh.assert_called_once()
    assert FsdVehicleLink._waiting_feedback(link) is tel


@pytest.mark.parametrize('case', ['old', 'seen', 'imu', 'fault', 'expired', 'new_seq', 'moving'])
def test_khong_cho_them_khi_khong_dung_pha(case):
    link = initial_frame()
    tel = link.io.latest()
    if case == 'old':
        tel.stamp.t -= .5
    if case == 'seen':
        link._running_seen = True
    if case == 'imu':
        tel.imu = None
    if case == 'fault':
        tel.fault = 999
    if case == 'new_seq':
        tel.last_cmd_seq = 3479
    if case == 'moving':
        tel.effort = -.1
    FsdVehicleLink._await_first_running(link, 468.06 if case == "expired" else 468.090)
    link.refresh.assert_not_called()
    with pytest.raises(ControlStop):
        FsdVehicleLink._waiting_feedback(link)


def test_stop_trong_luc_cho_luon_thang():
    link = initial_frame()
    link.refresh.side_effect = lambda: link._pending.append("STOP")
    with pytest.raises(ControlStop) as error:
        FsdVehicleLink._await_first_running(link, 468.090)
    assert error.value.code == "C1_WAIT_EVENT"
