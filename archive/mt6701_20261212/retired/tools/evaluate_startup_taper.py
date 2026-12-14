"""Phát lại quyết định hạ ga và quét mô hình giả định, hoàn toàn ngoại tuyến.

Không gọi SerialVehicleIO, không nạp firmware. Log thật chỉ dùng đến lần đầu
quyết định mới khác lệnh cũ; không dùng phần sau để suy đỉnh tốc độ giả định.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import hashlib
import itertools
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from autopark.application.motion_bench import HoldBenchStep, ThresholdBenchStep, execute_step
from autopark.control.startup_taper import HoldCheckTaperPlan, StartupTaper, StartupTaperPlan
from autopark.safety.speed_guard import SpeedGuard
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import (
    SIM_FIRMWARE_DEFAULT, SimActuatorConfig, SimIOConfig, SimSensorConfig, SimVehicleIO,
)


def replay_first_change(folder: Path, hold_magnitude: float = .03) -> dict:
    """Dừng tại điểm rẽ đầu tiên: dữ liệu sau đó thuộc lệnh cũ, không thuộc ứng viên."""
    log_path = folder/'events.jsonl'
    data = log_path.read_bytes()
    events = [json.loads(line) for line in data.decode('utf-8').splitlines()]
    original = json.loads((folder/'result.json').read_text(encoding='utf-8'))
    plan = original['plan']
    start = next(e['host_io_time_s'] for e in events if e['kind'] == 'command')
    direction = 1 if plan['speed_mps'] > 0 else -1
    taper_type=HoldCheckTaperPlan if original.get('hold_stability_check') else StartupTaperPlan
    taper_plan=taper_type(direction*hold_magnitude)
    taper = StartupTaper(plan['speed_mps'], plan['duration_s'], taper_plan)
    guard = SpeedGuard(plan['speed_abort_mps'], horizon_s=original['prediction_horizon_s'],
                       max_gap_s=plan['max_age_s'])
    latest = None
    decision = None
    for event in events:
        t = event['host_io_time_s']
        if t < start:
            continue
        if event['kind'] in ('stop', 'disarm'):
            break
        if t-start >= taper_plan.startup_timeout_s and not taper.confirmation['confirmed']:
            decision=dict(kind='startup_timeout',host_io_time_s=t,elapsed_s=t-start,
                          command_mps=0.,startup_confirmation=taper.confirmation)
            break  # Không dùng dữ liệu sau hạn đề để mô tả phản hồi của chính sách mới.
        if event['kind'] == 'telemetry' and event['phase'] == 'pulse':
            latest = event
        elif event['kind'] != 'command':
            continue
        if latest is None:
            continue
        prediction = guard.observe(speed_mps=latest['speed_mps'], device_time_ms=latest['device_time_ms'],
                                   received_at_s=latest['stamp']['t'], now_s=t, sequence=latest['sequence'])
        if prediction.should_stop:
            decision = dict(kind='guard_stop', host_io_time_s=t, elapsed_s=t-start,
                            prediction=asdict(prediction))
            break
        reduced = taper.update(elapsed_s=t-start, measured_speed_mps=latest['speed_mps'],
                               sequence=latest['sequence'],device_time_ms=latest['device_time_ms'],
                               drive_active=latest.get('state')==int(State.RUNNING) and
                                   abs(latest.get('speed_ref_mps',0.)-plan['speed_mps'])<1e-9)
        if reduced.stage=='stopped':
            decision=dict(kind='candidate_stop',host_io_time_s=t,elapsed_s=t-start,**asdict(reduced))
            break
        if event['kind']=='command':
            remaining=plan['duration_s']-(t-start)
            if reduced.stage=='starting':remaining=min(remaining,taper_plan.startup_timeout_s-(t-start))
            validity=min(plan.get('validity_s',.15),int((remaining+1e-9)*1000)/1000)
            difference=('command' if abs(event['speed_mps']-reduced.command_mps)>1e-9 else
                        'validity' if 'validity_s' in event and abs(event['validity_s']-validity)>1e-9 else None)
            if difference:
                decision = dict(kind='different_command_decision',difference=difference,
                                host_io_time_s=t,elapsed_s=t-start,measured_speed_mps=latest['speed_mps'],
                                startup_confirmation=taper.confirmation,**asdict(reduced))
                break
    original_stop = next(e['host_io_time_s'] for e in events if e['kind'] == 'stop')
    return dict(source=str(folder), source_sha256=hashlib.sha256(data).hexdigest(),
                first_change=decision, recorded_stop_s=original_stop,
                lead_to_recorded_stop_s=None if decision is None else original_stop-decision['host_io_time_s'],
                simulated_peak_from_replay=None, physical_capture=False,
     note='Dừng ở khác biệt lệnh/hạn lệnh đầu tiên hoặc chốt dừng; không suy tốc độ sau khác biệt. Log cũ thiếu validity không kiểm được khác biệt hạn lệnh.')


def simulate_case(plant: tuple, direction: int, hold_mm_s: int | None, *, check_hold=False) -> dict:
    """Chạy đúng application, giao thức và firmware tham chiếu; cơ cấu vẫn giả định."""
    deadzone, delay, full_speed, acceleration = plant
    if check_hold and (direction != 1 or hold_mm_s is None):
        raise ValueError('Mô phỏng kiểm duy trì cần chiều tiến và mức duy trì')
    vehicle = load_vehicle_config(ROOT/'configs/vehicle_measured.json')
    truth_vehicle = replace(vehicle, max_speed=1., max_accel=acceleration, max_decel=acceleration)
    firmware = replace(SIM_FIRMWARE_DEFAULT, fw_minor=6, boot_hold_ms=0, close_speed_loop=False,
                       max_steer_mrad=round(vehicle.max_steer*1000), require_speed_feedback=True,
                       max_accel_mm_s2=1500, max_decel_mm_s2=1500, stop_decel_mm_s2=1500,
                       deadzone_comp_permille=0, ff_permille_per_mps=2000, max_effort_permille=120,
                       stall_effort_permille=120)
    config = SimIOConfig(firmware=firmware, seed=7,
                        actuator=SimActuatorConfig(latency_ms=delay, effort_deadzone_permille=deadzone,
                                                  speed_at_full_effort_mps=full_speed),
                        sensors=SimSensorConfig(speed_model='mt6701', mt6701_um_per_rev=220980,
                                                mt6701_noise_counts=1.5))
    inner = SimVehicleIO(truth_vehicle, config, telemetry_period_ms=20)

    class Buffered:
        """Giữ mọi mẫu advance trả về cho poll, không làm rơi gói trong bài thử."""

        def __init__(self):
            self.pending = []
            self.truth_peak = 0.

        def __getattr__(self, name):
            return getattr(inner, name)

        def poll(self, **kwargs):
            batch, self.pending = self.pending + inner.poll(**kwargs), []
            return batch

        def sleep(self, seconds):
            for _ in range(round(seconds/.01)):
                self.pending.extend(inner.advance(.01))
                self.truth_peak = max(self.truth_peak, abs(inner.truth.speed))

    io = Buffered()
    records = []
    taper_type = HoldCheckTaperPlan if check_hold else StartupTaperPlan
    taper = None if hold_mm_s is None else taper_type(direction*hold_mm_s/1000.)
    step = (HoldBenchStep if check_hold else ThresholdBenchStep)(direction*.045)
    report = execute_step(io, vehicle, step, require_threshold=True,
                          taper_plan=taper, clock=io.now, sleep=io.sleep,
                          record=lambda row: records.append(dict(host_io_time_s=io.now(), **row)))
    commands = [r for r in records if r['kind'] == 'command']
    stop_index = next((i for i, r in enumerate(records) if r['kind'] == 'stop'), len(records))
    no_restart = all(r['kind'] != 'command' for r in records[stop_index:])
    magnitudes = [abs(r['speed_mps']) for r in commands]
    monotone = all(b <= a for a, b in zip(magnitudes, magnitudes[1:]))
    deadline_ok = all(r['host_io_time_s']-commands[0]['host_io_time_s']+r['validity_s'] <= step.duration_s+1e-9
                      for r in commands)
    if check_hold:
        deadline_ok = deadline_ok and all(
            r['host_io_time_s']-commands[0]['host_io_time_s']+r['validity_s'] <= .22+1e-9
            for r in commands if r['throttle_stage']=='starting')
    invariants = (no_restart and monotone and deadline_ok and all(x <= .045 for x in magnitudes)
                  and report['stopped_confirmed'] and inner.firmware.state == State.DISARMED
                  and inner.latest().effort == 0)
    return dict(variant='constant' if hold_mm_s is None else f'hold_{hold_mm_s}', direction=direction,
                plant_assumptions=dict(deadzone_permille=deadzone, actuator_delay_ms=delay,
                                       full_effort_speed_mps=full_speed, acceleration_mps2=acceleration),
                report=report, commands=commands, truth_peak_mps=io.truth_peak,
                command_and_cleanup_invariants_ok=invariants, physical_acceptance=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--check-hold', action='store_true', help='Quét riêng bước duy trì 600 ms, mức đầu 45 và mức giữ được chọn')
    parser.add_argument('--hold-speed-mm-s', type=int, choices=(30,35), default=30,
                        help='Mức duy trì mô phỏng được chọn trước; không chọn mức trên xe từ kết quả giả định')
    parser.add_argument('--replay', type=Path,
                        default=ROOT/'runs/bench50hz_20261211_211145/forward_1455_01')
    args = parser.parse_args(argv)
    if not args.check_hold and args.hold_speed_mm_s != 30:
        parser.error('--hold-speed-mm-s 35 cần --check-hold')
    args.out.mkdir(parents=True, exist_ok=False)
    replay = replay_first_change(args.replay, args.hold_speed_mm_s/1000.)
    (args.out/'replay.json').write_text(json.dumps(replay, ensure_ascii=False, indent=2), encoding='utf-8')
    results = []
    plants = itertools.product((40, 70, 95, 110), (20, 80, 150), (2., 6., 10.), (1.5, 3.))
    choices = [(1,args.hold_speed_mm_s)] if args.check_hold else list(itertools.product((-1,1),(None,20,30,40)))
    total = 72*len(choices)
    with (args.out/'cases.jsonl').open('x', encoding='utf-8', buffering=1) as stream:
        for plant in plants:
            for direction, hold in choices:
                result = simulate_case(plant, direction, hold, check_hold=args.check_hold)
                results.append(result)
                stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False)+'\n')
            if len(results) % 72 == 0:
                print(f'Đã kiểm {len(results)}/{total} ca mô hình', flush=True)
    summary = {}
    for variant in sorted({r['variant'] for r in results}):
        group = [r for r in results if r['variant'] == variant]
        summary[variant] = dict(cases=len(group), diagnostic_ok=sum(r['report']['ok'] for r in group),
                               steady_window_pass=sum(r['report'].get('hold_stability',{}).get('steady_window_pass',False) for r in group),
                               hold_response_observed=sum(r['report'].get('holding_response_observed', False) for r in group),
                               startup_timeout=sum(r['report'].get('taper_stop_reason') == 'startup_timeout' for r in group),
                               predictive_stop=sum('anticipatory_stop' in r['report'] for r in group),
                               max_truth_peak_mps=max(r['truth_peak_mps'] for r in group))
    result = dict(case_count=len(results), summary=summary, physical_capture=False, check_hold=args.check_hold,
                  model_assumptions_not_calibrated=True,
                  command_and_cleanup_invariant_failures=sum(not r['command_and_cleanup_invariants_ok'] for r in results),
                  note='Đạt cửa sổ chẩn đoán ngắn không phải bám tốc độ có tải; không chọn bảng ga từ mô hình giả định.')
    (args.out/'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 1 if result['command_and_cleanup_invariant_failures'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
