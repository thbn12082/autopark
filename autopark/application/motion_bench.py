"""One finite raised-wheel diagnostic step, never an autonomous parking run.

Default CLI mode only prints the plan and opens no connection. Execution is a
separate action after ESC power and raised wheels have been explicitly confirmed.
Speed thresholds below are nominal MT6701 readings, not physical calibration.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import time

from autopark.transport.protocol import State
from autopark.transport.vehicle_io import LOW_DRIVE_BENCH_FIRMWARE_VERSION, THRESHOLD_BENCH_FIRMWARE_VERSION


@dataclass(frozen=True)
class BenchStep:
    speed_mps: float = 0.
    steer_rad: float = 0.
    duration_s: float = .4
    speed_abort_mps: float = .15
    max_age_s: float = .25
    validity_s: float = .15

    def __post_init__(self):
        self._validate(.05, .6)

    def _validate(self, max_speed, max_duration):
        if any(isinstance(v, bool) or not math.isfinite(v) for v in asdict(self).values()):
            raise ValueError("Thông số thử phải là số hữu hạn")
        if not 0 < self.duration_s <= max_duration or abs(self.speed_mps) > max_speed or abs(self.steer_rad) > .2:
            raise ValueError(f"Lượt thử chỉ ≤{max_duration} s; tốc độ đặt ≤{max_speed} m/s; góc đặt ≤0,2 rad")
        if self.speed_mps and self.steer_rad:
            raise ValueError("Thử motor và servo riêng")
        if not .01 <= self.speed_abort_mps <= .15 or not .05 <= self.max_age_s <= .25 or not .05 <= self.validity_s <= .2:
            raise ValueError("Không được nới giới hạn tốc độ danh định, tuổi mẫu hoặc hạn lệnh")


@dataclass(frozen=True)
class ThresholdBenchStep(BenchStep):
    duration_s: float = .3

    def __post_init__(self):
        self._validate(.06, .3)
        if self.steer_rad != 0:
            raise ValueError("Thử ngưỡng ga không đánh lái")


def execute_step(io, cfg, step: BenchStep, *, require_low_drive=False, require_threshold=False,
                 clock=time.monotonic, sleep=time.sleep, record=lambda row: None):
    """Own IO lifecycle; one ARM at most, no fault clear, retry, or automatic ramp."""
    report = dict(kind="raised_wheel_diagnostic", plan=asdict(step), ok=False,
                  drive_profile="threshold" if require_threshold else "low-drive" if require_low_drive else "standard",
                  arm_attempted=False, pulse_complete=False, stopped_confirmed=False,
                  motion_observed=False, maximum_nominal_speed_mps=0., error="", cleanup_errors=[])
    samples = []
    moving_samples = set()
    batch = []
    effort_cap = .12 if require_threshold else .08 if require_low_drive else None
    def poll(phase):
        batch[:] = io.poll(block=False)
        for frame in batch:
            samples.append(frame)
            record(dict(kind="telemetry", phase=phase, **asdict(frame)))
            if frame.speed_mps is not None and math.isfinite(frame.speed_mps):
                report['maximum_nominal_speed_mps'] = max(report['maximum_nominal_speed_mps'], abs(frame.speed_mps))
        # Wi-Fi/serial may deliver several samples together. A healthy newest
        # sample cannot erase an earlier fault, invalid speed or overspeed.
        for frame in batch:
            if phase == 'pulse':
                check_motion(frame)
            elif phase == 'prepare' and frame.state != State.BOOT:
                if check(frame, (State.DISARMED,), allow_sensor_warmup=True):
                    if abs(frame.speed_mps) > .005 or frame.speed_ref_mps != 0 or frame.effort != 0:
                        raise ValueError("Xe chưa đứng yên, không ARM")
            elif phase == 'armed_wait':
                check(frame, (State.DISARMED, State.ARMED))
        return io.latest()

    def check(frame, allowed, *, allow_sensor_warmup=False):
        if frame is None or not frame.stamp.valid or not 0 <= io.now()-frame.stamp.t <= step.max_age_s:
            raise ValueError("Telemetry thiếu/quá hạn")
        if not io.connected or io.rearm_required:
            raise ValueError("Mất phiên hoặc liên lạc đã bị chốt")
        if frame.state not in allowed or frame.fault != 0:
            raise ValueError("Bo đổi trạng thái/lỗi; không tự xóa lỗi hoặc ARM lại")
        if allow_sensor_warmup and (frame.speed_mps is None or frame.steer_rad is None):
            return False
        if frame.speed_mps is None or not math.isfinite(frame.speed_mps):
            raise ValueError("Mất tốc độ MT6701")
        if frame.steer_rad is None or not math.isfinite(frame.steer_rad):
            raise ValueError("Mất trạng thái góc lái")
        speed = abs(frame.speed_mps)
        report['maximum_nominal_speed_mps'] = max(report['maximum_nominal_speed_mps'], speed)
        if speed > step.speed_abort_mps:
            report['abort_speed_mps'] = speed
            raise ValueError("Vượt ngưỡng tốc độ danh định của lượt thử")
        if effort_cap is not None and (not math.isfinite(frame.effort) or abs(frame.effort) > effort_cap):
            raise ValueError(f"Ga vượt trần {round(effort_cap*1000)} phần nghìn của bản thử")
        if any(e.code in ('COMMAND_REJECTED','VEHICLE_FAULT','SESSION_LOST','LINK_ERROR','TELEMETRY_STALE')
               for e in io.events()):
            raise ValueError("Có lỗi giao tiếp/lệnh; kết thúc lượt thử")
        return True

    def check_motion(frame):
        check(frame, (State.ARMED, State.RUNNING))
        if step.speed_mps == 0 and abs(frame.speed_mps) > .005:
            raise ValueError("Có chuyển động ngoài dự kiến trong phép thử servo/trung tính")
        if step.speed_mps and abs(frame.speed_mps) > .005:
            moving_samples.add(frame.sequence)
            report['motion_observed'] = len(moving_samples) >= 3
            if frame.speed_mps * step.speed_mps < 0:
                raise ValueError("Dấu tốc độ ngược lệnh; dừng để đối chiếu")

    def command(speed, steer, phase):
        seq = io.send(speed, steer, validity_s=step.validity_s)
        record(dict(kind="command", phase=phase, seq=seq, speed_mps=speed, steer_rad=steer, enable=True))

    try:
        if require_low_drive and require_threshold:
            raise ValueError("Chỉ chọn một profile thử")
        if require_threshold:
            step._validate(.06, .3)
            if step.steer_rad != 0:
                raise ValueError("Thử ngưỡng ga không đánh lái")
        elif isinstance(step, ThresholdBenchStep):
            raise ValueError("Bước thử ngưỡng cần chọn đúng profile")
        hello = io.connect(timeout_s=3.)
        report['hello'] = asdict(hello)
        if hello.speed_source != 'mt6701' or hello.sensor_only or hello.state not in (State.BOOT,State.DISARMED):
            raise ValueError("Cần bản PWM MT6701 ở DISARMED")
        is_low_drive = getattr(hello, 'firmware_version', None) == LOW_DRIVE_BENCH_FIRMWARE_VERSION
        is_threshold = getattr(hello, 'firmware_version', None) == THRESHOLD_BENCH_FIRMWARE_VERSION
        if require_low_drive and not is_low_drive:
            raise ValueError("Cần firmware thử ga thấp 1.5; chưa ARM bản đang nạp")
        if is_low_drive and not require_low_drive:
            raise ValueError("Firmware 1.5 cần chọn --profile low-drive")
        if require_threshold and not is_threshold:
            raise ValueError("Cần firmware thử ngưỡng 1.6; chưa ARM bản đang nạp")
        if is_threshold and not require_threshold:
            raise ValueError("Firmware 1.6 cần chọn --profile threshold")
        limits = io.check_limits(cfg, emit_event=False)
        if not limits.ok:
            raise ValueError("Giới hạn bo không khớp cấu hình xe")
        end = clock()+3.
        good = set()
        while clock() < end and len(good) < 5:
            if io.now()-io.last_tx_time >= .15:io.ping()
            frame = poll('prepare')
            if frame is not None:
                if frame.state == State.BOOT:
                    sleep(.01)
                    continue
                if not check(frame, (State.DISARMED,), allow_sensor_warmup=True):
                    good.clear()
                    sleep(.01)
                    continue
                if abs(frame.speed_mps) > .005 or frame.speed_ref_mps != 0 or frame.effort != 0:
                    raise ValueError("Xe chưa đứng yên, không ARM")
                good.add(frame.sequence)
            sleep(.01)
        if len(good) < 5:
            raise ValueError("Thiếu năm mẫu đứng yên mới")
        report['arm_attempted'] = True  # ACK can be lost even though ARM reached the board.
        if require_threshold:
            io.arm(timeout_s=.5, allow_threshold_bench=True)
        elif require_low_drive:
            io.arm(timeout_s=.5, allow_low_drive_bench=True)
        else:
            io.arm(timeout_s=.5)
        armed_at = io.now()
        end = clock()+.5
        while True:
            frame = poll('armed_wait')
            if frame is not None and frame.stamp.t >= armed_at and frame.state == State.ARMED:
                check(frame, (State.ARMED,))
                break
            if clock() >= end:raise ValueError("Chưa xác nhận ARMED bằng telemetry mới")
            if io.now()-io.last_tx_time >= .15:io.ping()
            sleep(.01)
        start, last_tick = clock(), clock()
        while clock()-start < step.duration_s:
            now = clock()
            if now-last_tick >= step.validity_s:
                raise ValueError("Vòng gửi bị trễ; không tự tiếp tục sau hạn lệnh")
            last_tick = now
            frame = poll('pulse')
            check_motion(frame)
            command(step.speed_mps, step.steer_rad, 'pulse')
            sleep(.02)
        if clock()-last_tick >= step.validity_s:
            raise ValueError("Vòng gửi bị trễ ở cuối lượt; không coi là thử hoàn tất")
        report['pulse_complete'] = True
    except (Exception, KeyboardInterrupt) as exc:
        report['error'] = str(exc) or type(exc).__name__
    finally:
        try:
            if report['arm_attempted']:
                for name in ('stop','disarm'):
                    try:
                        getattr(io,name)(**({'timeout_s':.3} if name=='disarm' else {'validity_s':step.validity_s}))
                        record(dict(kind=name, enable=False))
                    except Exception as exc:
                        report['cleanup_errors'].append(f'{name}: {exc}')
                end = clock()+2.
                stopped = set()
                while clock() < end:
                    try:
                        if io.now()-io.last_tx_time >= .15:io.ping()
                        latest = poll('stop_confirmation')
                        for frame in batch or [latest]:
                            if frame is not None and not report['error']:
                                if frame.fault != 0:
                                    report['error'] = "Bo báo lỗi trong đoạn dừng"
                                elif frame.speed_mps is None or not math.isfinite(frame.speed_mps):
                                    report['error'] = "Mất tốc độ MT6701 trong đoạn dừng"
                                elif effort_cap is not None and (not math.isfinite(frame.effort) or abs(frame.effort) > effort_cap):
                                    report['error'] = f"Ga vượt trần {round(effort_cap*1000)} phần nghìn trong đoạn dừng"
                            if (frame is not None and frame.speed_mps is not None and math.isfinite(frame.speed_mps)
                                    and abs(frame.speed_mps)>step.speed_abort_mps and not report['error']):
                                report['error']="Vượt ngưỡng tốc độ danh định trong đoạn dừng"
                                report['abort_speed_mps']=abs(frame.speed_mps)
                            fresh = frame is not None and frame.stamp.valid and 0 <= io.now()-frame.stamp.t <= step.max_age_s
                            if (fresh and frame.state in (State.DISARMED,State.FAULT) and frame.speed_mps is not None
                                    and math.isfinite(frame.speed_mps) and abs(frame.speed_mps) <= .005
                                    and frame.speed_ref_mps == 0 and frame.effort == 0):
                                stopped.add(frame.sequence)
                            else:stopped.clear()
                        if len(stopped) >= 3:
                            report['stopped_confirmed'] = True
                            break
                    except Exception as exc:
                        report['cleanup_errors'].append(f'confirm: {exc}')
                        break
                    sleep(.02)
        finally:
            try:io.close()
            except Exception as exc:report['cleanup_errors'].append(f'close: {exc}')
    if step.speed_mps and not report['motion_observed'] and not report['error']:
        report['error'] = "Chưa đủ mẫu xác nhận bánh quay; không tự tăng ga/thử lại"
    report['samples'] = len(samples)
    report['moving_samples'] = len(moving_samples)
    report['ok'] = bool(report['pulse_complete'] and report['stopped_confirmed'] and not report['error'] and not report['cleanup_errors'])
    report['physical_calibration_verified'] = False
    return report


def main(argv=None):
    from autopark.power_throttling import apply_ecoqos_policy
    apply_ecoqos_policy("application.motion_bench")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=('neutral','forward','reverse','left','right'),default='neutral')
    p.add_argument('--duration',type=float)
    p.add_argument('--profile',choices=('standard','low-drive','threshold'),default='standard')
    p.add_argument('--speed-mm-s',type=int,help='Mức đặt 1..50 mm/s; profile threshold cho tới 60; chưa phải tốc độ thật')
    p.add_argument('--execute',action='store_true')
    p.add_argument('--wheels-raised',action='store_true')
    p.add_argument('--pi')
    p.add_argument('--out',type=Path)
    a = p.parse_args(argv)
    try:
        threshold = a.profile == 'threshold'
        max_speed_mm = 60 if threshold else 50
        if a.speed_mm_s is not None and (a.mode not in ('forward','reverse') or not 1 <= a.speed_mm_s <= max_speed_mm):
            p.error(f'--speed-mm-s chỉ dùng với tiến/lùi, trong 1..{max_speed_mm}')
        if a.profile!='standard' and a.mode not in ('neutral','forward','reverse'):
            p.error('Bản thử ga chỉ dùng trung tính/tiến/lùi')
        requested=((50 if threshold else 30) if a.speed_mm_s is None else a.speed_mm_s)/1000.
        v={'forward':requested,'reverse':-requested}.get(a.mode,0.)
        steer={'left':.15,'right':-.15}.get(a.mode,0.)
        duration = (.3 if threshold else .4) if a.duration is None else a.duration
        step=(ThresholdBenchStep if threshold else BenchStep)(v,steer,duration)
        if not a.execute:
            info=dict(dry_run=True,opens_connection=False,profile=a.profile,plan=asdict(step))
            if a.profile!='standard':
                cap = 120 if threshold else 80
                effort=max(-cap,min(cap,round(v*2000)))
                info.update(required_firmware=THRESHOLD_BENCH_FIRMWARE_VERSION if threshold else LOW_DRIVE_BENCH_FIRMWARE_VERSION,
                            expected_effort_permille=effort,requested_esc_us=1500+int(effort*500/1000))
            print(json.dumps(info,ensure_ascii=False))
            return 0
        if not a.wheels_raised or not a.pi or a.out is None:
            p.error('Chạy thật cần xác nhận bánh kê cao, địa chỉ Pi và thư mục log mới')
        from autopark.transport.vehicle_io import SerialVehicleIO
        from autopark.storage.scenario_store import load_vehicle_config
        cfg=load_vehicle_config(Path(__file__).resolve().parents[2]/'configs/vehicle_measured.json')
        a.out.mkdir(parents=True,exist_ok=False)
        io=SerialVehicleIO.open('ssh://xe@'+a.pi,telemetry_timeout_s=.3)
        with (a.out/'events.jsonl').open('x',encoding='utf-8') as stream:
            report=execute_step(io,cfg,step,require_low_drive=a.profile=='low-drive',
                                require_threshold=threshold,
                                record=lambda r:stream.write(json.dumps(r,allow_nan=False)+'\n'))
        (a.out/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        return 0 if report['ok'] else 1
    except (ValueError,OSError) as exc:
        print(str(exc));return 1


if __name__=='__main__':raise SystemExit(main())
