"""Đối chiếu thời điểm khởi động/hạ ga từ log, không mở I/O hoặc phát lại lệnh.

Thời gian nhận/gửi dùng đồng hồ laptop; khoảng giữa các mẫu chỉ dùng đồng hồ
ESP32. Không quy giờ nhận mẫu đầu thành độ trễ cơ khí, không suy tốc độ sau
một chính sách điều khiển khác chưa đo. Mỗi đầu vào được giữ hash để truy vết.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def delta_ms(new: int, old: int) -> int:
    """Khoảng thời gian bo có tràn uint32; từ chối đồng hồ đi lùi."""
    delta=(new-old)&0xffffffff
    if delta>=0x80000000:
        raise ValueError('Đồng hồ ESP32 đi lùi trong bản ghi')
    return delta


def analyse_trial(folder: Path, label: str) -> dict:
    """Trích các mốc đã quan sát; không nội suy thời điểm cơ cấu thực sự chuyển."""
    paths=[folder/'events.jsonl',folder/'result.json']
    events=[json.loads(x) for x in paths[0].read_text(encoding='utf-8').splitlines()]
    result=json.loads(paths[1].read_text(encoding='utf-8'))
    commands=[x for x in events if x['kind']=='command' and x.get('enable',True)]
    telemetry=[x for x in events if x['kind']=='telemetry']
    pulse=[x for x in telemetry if x.get('phase')=='pulse']
    start=commands[0]['host_io_time_s'] if commands else None
    launch=result['plan']['speed_mps']
    direction=1 if launch>=0 else -1
    taper=result.get('taper_plan')
    hold=None if taper is None else taper['hold_speed_mps']
    moving=[x for x in pulse if x.get('speed_mps') is not None and direction*x['speed_mps']>.005]
    full=[x for x in pulse if math.isclose(x['speed_ref_mps'],launch,abs_tol=1e-9)
          and math.isclose(x['effort'],launch*2,abs_tol=1e-9)]
    held=[] if hold is None else [x for x in pulse if
        math.isclose(x['speed_ref_mps'],hold,abs_tol=1e-9) and math.isclose(x['effort'],hold*2,abs_tol=1e-9)]
    lower_command=None if hold is None else next((x for x in commands if math.isclose(x['speed_mps'],hold,abs_tol=1e-9)),None)
    decision=next((x for x in events if x['kind']=='throttle_decision' and x.get('stage')=='holding'),None)
    trigger=None if decision is None else next((x for x in pulse if x['sequence']==decision['sample_sequence']),None)
    before_lower=[] if lower_command is None else [x for x in pulse if x['host_io_time_s']<=lower_command['host_io_time_s']]
    # Các mẫu còn mang ga khởi động sau yêu cầu hạ ga vẫn là dữ liệu có trễ,
    # không được dùng để nói lệnh thấp đã tác động ngay từ giờ laptop gửi.
    last_high_before_echo=None if not held else next((x for x in reversed(full)
        if ((held[0]['device_time_ms']-x['device_time_ms'])&0xffffffff)<0x80000000),None)
    near_zero=[]
    for row in reversed(held):
        if row['speed_mps'] is not None and abs(row['speed_mps'])<=.005:
            near_zero.append(row)
        else: break
    near_zero.reverse()
    elapsed=lambda e: None if e is None or start is None else (e['host_io_time_s']-start)*1000
    stop=next((x for x in events if x['kind']=='stop'),None)
    nonzero=[x for x in telemetry if x['speed_mps'] is not None and abs(x['speed_mps'])>.005]
    anchor=full[0]['device_time_ms'] if full else (pulse[0]['device_time_ms'] if pulse else 0)
    def signed_board_elapsed(row):
        delta=(row['device_time_ms']-anchor)&0xffffffff
        return delta if delta<0x80000000 else delta-0x100000000
    return dict(label=label,folder=str(folder),source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        firmware=result.get('hello',{}).get('firmware_version'),period_ms=round(result.get('hello',{}).get('telemetry_period_s',.05)*1000),
        launch_command_mps=launch,hold_command_mps=hold,planned_duration_s=result['plan']['duration_s'],
        arm_attempted=result['arm_attempted'],stopped_confirmed=result['stopped_confirmed'],recorded_ok=result['ok'],
        first_motion_host_ms=elapsed(moving[0]) if moving else None,
        first_motion_speed_mm_s=round(moving[0]['speed_mps']*1000) if moving else None,
        full_start_sample_span_ms=delta_ms(full[-1]['device_time_ms'],full[0]['device_time_ms']) if full else 0,
        lower_command_host_ms=elapsed(lower_command),lower_decision_elapsed_ms=None if decision is None else decision['elapsed_s']*1000,
        trigger_speed_mm_s=None if trigger is None else round(trigger['speed_mps']*1000),
        trigger_distinct_moving_samples=None if trigger is None else len({x['sequence'] for x in moving if x['host_io_time_s']<=trigger['host_io_time_s']}),
        trigger_to_lower_command_host_ms=None if trigger is None or lower_command is None else (lower_command['host_io_time_s']-trigger['host_io_time_s'])*1000,
        peak_before_lower_command_mm_s=max((abs(x['speed_mps'])*1000 for x in before_lower if x['speed_mps'] is not None),default=None),
        first_lower_echo_host_ms=elapsed(held[0]) if held else None,
        lower_request_to_echo_host_ms=None if lower_command is None or not held else (held[0]['host_io_time_s']-lower_command['host_io_time_s'])*1000,
        full_start_to_lower_echo_board_ms=None if not full or not held else delta_ms(held[0]['device_time_ms'],full[0]['device_time_ms']),
        observed_change_bracket_ms=None if last_high_before_echo is None else delta_ms(held[0]['device_time_ms'],last_high_before_echo['device_time_ms']),
        peak_mm_s=max((abs(x['speed_mps'])*1000 for x in telemetry if x['speed_mps'] is not None),default=0),
        nonzero_samples=len(nonzero),pulse_moving_samples=len(moving),
        held_samples=len(held),held_near_zero_tail_samples=len(near_zero),
        held_near_zero_tail_ms=delta_ms(near_zero[-1]['device_time_ms'],near_zero[0]['device_time_ms']) if len(near_zero)>1 else 0,
        stop_host_ms=elapsed(stop),hold_stability=result.get('hold_stability'),
        crc_total=result.get('parser_stats_total',{}).get('crc'),
        device_intervals_ms=sorted(set(delta_ms(b['device_time_ms'],a['device_time_ms']) for a,b in zip(telemetry,telemetry[1:]))),
        trace=[dict(board_ms=signed_board_elapsed(x),host_ms=elapsed(x),speed_mm_s=None if x['speed_mps'] is None else x['speed_mps']*1000,
                    effort_permille=x['effort']*1000,reference_mm_s=x['speed_ref_mps']*1000,phase=x.get('phase'),sequence=x['sequence'])
               for x in telemetry],
        note='Giờ laptop và đồng hồ bo được tách riêng. Tốc độ đã qua cửa sổ 50 ms; không có góc thô/PWM đo ngoài để xác định chính xác thời điểm quay cơ khí.')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args(argv)
    args.out.mkdir(parents=True,exist_ok=False)
    old=ROOT/'runs/motion_calibration_20261211'
    history=json.loads((old/'bench_summary.json').read_text(encoding='utf-8'))
    trials=[analyse_trial(old/t['trial'],t['trial']) for t in history['trials']]
    recent=[
        ('21:11 · giữ 1455', 'runs/bench50hz_20261211_211145/forward_1455_01'),
        ('21:35 · 1455 → 1470', 'runs/low_throttle_fixed_20261211_213539/forward_taper_01'),
        ('21:46 · 1455 → 1470', 'runs/hold_stability_live_20261211_214605/forward_hold_01'),
        ('21:53 · 1455 → 1465', 'runs/hold_1465_live_20261211_215317/forward_hold_01'),
    ]
    trials.extend(analyse_trial(ROOT/f,label) for label,f in recent)
    report=dict(physical_capture_new=False,trials=trials,clock_info={name:vars(time.get_clock_info(name)) for name in ('monotonic','perf_counter')},
                sensor_filter_window_ms=50,control_tick_ms=10,original_records_modified=False,
                historical_profile=dict(firmware_sha256=history['firmware_sha256'],esc_direction=history['esc_direction'],
                                        mt6701_direction=history['mt6701_direction'],um_per_rev=history['um_per_rev']))
    (args.out/'analysis.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    keys=['label','launch_command_mps','hold_command_mps','period_ms','first_motion_host_ms','first_motion_speed_mm_s',
          'lower_command_host_ms','trigger_speed_mm_s','trigger_distinct_moving_samples','lower_request_to_echo_host_ms',
          'full_start_to_lower_echo_board_ms','peak_mm_s','held_near_zero_tail_ms','crc_total']
    with (args.out/'comparison.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=keys)
        writer.writeheader()
        writer.writerows({k:r[k] for k in keys} for r in trials)
    print(json.dumps([{k:r[k] for k in keys} for r in trials[-4:]],ensure_ascii=False,indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
