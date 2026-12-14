"""Một bài quét ga tự động trên kê: kết nối/ARM một lần, dừng cả bài khi có lỗi.

Mặc định chỉ in kế hoạch, không mở thiết bị. Chuẩn bị trung tính 300 ms rồi
đi qua dải đã chọn, mỗi mức 400 ms; không hỏi từng nấc hoặc tự nối lại sau lỗi.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime,timezone
import json
from pathlib import Path

from autopark.application.motion_bench import SweepBenchStep,execute_step
from autopark.control.throttle_sweep import ThrottleSweepPlan


def describe_plan(plan: ThrottleSweepPlan) -> dict:
    return dict(kind='raised_wheel_throttle_sweep',dry_run=True,opens_connection=False,
                span_us=plan.span_us,step_us=plan.step_us,duration_s=plan.duration_s,
                neutral_us=1500,esc_direction=plan.esc_direction,required_firmware='1.6',telemetry_period_ms=20,
                neutral_duration_s=.3,level_duration_s=.4,speed_abort_mps=.15,effort_cap_permille=120,
                command_validity_s=.15,levels=[asdict(x) for x in plan.levels()],
                maximum_arm_attempts=1,restart_on_fault=False,physical_acceptance=False)


def run_sweep(io,cfg,plan: ThrottleSweepPlan,**kwargs):
    """Ủy quyền vòng đời I/O cho công cụ thử chung để dùng cùng chốt và cleanup."""
    step=SweepBenchStep(plan.max_command_mps,duration_s=plan.duration_s)
    return execute_step(io,cfg,step,require_threshold=True,sweep_plan=plan,**kwargs)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--span-us',type=int,default=50,help='Tổng độ lệch khỏi 1500 µs; tối đa 50')
    parser.add_argument('--step-us',type=int,default=5,help='Bước mỗi nấc ≥5 µs, phải chia hết dải')
    parser.add_argument('--esc-direction',type=int,choices=(-1,1),default=-1,
                        help='Chiều xung của firmware đã nạp; bản đối chứng 12/12 dùng +1. HELLO chưa báo trường này')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--wheels-raised',action='store_true')
    parser.add_argument('--operator-present',action='store_true')
    parser.add_argument('--pi')
    parser.add_argument('--out',type=Path)
    args=parser.parse_args(argv)
    try:plan=ThrottleSweepPlan(args.span_us,args.step_us,args.esc_direction)
    except ValueError as exc:parser.error(str(exc))
    description=describe_plan(plan)
    if not args.execute:
        print(json.dumps(description,ensure_ascii=False))
        return 0
    if not args.wheels_raised or not args.operator_present or not args.pi:
        parser.error('Chạy thật cần xác nhận bánh kê cao, người vận hành ở cạnh và địa chỉ Pi')
    out=args.out or Path('runs')/('throttle_sweep_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    try:out.mkdir(parents=True,exist_ok=False)
    except OSError as exc:
        print(str(exc));return 1
    description.update(dry_run=False,opens_connection=True,started_at_utc=datetime.now(timezone.utc).isoformat(),
                       operator_setup_confirmed=True)
    (out/'plan.json').write_text(json.dumps(description,ensure_ascii=False,indent=2),encoding='utf-8')
    report=dict(ok=False,arm_attempted=False,error='',cleanup_errors=[],sweep_results=[])
    io=None
    try:
        from autopark.transport.vehicle_io import SerialVehicleIO
        from autopark.storage.scenario_store import load_vehicle_config
        cfg=load_vehicle_config(Path(__file__).resolve().parents[2]/'configs/vehicle_measured.json')
        with (out/'events.jsonl').open('x',encoding='utf-8',buffering=1) as stream:
            io=SerialVehicleIO.open('ssh://xe@'+args.pi,telemetry_period_ms=20,telemetry_timeout_s=.3)
            def record(row):
                stream.write(json.dumps(dict(host_io_time_s=io.now(),**row),allow_nan=False)+'\n')
                if row['kind']=='sweep_level':
                    print(f"Mức {row['index']}/{len(plan.levels())-1}: yêu cầu {row['pwm_us']} µs",flush=True)
            report=run_sweep(io,cfg,plan,record=record)
        report['parser_stats_total']=io.parser.stats.as_dict()
        report['io_stats_total']=asdict(io.stats)
    except (Exception,KeyboardInterrupt) as exc:
        report['error']=str(exc) or type(exc).__name__
        if io is not None:
            try:io.close()
            except Exception as close_exc:report['cleanup_errors'].append(str(close_exc))
    (out/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    rows=report.get('sweep_results',[])
    with (out/'levels.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        keys=sorted(set().union(*(row.keys() for row in rows))) if rows else ['status']
        writer=csv.DictWriter(stream,fieldnames=keys);writer.writeheader();writer.writerows(rows)
    print(json.dumps(dict(completed=report.get('sweep_completed',False),error=report['error'],
                          stopped_confirmed=report.get('stopped_confirmed',False),results=rows,
                          output=str(out),physical_acceptance=False),ensure_ascii=False))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
