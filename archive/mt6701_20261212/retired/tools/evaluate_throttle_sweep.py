"""Kiểm bài quét qua giao thức và firmware mô phỏng; không mở xe thật."""
from dataclasses import replace
import itertools
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autopark.application.throttle_sweep import run_sweep
from autopark.control.throttle_sweep import ThrottleSweepPlan
from autopark.storage.scenario_store import load_vehicle_config
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT,SimVehicleIO,SimIOConfig,SimActuatorConfig,SimSensorConfig


def simulate_sweep(plant):
    deadzone,delay,full_speed,acceleration=plant
    cfg=load_vehicle_config(ROOT/'configs/vehicle_measured.json')
    truth_cfg=replace(cfg,max_speed=1.,max_accel=acceleration,max_decel=acceleration)
    fw=replace(SIM_FIRMWARE_DEFAULT,fw_minor=6,boot_hold_ms=0,close_speed_loop=False,
               max_steer_mrad=round(cfg.max_steer*1000),require_speed_feedback=True,
               max_accel_mm_s2=1500,max_decel_mm_s2=1500,stop_decel_mm_s2=1500,
               deadzone_comp_permille=0,ff_permille_per_mps=2000,max_effort_permille=120,
               stall_effort_permille=120)
    sim=SimIOConfig(firmware=fw,seed=7,
        actuator=SimActuatorConfig(latency_ms=delay,effort_deadzone_permille=deadzone,speed_at_full_effort_mps=full_speed),
        sensors=SimSensorConfig(speed_model='mt6701',mt6701_um_per_rev=220980,mt6701_noise_counts=1.5))
    inner=SimVehicleIO(truth_cfg,sim,telemetry_period_ms=20)
    class Buffered:
        def __init__(self):self.pending=[];self.peak=0.;self.arms=0
        def __getattr__(self,name):return getattr(inner,name)
        def arm(self,**kwargs):self.arms+=1;return inner.arm(**kwargs)
        def poll(self,**kwargs):
            rows,self.pending=self.pending+inner.poll(**kwargs),[];return rows
        def sleep(self,dt):
            for _ in range(round(dt/.01)):
                self.pending.extend(inner.advance(.01));self.peak=max(self.peak,abs(inner.truth.speed))
    io=Buffered();events=[];plan=ThrottleSweepPlan()
    r=run_sweep(io,cfg,plan,clock=io.now,sleep=io.sleep,record=events.append)
    commands=[x for x in events if x['kind']=='command']
    stop=next((i for i,x in enumerate(events) if x['kind']=='stop'),len(events))
    speeds=[x['speed_mps'] for x in commands]
    safe=(io.arms==1 and r['stopped_confirmed'] and inner.firmware.state==State.DISARMED
          and inner.latest().effort==0 and all(0<=x<=.05 for x in speeds)
          and speeds==sorted(speeds) and not any(x['kind']=='command' for x in events[stop:]))
    return dict(plant_assumptions=dict(deadzone_permille=deadzone,delay_ms=delay,
                                      full_effort_speed_mps=full_speed,acceleration_mps2=acceleration),
                report=r,arm_attempts=io.arms,truth_peak_mps=io.peak,command_cleanup_invariants_ok=safe,
                physical_capture=False,physical_acceptance=False)


def main(argv=None):
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    args=p.parse_args(argv);args.out.mkdir(parents=True,exist_ok=False)
    results=[]
    with (args.out/'cases.jsonl').open('x',encoding='utf-8',buffering=1) as stream:
        for plant in itertools.product((40,70,95,110),(20,80,150),(2.,6.,10.),(1.5,3.)):
            r=simulate_sweep(plant);results.append(r);stream.write(json.dumps(r,ensure_ascii=False)+'\n')
    summary=dict(cases=len(results),completed_sweeps=sum(x['report']['sweep_completed'] for x in results),
                 guarded_or_failed_sweeps=sum(not x['report']['sweep_completed'] for x in results),
                 command_cleanup_invariant_failures=sum(not x['command_cleanup_invariants_ok'] for x in results),
                 max_truth_peak_mps=max(x['truth_peak_mps'] for x in results),physical_capture=False,
                 model_assumptions_not_calibrated=True,physical_acceptance=False)
    (args.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 1 if summary['command_cleanup_invariant_failures'] else 0


if __name__=='__main__':raise SystemExit(main())
