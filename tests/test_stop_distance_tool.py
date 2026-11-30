"""Công cụ đo quãng dừng và bản đồ ga (firmware/esp32_vehicle/tools/thu_quang_dung.py, 30/11/2026), chạy trên xe mô
phỏng có mô hình MT6701 và firmware ở chế độ chỉ đo như env nạp xe."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "firmware" / "esp32_vehicle" / "tools"))
import thu_quang_dung as tool  # noqa: E402

from autopark.domain.types import Pose, VehicleState  # noqa: E402
from autopark.storage.scenario_store import load_vehicle_config  # noqa: E402
from autopark.transport.protocol import TelemetryFlag  # noqa: E402
from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT, SimIOConfig, SimSensorConfig, SimVehicleIO  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]


class SimBoard:
    def __init__(self, firmware):
        vehicle = load_vehicle_config(PROJECT / "configs" / "vehicle_measured.json")
        cfg = SimIOConfig(firmware=firmware, sensors=SimSensorConfig(speed_model="mt6701"))
        self.io = SimVehicleIO(vehicle, cfg, start=VehicleState(Pose(0.0, 0.0, 0.0), 0.0, 0.0, 0.0))
        self.io.connect()
        self.io.wait_ready()

    def now(self):
        return self.io.now()

    def command(self, speed, steer):
        self.io.send(speed, steer)

    def arm(self):
        self.io.arm()

    def disarm(self):
        self.io.disarm()

    def pump(self, seconds):
        return [tool.Sample(t.device_time_ms, t.speed_mps, t.effort, bool(t.flags & TelemetryFlag.SPEED_LOOP_CLOSED))
                for t in self.io.advance(seconds)]


CAR_LIKE = replace(SIM_FIRMWARE_DEFAULT, close_speed_loop=False, max_accel_mm_s2=1500, max_decel_mm_s2=1500,
                   stop_decel_mm_s2=1500)


@pytest.fixture(scope="module")
def stops():
    runner = tool.Runner(SimBoard(CAR_LIKE))
    return {m: runner.stop_run(m, 0.15) for m in tool.METHODS}


def test_every_stop_method_reaches_standstill_and_losing_commands_takes_longer(stops):
    for method, r in stops.items():
        assert r.stop_time_s is not None and r.stop_distance_m > 0 and r.missing_samples == 0, method
        assert r.speed_at_event_mps > 0.1, method      # mạch hở: feedforward giả định chạy nhanh hơn lệnh (speed_loop)
    # ngừng gửi: lệnh cuối còn hạn 200 ms rồi bo mới giảm tốc
    assert stops["ngung_gui"].stop_time_s > stops["lenh_0"].stop_time_s + 0.1
    assert stops["ngung_gui"].stop_distance_m > stops["lenh_0"].stop_distance_m
    assert "3/3 lượt dừng" in tool.summarize(list(stops.values()))


def test_throttle_map_recovers_the_simulated_esc():
    rows = tool.Runner(SimBoard(CAR_LIKE)).throttle_map([0.05, 0.10, 0.15, 0.20])
    assert len(rows) == 4 and not any(closed for _, _, closed in rows)
    deadzone, k = tool.fit_throttle_map([(e, v) for e, v, _ in rows])
    assert deadzone == pytest.approx(150, abs=15) and k == pytest.approx(1063, rel=0.1)   # ESC mô phỏng: 150 ‰, 0,8 m/s


def test_analyse_stop_on_hand_made_samples():
    samples = [tool.Sample(t, v, 0.0, False) for t, v in
               [(1000, 0.2), (1100, 0.2), (1200, 0.1), (1300, None), (1400, 0.0), (1500, 0.0)]]
    r = tool.analyse_stop(samples, 1100, "lenh_0", 0.2)
    assert r.speed_at_event_mps == 0.2 and r.stop_time_s == pytest.approx(0.3) and r.missing_samples == 1
    # 0,1 s × 0,15 m/s, rồi bắc cầu qua khung thiếu: 0,2 s × 0,05 m/s
    assert r.stop_distance_m == pytest.approx(0.025)
    never = tool.analyse_stop(samples[:3], 1100, "lenh_0", 0.2)
    assert never.stop_time_s is None and never.stop_distance_m is None


def test_fit_ignores_capped_throttle_and_standing_points():
    points = [(150, 0.0), (200, 0.047), (250, 0.094), (250, 0.094), (250, 0.095)]
    deadzone, k = tool.fit_throttle_map(points)
    assert deadzone == pytest.approx(150, abs=3) and k == pytest.approx(1063, rel=0.05)
    assert tool.fit_throttle_map([(250, 0.09), (250, 0.09)]) is None
