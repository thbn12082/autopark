r"""Thí nghiệm bậc tốc độ trong mô phỏng (thêm 30/11/2026): vòng PI của firmware với số đo MT6701 có ổn không?

    .venv\Scripts\python.exe -X utf8 -m autopark.simulation.speed_loop [--toc-do 0.10 0.20] [--csv runs\speed_loop]

Mỗi phương án chạy xe mô phỏng (`SimVehicleIO`: firmware tham chiếu Python, ESC có trễ và vùng chết, xe động học) với
lệnh bậc: đứng yên 0,5 s → giữ `v` trong 3 s → về 0 trong 1,5 s. Đo trên tốc độ THẬT của xe mô phỏng:

- vượt quá (%): (đỉnh − v) / v;
- thời gian lên: từ lúc ra lệnh tới khi đạt 90 % v;
- sai số xác lập và độ dao động: trung bình và độ lệch chuẩn của (tốc độ − v) trong 1 s cuối của bậc;
- lỗi chốt (STALL...) nếu có.

Mọi tham số cơ cấu chấp hành (vùng chết ESC 150 ‰, 0,8 m/s ở ga tối đa, trễ 30 ms) là GIẢ ĐỊNH của mô phỏng; kết quả chỉ
cho biết vòng PI với hệ số hiện tại có dao động hay không khi số đo đi qua MT6701 (lượng tử 14 bit, cửa sổ 50 ms), không
thay được lần thử trên xe.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, replace
import math
from pathlib import Path
import statistics
import sys

from autopark.domain.types import Pose, VehicleState
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.firmware_model import FirmwareConfig
from autopark.transport.protocol import Fault, State
from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT, SimIOConfig, SimSensorConfig, SimVehicleIO

PROJECT = Path(__file__).resolve().parents[2]
VEHICLE = PROJECT / "configs" / "vehicle_measured.json"
SEND_S = 0.02                      # laptop gửi lệnh 50 lần/giây như tab Lái tay
HOLD_S, SETTLE_S, STOP_S, LEAD_S = 3.0, 1.0, 1.5, 0.5
# Dốc tốc độ đặt của env nạp xe esp32s3_16mb_pwm (AP_MAX_ACCEL_MM_S2 ...)
CAR_RAMPS = dict(max_accel_mm_s2=1500, max_decel_mm_s2=1500, stop_decel_mm_s2=1500)
# Feedforward khớp cơ cấu chấp hành mô phỏng: effort = 150 + 1063 ‰ × v (= 850 ‰ / 0,8 m/s)
FF_MATCHED = dict(deadzone_comp_permille=150, ff_permille_per_mps=1063)


@dataclass(frozen=True)
class Variant:
    key: str
    label: str
    firmware: FirmwareConfig
    sensors: SimSensorConfig


def variants() -> list[Variant]:
    fw = replace(SIM_FIRMWARE_DEFAULT, **CAR_RAMPS)
    mt = SimSensorConfig(speed_model="mt6701")
    return [
        Variant("mach_ho", "Mạch hở (chưa có cảm biến)", fw, SimSensorConfig(speed_available=False)),
        Variant("chi_do", "MT6701, chỉ đo (env nạp xe hiện tại)", replace(fw, close_speed_loop=False), mt),
        Variant("kin_ly_tuong", "Vòng kín, cảm biến lý tưởng (nhiễu 10 mm/s, trễ 20 ms)", fw, SimSensorConfig()),
        Variant("kin_mt6701", "Vòng kín, MT6701 (14 bit, cửa sổ 50 ms)", fw, mt),
        Variant("kin_mt6701_loi", "Vòng kín, MT6701, 5 % lần đọc lỗi, nhiễu 4 số đếm", fw,
                replace(mt, mt6701_noise_counts=4.0, mt6701_read_fail_prob=0.05)),
        # Feedforward khớp ESC (vùng chết 150 ‰, 0,8 m/s ở ga tối đa) như sau khi đo bản đồ ga bằng chế độ chỉ đo
        Variant("kin_mt6701_ff", "Vòng kín, MT6701, feedforward đã chỉnh theo ESC", replace(fw, **FF_MATCHED), mt),
        Variant("kin_mt6701_ff_kp", "Vòng kín, MT6701, feedforward đã chỉnh, kp × 4, ki × 2",
                replace(fw, **FF_MATCHED, kp_permille_per_mps=2000, ki_permille_per_m=8000), mt),
        Variant("kin_mt6701_ff_doc", "Vòng kín, MT6701, feedforward đã chỉnh, dốc 400 mm/s²",
                replace(fw, **FF_MATCHED, max_accel_mm_s2=400, max_decel_mm_s2=800, stop_decel_mm_s2=800), mt),
    ]


@dataclass
class StepResult:
    variant: str
    target_mps: float
    overshoot_pct: float
    rise_s: float | None
    steady_error_mps: float
    steady_std_mps: float
    measured_error_mps: float | None    # sai số của số đo bo báo so với tốc độ thật (trung bình, 1 s cuối)
    stop_s: float | None                # từ lúc lệnh về 0 tới khi xe thật dưới 5 mm/s
    fault: str
    trace: list[tuple[float, float, float | None, float, float]]   # t, thật, đo, đặt, effort


def run_step(variant: Variant, target: float, *, seed: int = 0) -> StepResult:
    vehicle = load_vehicle_config(VEHICLE)
    vehicle = replace(vehicle, max_speed=max(vehicle.max_speed, target * 1.5))
    cfg = SimIOConfig(firmware=replace(variant.firmware, max_speed_mm_s=max(variant.firmware.max_speed_mm_s,
                                                                            int(target * 1500))),
                      sensors=variant.sensors, seed=seed)
    io = SimVehicleIO(vehicle, cfg, start=VehicleState(Pose(0.0, 0.0, 0.0), 0.0, 0.0, 0.0))
    io.connect()
    io.wait_ready()                      # bo giữ BOOT 1 s sau khởi động
    io.arm()
    trace: list = []
    t = 0.0
    total = LEAD_S + HOLD_S + STOP_S
    while t < total - 1e-9:
        command = target if LEAD_S <= t < LEAD_S + HOLD_S else 0.0
        io.send(command, 0.0)
        io.advance(SEND_S)
        t = round(t + SEND_S, 6)
        latest = io.latest()
        trace.append((t, io.truth.speed, None if latest is None else latest.speed_mps, command,
                      0.0 if latest is None else latest.effort))
    fault = Fault(io.firmware.fault).name if io.firmware.state == State.FAULT else ""
    io.close()

    hold = [row for row in trace if LEAD_S < row[0] <= LEAD_S + HOLD_S]
    peak = max(row[1] for row in hold)
    rise = next((row[0] - LEAD_S for row in hold if row[1] >= 0.9 * target), None)
    steady = [row for row in hold if row[0] > LEAD_S + HOLD_S - SETTLE_S]
    errors = [row[1] - target for row in steady]
    measured = [row[2] - row[1] for row in steady if row[2] is not None]
    after = [row for row in trace if row[0] > LEAD_S + HOLD_S]
    stop = next((row[0] - LEAD_S - HOLD_S for row in after if abs(row[1]) < 0.005), None)
    return StepResult(variant.key, target, 100.0 * max(0.0, peak - target) / target, rise,
                      statistics.fmean(errors), statistics.pstdev(errors),
                      statistics.fmean(measured) if measured else None, stop, fault, trace)


def _fmt(value, spec: str, missing: str = "—") -> str:
    return missing if value is None else format(value, spec)


def table(results: list[StepResult], labels: dict[str, str]) -> str:
    head = ("Phương án", "v đặt", "vượt quá", "lên 90 %", "sai số xác lập", "dao động (σ)", "số đo − thật", "dừng",
            "lỗi")
    rows = [head]
    for r in results:
        rows.append((labels[r.variant], f"{r.target_mps:.2f} m/s", f"{r.overshoot_pct:.0f} %",
                     _fmt(r.rise_s, ".2f") + (" s" if r.rise_s is not None else ""),
                     f"{r.steady_error_mps * 1000:+.0f} mm/s", f"{r.steady_std_mps * 1000:.1f} mm/s",
                     _fmt(None if r.measured_error_mps is None else r.measured_error_mps * 1000, "+.0f")
                     + (" mm/s" if r.measured_error_mps is not None else ""),
                     _fmt(r.stop_s, ".2f") + (" s" if r.stop_s is not None else ""), r.fault or "—"))
    widths = [max(len(row[i]) for row in rows) for i in range(len(head))]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)) for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--toc-do", type=float, nargs="+", default=[0.10, 0.20])
    parser.add_argument("--csv", type=Path, default=None, help="thư mục ghi vết từng lần chạy")
    args = parser.parse_args(argv)
    if any(not 0 < v <= 0.6 for v in args.toc_do):
        parser.error("--toc-do trong (0, 0.6] m/s")
    vs = variants()
    labels = {v.key: v.label for v in vs}
    results = [run_step(v, target) for target in args.toc_do for v in vs]
    print(table(results, labels))
    if args.csv:
        args.csv.mkdir(parents=True, exist_ok=True)
        for r in results:
            path = args.csv / f"{r.variant}_{r.target_mps:.2f}.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["t_s", "toc_do_that_mps", "toc_do_do_mps", "toc_do_dat_mps", "effort"])
                writer.writerows(r.trace)
        print(f"\nVết từng lần chạy: {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
