"""Kiểm công cụ đối chứng bằng log nhỏ và bo mô phỏng, không dùng thiết bị."""
import json

import pytest

from tools.evaluate_startup_taper import replay_first_change, simulate_case


def test_replay_does_not_use_feedback_after_first_changed_command(tmp_path):
    events = [
        dict(kind='command', host_io_time_s=0., speed_mps=.045),
        *[event for i,t in enumerate((.10,.12,.14,.16)) for event in (
            dict(kind='telemetry',phase='pulse',host_io_time_s=t,stamp=dict(t=t),speed_mps=.006,
                 device_time_ms=round(t*1000),sequence=i+1,state=3,speed_ref_mps=.045),
            dict(kind='command',host_io_time_s=t,speed_mps=.045))],
        # Sau lệnh mới, tốc độ gốc không còn là kết quả của ứng viên. Dữ liệu
        # cố ý thiếu tốc độ ở đây phải không được sử dụng để tính tiếp.
        dict(kind='telemetry', phase='pulse', host_io_time_s=.2, speed_mps=None),
        dict(kind='stop', host_io_time_s=.24),
    ]
    (tmp_path/'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events), encoding='utf-8')
    (tmp_path/'result.json').write_text(json.dumps(dict(
        plan=dict(speed_mps=.045, duration_s=.3, speed_abort_mps=.15, max_age_s=.25),
        prediction_horizon_s=.02)), encoding='utf-8')
    result = replay_first_change(tmp_path)
    assert result['first_change']['elapsed_s'] == .16
    assert result['first_change']['command_mps'] == .03
    assert result['simulated_peak_from_replay'] is None and not result['physical_capture']


def test_replay_stops_when_old_log_lowers_ga_before_new_confirmation(tmp_path):
    events=[dict(kind='command',host_io_time_s=0.,speed_mps=.045),
            dict(kind='telemetry',phase='pulse',host_io_time_s=.1,stamp=dict(t=.1),
                 speed_mps=.018,device_time_ms=100,sequence=1,state=3,speed_ref_mps=.045),
            dict(kind='command',host_io_time_s=.101,speed_mps=.035),
            dict(kind='telemetry',phase='pulse',host_io_time_s=.12,speed_mps=None),
            dict(kind='stop',host_io_time_s=.6)]
    (tmp_path/'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
    (tmp_path/'result.json').write_text(json.dumps(dict(plan=dict(speed_mps=.045,duration_s=.6,
        speed_abort_mps=.15,max_age_s=.25),hold_stability_check=True,prediction_horizon_s=.02)),encoding='utf-8')
    result=replay_first_change(tmp_path,.035)
    assert result['first_change']['command_mps']==.045
    assert result['first_change']['difference']=='command'
    assert result['first_change']['startup_confirmation']['samples']==1


@pytest.mark.parametrize('direction', [-1, 1])
@pytest.mark.parametrize('hold', [None, 30])
def test_firmware_protocol_simulation_reaches_pulse_and_cleans_up(direction, hold):
    result = simulate_case((40, 20, 2., 1.5), direction, hold)
    assert result['report']['arm_attempted'] and result['commands']
    assert result['truth_peak_mps'] > 0
    assert result['command_and_cleanup_invariants_ok']
    assert not result['physical_acceptance']


def test_deadzone_model_times_out_instead_of_ramping_or_retrying():
    result = simulate_case((110, 20, 2., 1.5), 1, 30)
    assert result['report']['taper_stop_reason'] == 'startup_timeout'
    assert not result['report']['ok'] and result['truth_peak_mps'] == 0
    assert result['command_and_cleanup_invariants_ok']


def test_delayed_model_can_still_exceed_measured_limit_after_stop():
    # Giữ ca phản ví dụ: chốt trên laptop không phải bảo đảm đỉnh thật với mọi trễ.
    result = simulate_case((40, 150, 10., 3.), 1, 30)
    assert result['truth_peak_mps'] > .15
    assert not result['report']['ok'] and result['command_and_cleanup_invariants_ok']
