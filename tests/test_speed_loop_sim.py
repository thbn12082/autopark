"""Thí nghiệm bậc tốc độ trong mô phỏng với mô hình MT6701 (autopark/simulation/speed_loop.py, 30/11/2026)."""
from __future__ import annotations

import pytest

from autopark.simulation import speed_loop as sl
from autopark.transport.vehicle_io import SimIOConfig, SimSensorConfig


@pytest.fixture(scope="module")
def results():
    variants = {v.key: v for v in sl.variants()}
    return {key: sl.run_step(variants[key], 0.10) for key in ("mach_ho", "kin_mt6701", "kin_mt6701_ff_kp")}


def test_mt6701_closed_loop_removes_steady_error_and_measures_true_speed(results):
    open_loop, closed = results["mach_ho"], results["kin_mt6701"]
    assert abs(open_loop.steady_error_mps) > 0.02                    # feedforward giả định lệch ESC mô phỏng
    assert abs(closed.steady_error_mps) < 0.005 and closed.steady_std_mps < 0.005 and not closed.fault
    assert abs(closed.measured_error_mps) < 0.005                    # số đo bo báo ≈ tốc độ thật


def test_raising_pi_gains_makes_the_loop_oscillate(results):
    """Trễ vòng (ESC 30 ms + cửa sổ đo 50 ms) không cho tăng hệ số: kp × 4, ki × 2 thì dao động rõ."""
    assert results["kin_mt6701_ff_kp"].steady_std_mps > 0.01


def test_sim_mt6701_config_round_trips_and_rejects_bad_values():
    cfg = SimIOConfig(sensors=SimSensorConfig(speed_model="mt6701", mt6701_noise_counts=3.0,
                                              mt6701_read_fail_prob=0.1))
    assert SimIOConfig.from_dict(cfg.to_dict()) == cfg
    with pytest.raises(ValueError, match="speed_model"):
        SimIOConfig(sensors=SimSensorConfig(speed_model="encoder"))
    with pytest.raises(ValueError, match="mt6701"):
        SimIOConfig(sensors=SimSensorConfig(mt6701_read_fail_prob=2.0))


def test_table_prints_every_column():
    variants = {v.key: v.label for v in sl.variants()}
    r = sl.run_step(sl.variants()[0], 0.05)
    text = sl.table([r], variants)
    assert "Mạch hở" in text and "sai số xác lập" in text and text.count("\n") == 2
