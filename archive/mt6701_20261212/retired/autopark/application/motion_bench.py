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
from autopark.transport.vehicle_io import LOW_DRIVE_BENCH_FIRMWARE_VERSION, THRESHOLD_BENCH_FIRMWARE_VERSION, TRACE_BENCH_FIRMWARE_VERSION
from autopark.safety.speed_guard import SpeedGuard
from autopark.control.startup_taper import (HoldCheckTaperPlan, StartupTaper, StartupTaperPlan,
    MOTION_CONFIRM_SAMPLES, MOTION_CONFIRM_MS, MOTION_SAMPLE_PERIOD_MS)
from autopark.evaluation.hold_stability import HoldSample, evaluate_hold
from autopark.control.throttle_sweep import ThrottleSweepPlan
from autopark.evaluation.throttle_sweep import summarize_sweep
from autopark.evaluation.stop_observation import summarize_stop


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


@dataclass(frozen=True)
class HoldBenchStep(ThresholdBenchStep):
    """Bước kiểm duy trì riêng; không nới giới hạn của ThresholdBenchStep cũ."""

    duration_s: float = .6

    def __post_init__(self):
        self._validate(.045, .6)
        if self.duration_s != .6 or self.steer_rad != 0 or self.speed_mps <= 0:
            raise ValueError('Kiểm duy trì dùng một nhịp tiến 600 ms, không đánh lái')
        if self.validity_s > .15:
            raise ValueError('Kiểm duy trì không cấp hạn lệnh quá 150 ms')


@dataclass(frozen=True)
class SweepBenchStep(ThresholdBenchStep):
    """Bài quét riêng một lần ARM, tối đa 4,3 s; không nới bước thử cũ."""
    duration_s: float = 4.3

    def __post_init__(self):
        self._validate(.05,4.3)
        if self.speed_mps<=0 or self.steer_rad!=0 or self.validity_s>.15:
            raise ValueError('Quét chỉ tiến, không đánh lái; hạn lệnh tối đa 150 ms')


def _post_stop_window(value):
    """Giới hạn thời gian chỉ quan sát sau STOP; không kéo dài đoạn phát ga."""
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            not math.isfinite(value) or not 0 <= value <= 5):
        raise ValueError('Thời gian quan sát sau STOP phải trong 0..5 giây')
    return float(value)


def execute_step(io, cfg, step: BenchStep, *, require_low_drive=False, require_threshold=False,
                 taper_plan: StartupTaperPlan | None = None,
                 sweep_plan: ThrottleSweepPlan | None = None,
                 observe_after_stop_s=0.,
                 clock=None, sleep=time.sleep, record=lambda row: None, trace_session=None):
    """Own IO lifecycle; one ARM at most, no fault clear, retry, or automatic ramp."""
    # Dùng cùng đồng hồ với stamp và log của phiên. Trên Python 3.12/Windows,
    # monotonic có độ phân giải 15,625 ms; nhánh serial dùng perf_counter.
    clock = io.now if clock is None else clock
    report = dict(kind="raised_wheel_diagnostic", plan=asdict(step), ok=False,
                  drive_profile="threshold" if require_threshold else "low-drive" if require_low_drive else "standard",
                  arm_attempted=False, pulse_complete=False, stopped_confirmed=False,
                  motion_observed=False, maximum_nominal_speed_mps=0., error="", cleanup_errors=[])
    report['throttle_strategy'] = 'startup_taper' if taper_plan is not None else 'constant'
    sweep = isinstance(step,SweepBenchStep)
    if sweep:
        report['kind']='raised_wheel_throttle_sweep'
        report['ok_meaning']='completed_measurement_not_motion_acceptance'
        report['throttle_strategy']='sweep'
        report['sweep_plan']=None if sweep_plan is None else asdict(sweep_plan)
    sweep_level = None
    sweep_motion_sent = False
    sweep_last_sample = None
    communication_baseline = None

    def communication_counters():
        stats=getattr(io,'stats',None)
        parser_stats=getattr(getattr(io,'parser',None),'stats',None)
        values=dict(parser_errors=getattr(parser_stats,'errors',None),
                    missing_messages=getattr(stats,'device_messages_missed',None),
                    bad_values=getattr(stats,'bad_values',None),link_errors=getattr(stats,'link_errors',None),
                    dropped_telemetry=getattr(stats,'telemetry_unpolled_dropped',None))
        if any(type(v) is not int or v<0 for v in values.values()):
            raise ValueError('Thiếu bộ đếm giao tiếp để giám sát bài quét')
        return values

    def check_sweep_communication():
        if sweep and communication_baseline is not None:
            current=communication_counters()
            report['sweep_communication_delta']={k:current[k]-v for k,v in communication_baseline.items()}
            if any(v!=0 for v in report['sweep_communication_delta'].values()):
                raise ValueError('Bài quét có lỗi hoặc mất dữ liệu mới; dừng toàn bộ, không tăng nấc')
    if taper_plan is not None:
        report['taper_plan'] = asdict(taper_plan)
        report['hold_command_sent'] = False
    taper = None
    taper_decision = None
    pulse_start = None
    command_count = 0
    last_command_deadline = None
    samples = []
    pulse_samples = []
    stop_samples = []
    check_hold = isinstance(step, HoldBenchStep)
    report['hold_stability_check'] = check_hold
    moving_samples = {}
    holding_samples = {}
    required_motion_samples = 3
    required_prepare_samples = 5
    # Tách số đo ngoài 0 khỏi điều kiện đủ ba mẫu trong đoạn ga; không hạ tiêu chí đạt.
    measured_motion = {'prepare': set(), 'armed_wait': set(), 'pulse': set(), 'stop_confirmation': set()}
    batch = []
    speed_guard = None
    effort_cap = .12 if require_threshold else .08 if require_low_drive else None
    def span_ms(observed):
        if len(observed) < 2:
            return 0
        values = tuple(observed.values())
        span = (values[-1]-values[0]) & 0xffffffff
        if span >= 0x80000000:
            raise ValueError('Đồng hồ bo lùi trong cửa sổ xác nhận')
        return span

    def enough(observed, count, duration_ms):
        return len(observed) >= count and span_ms(observed) >= duration_ms
    def poll(phase):
        batch[:] = io.poll(block=False)
        if trace_session is not None:
            trace_session.check_health(io)
        for frame in batch:
            samples.append(frame)
            if phase == 'pulse':
                pulse_samples.append(HoldSample(frame.device_time_ms, frame.sequence, frame.state,
                                                frame.speed_mps, frame.speed_ref_mps, frame.effort))
            elif phase == 'stop_confirmation':
                stop_samples.append(HoldSample(frame.device_time_ms, frame.sequence, frame.state,
                                               frame.speed_mps, frame.speed_ref_mps, frame.effort))
            record(dict(kind="telemetry", phase=phase, **asdict(frame)))
            if frame.speed_mps is not None and math.isfinite(frame.speed_mps):
                report['maximum_nominal_speed_mps'] = max(report['maximum_nominal_speed_mps'], abs(frame.speed_mps))
                if abs(frame.speed_mps) > .005:
                    measured_motion[phase].add(frame.sequence)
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
        check_sweep_communication()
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
        nonlocal taper_decision,sweep_last_sample
        check(frame, (State.ARMED, State.RUNNING))
        if command_count == 0 and abs(frame.speed_mps) > .005:
            raise ValueError('Bánh đã chuyển động trước lệnh thử; không phát ga khởi động')
        if sweep:
            if not sweep_motion_sent and abs(frame.speed_mps)>.005:
                raise ValueError('Có chuyển động khi bài quét còn ở trung tính')
            if sweep_last_sample is not None and frame.sequence!=sweep_last_sample[0]:
                if ((frame.device_time_ms-sweep_last_sample[1])&0xffffffff)!=20:
                    raise ValueError('Mất nhịp telemetry 20 ms trong bài quét')
            sweep_last_sample=(frame.sequence,frame.device_time_ms)
        if step.speed_mps == 0 and abs(frame.speed_mps) > .005:
            raise ValueError("Có chuyển động ngoài dự kiến trong phép thử servo/trung tính")
        if step.speed_mps and abs(frame.speed_mps) > .005:
            moving_samples.setdefault(frame.sequence, frame.device_time_ms)
            report['motion_observed'] = enough(moving_samples, required_motion_samples, 100)
            if frame.speed_mps * step.speed_mps < 0:
                raise ValueError("Dấu tốc độ ngược lệnh; dừng để đối chiếu")
        # Chỉ tính cửa sổ liên tục khi đã gửi mức thấp và bo báo mức tham chiếu
        # tương ứng; quay ngắt quãng không được ghép thành một đoạn duy trì.
        if taper_plan is not None and report['hold_command_sent']:
            if (abs(frame.speed_mps) > .005 and
                    math.isclose(frame.speed_ref_mps, taper_plan.hold_speed_mps, abs_tol=1e-9)):
                holding_samples.setdefault(frame.sequence, frame.device_time_ms)
            else:
                holding_samples.clear()
        if step.speed_mps and speed_guard is not None:
            prediction = speed_guard.observe(speed_mps=frame.speed_mps, device_time_ms=frame.device_time_ms,
                                             received_at_s=frame.stamp.t, now_s=io.now(), sequence=frame.sequence)
            if prediction.should_stop:
                report['anticipatory_stop'] = asdict(prediction)
                raise ValueError('Tốc độ đang tăng có thể vượt ngưỡng trước mẫu kế tiếp; dừng sớm')
        # Kiểm mọi mẫu theo thứ tự; một mẫu 0 trong lô sẽ xóa chuỗi xác nhận.
        # Chốt tốc độ phía trên luôn được xét trước quyết định đổi mức ga.
        if taper is not None and pulse_start is not None:
            drive_active = (frame.state == State.RUNNING and
                            math.isclose(frame.speed_ref_mps,step.speed_mps,abs_tol=1e-9))
            decision = taper.update(elapsed_s=clock()-pulse_start, measured_speed_mps=frame.speed_mps,
                                    sequence=frame.sequence, device_time_ms=frame.device_time_ms,
                                    drive_active=drive_active)
            if decision != taper_decision:
                row = dict(kind='throttle_decision', elapsed_s=clock()-pulse_start,
                           sample_sequence=frame.sequence, sample_device_time_ms=frame.device_time_ms,
                           sample_speed_mps=frame.speed_mps, sample_received_at_s=frame.stamp.t,
                           decision_at_io_s=io.now(), startup_confirmation=taper.confirmation, **asdict(decision))
                record(row)
                report.setdefault('throttle_transitions', []).append(row)
            taper_decision = decision
            # Cả lô phải được kiểm trước khi gửi: chuỗi vừa đủ nhưng mẫu sau
            # đã về 0/mất ga khởi động thì không phát lệnh duy trì từ bằng chứng cũ.
            if (decision.stage == 'holding' and not report['hold_command_sent'] and
                    (not drive_active or frame.speed_mps*step.speed_mps <= abs(step.speed_mps)*.005)):
                raise ValueError('Mất chuyển động hoặc ga khởi động trước khi gửi mức duy trì')
            if decision.stage == 'stopped':
                report['taper_stop_reason'] = decision.reason
                if decision.reason != 'duration_complete':
                    raise ValueError('Kết thúc nhịp hạ ga: ' + decision.reason)

    def command(speed, steer, phase, validity):
        nonlocal command_count, last_command_deadline,sweep_motion_sent
        last_command_deadline = clock()+validity
        send_started = io.now()
        seq = io.send(speed, steer, validity_s=validity)
        send_finished = io.now()
        command_count += 1
        if sweep and speed!=0:sweep_motion_sent=True
        stage = 'sweep' if sweep else taper_decision.stage if taper_decision is not None else 'constant'
        if stage == 'holding':
            report['hold_command_sent'] = True
        record(dict(kind="command", phase=phase, seq=seq, speed_mps=speed, steer_rad=steer,
                    enable=True, throttle_stage=stage, validity_s=validity,
                    send_started_at_s=send_started, send_finished_at_s=send_finished,
                    **(dict(sweep_level=sweep_level.index,requested_pwm_us=sweep_level.pwm_us) if sweep else {})))

    try:
        observe_after_stop_s = _post_stop_window(observe_after_stop_s)
        report['post_stop_observe_requested_s'] = observe_after_stop_s
        if require_low_drive and require_threshold:
            raise ValueError("Chỉ chọn một profile thử")
        if sweep:
            if not require_threshold or taper_plan is not None or not isinstance(sweep_plan,ThrottleSweepPlan):
                raise ValueError('Bài quét cần profile 1.6 và kế hoạch riêng; không ghép với hạ ga')
            step.__post_init__()
            if step.duration_s!=sweep_plan.duration_s or step.speed_mps!=sweep_plan.max_command_mps:
                raise ValueError('Giới hạn bước thử không khớp bài quét')
        elif sweep_plan is not None:
            raise ValueError('Kế hoạch quét cần chọn riêng SweepBenchStep')
        if check_hold:
            if not require_threshold or not isinstance(taper_plan, HoldCheckTaperPlan):
                raise ValueError('Bước kiểm duy trì cần profile 1.6 và kế hoạch hạ ga riêng')
            step.__post_init__()
        elif isinstance(taper_plan, HoldCheckTaperPlan):
            raise ValueError('Kế hoạch duy trì 600 ms cần chọn rõ bước kiểm duy trì')
        if require_threshold:
            if not check_hold and not sweep:
                step._validate(.06, .3)
            if step.steer_rad != 0:
                raise ValueError("Thử ngưỡng ga không đánh lái")
        elif isinstance(step, ThresholdBenchStep):
            raise ValueError("Bước thử ngưỡng cần chọn đúng profile")
        if taper_plan is not None:
            if not require_threshold or step.steer_rad != 0:
                raise ValueError('Hạ ga chỉ dùng cho thử ngưỡng 1.6, không đánh lái')
            taper = StartupTaper(step.speed_mps, step.duration_s, taper_plan)
        hello = io.connect(timeout_s=3.)
        report['hello'] = asdict(hello)
        is_trace = getattr(hello, 'firmware_version', None) == TRACE_BENCH_FIRMWARE_VERSION
        if is_trace != (trace_session is not None):
            raise ValueError('Firmware 1.7 cần phiên trace; không dùng công cụ ga thường')
        if is_trace and (not require_threshold or type(step) is not ThresholdBenchStep or taper_plan is not None or sweep_plan is not None):
            raise ValueError('Trace chỉ dùng một bước ngưỡng ≤0,3 s, không sweep hoặc hạ ga nhiều mức')
        if sweep:
            communication_baseline=communication_counters()
            report['sweep_communication_at_connect_return']=communication_baseline
        # Nhịp HELLO là nhịp báo thật; chỉ dự báo một nhịp, không suy quãng phanh.
        period = getattr(hello, 'telemetry_period_s', .05)
        if (taper is not None or sweep) and not math.isclose(period, .02, abs_tol=1e-9):
            raise ValueError('Hạ ga/quét ga cần nhịp báo thực 20 ms; chưa ARM')
        speed_guard = SpeedGuard(step.speed_abort_mps, horizon_s=period, max_gap_s=step.max_age_s)
        report['prediction_horizon_s'] = period
        # Tăng nhịp báo không được làm ngắn thời gian bằng chứng: 200 ms trước ARM,
        # 100 ms chuyển động và 100 ms đứng yên sau STOP trên đồng hồ ESP32.
        required_motion_samples = max(3, math.ceil(.1/period)+1)
        required_prepare_samples = max(5, math.ceil(.2/period)+1)
        report['prepare_sample_requirement'] = required_prepare_samples
        if hello.speed_source != 'mt6701' or hello.sensor_only or hello.state not in (State.BOOT,State.DISARMED):
            raise ValueError("Cần bản PWM MT6701 ở DISARMED")
        is_low_drive = getattr(hello, 'firmware_version', None) == LOW_DRIVE_BENCH_FIRMWARE_VERSION
        is_threshold = getattr(hello, 'firmware_version', None) == THRESHOLD_BENCH_FIRMWARE_VERSION or is_trace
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
        good = {}
        while clock() < end and not enough(good, required_prepare_samples, 200):
            if io.now()-io.last_tx_time >= .15:io.ping()
            latest = poll('prepare')
            for frame in batch or [latest]:
                if frame is None:
                    continue
                if frame.state == State.BOOT:
                    good.clear()
                    continue
                if not check(frame, (State.DISARMED,), allow_sensor_warmup=True):
                    good.clear()
                    continue
                if abs(frame.speed_mps) > .005 or frame.speed_ref_mps != 0 or frame.effort != 0:
                    raise ValueError("Xe chưa đứng yên, không ARM")
                good.setdefault(frame.sequence, frame.device_time_ms)
            sleep(.01)
        if not enough(good, required_prepare_samples, 200):
            raise ValueError('Thiếu cửa sổ đứng yên mới đủ 200 ms')
        report['prepare_span_ms'] = span_ms(good)
        if trace_session is not None:
            trace_session.before_arm(io)
        report['arm_attempted'] = True  # ACK can be lost even though ARM reached the board.
        if is_trace:
            io.arm(timeout_s=.5, allow_trace_bench=True)
        elif require_threshold:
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
        start = last_tick = pulse_start = clock()
        pulse_deadline = start+step.duration_s
        report['pulse_started_at_io_s'] = io.now()
        report['pulse_clock'] = 'vehicle_io' if clock == io.now else 'caller_supplied'
        while clock() < pulse_deadline:
            now = clock()
            if now-last_tick >= step.validity_s:
                raise ValueError("Vòng gửi bị trễ; không tự tiếp tục sau hạn lệnh")
            frame = poll('pulse')
            check_motion(frame)
            if sweep:
                if clock() >= pulse_deadline:break
                level=sweep_plan.level_at(clock()-start)
                if sweep_level is None or level.index!=sweep_level.index:
                    record(dict(kind='sweep_level',elapsed_s=clock()-start,**asdict(level)))
                sweep_level=level
                # Ghi sự kiện có thể chậm; kiểm lại tuổi mẫu/dự báo rồi mới
                # xét hạn lệnh và phát mức tiếp theo.
                check_motion(frame)
            # poll/ghi log có thể trễ: kiểm lại ngay trước gửi để không phát
            # lệnh mới sau hạn nhịp hoặc sau khi lệnh trước đã hết hiệu lực.
            if clock()-last_tick >= step.validity_s:
                raise ValueError('Xử lý mẫu bị trễ; không phát lại lệnh chuyển động')
            if clock() >= pulse_deadline:
                break
            if pulse_deadline-clock() < .001:
                break  # Không còn đủ 1 ms để phát lệnh mới; kết thúc nhịp, không nối lại.
            # Hạn đã rút ở cuối pha đề có thể ngắn hơn 150 ms. Không dùng
            # trần chung để vô tình nối lại một lệnh đã hết hiệu lực.
            if last_command_deadline is not None and clock() >= last_command_deadline:
                raise ValueError('Lệnh trước đã hết hạn; không tự nối lại chuyển động')
            speed = taper_decision.command_mps if taper_decision is not None else step.speed_mps
            if sweep:
                speed=sweep_level.command_mps
            # Rút hạn lệnh cuối theo thời gian còn lại; nếu laptop treo thì
            # không cấp thêm nguyên 150 ms cho một nhịp chỉ còn vài ms.
            remaining = pulse_deadline-clock()
            if taper_decision is not None and taper_decision.stage == 'starting':
                # Lệnh khởi động cuối không được kéo dài qua 220 ms
                # nếu laptop dừng gửi hoặc bị treo.
                remaining = min(remaining, taper_plan.startup_timeout_s-(clock()-start))
            validity = min(step.validity_s, math.floor((remaining+1e-9)*1000)/1000)
            if validity < .001:
                break
            last_tick = clock()
            command(speed, step.steer_rad, 'pulse', validity)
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
                        request_started = io.now()
                        getattr(io,name)(**({'timeout_s':.3} if name=='disarm' else {'validity_s':step.validity_s}))
                        record(dict(kind=name, enable=False, request_started_at_s=request_started,
                                    request_finished_at_s=io.now()))
                    except Exception as exc:
                        report['cleanup_errors'].append(f'{name}: {exc}')
                observe_started = clock()
                end = observe_started+max(2., observe_after_stop_s+.5)
                stopped = {}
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
                                stopped.setdefault(frame.sequence, frame.device_time_ms)
                            else:stopped.clear()
                        data_span = ((stop_samples[-1].device_time_ms-stop_samples[0].device_time_ms)&0xffffffff
                                     if len(stop_samples)>1 else 0)
                        if (enough(stopped, required_motion_samples, 100) and
                                clock()-observe_started >= observe_after_stop_s and
                                round(observe_after_stop_s*1000) <= data_span < 0x80000000):
                            report['stopped_confirmed'] = True
                            report['stopped_span_ms'] = span_ms(stopped)
                            break
                    except Exception as exc:
                        report['cleanup_errors'].append(f'confirm: {exc}')
                        break
                    sleep(.02)
                report['post_stop_observed_s'] = max(0., clock()-observe_started)
        finally:
            if trace_session is not None:
                try:
                    report['trace'] = trace_session.after_stop(io, report)
                    if not report['trace'].get('capture_complete') or not report['trace'].get('data_quality_ok'):
                        if not report['error']:report['error']='Trace chưa đủ hoặc chất lượng dữ liệu không đạt'
                except Exception as exc:
                    report['cleanup_errors'].append(f'trace: {exc}')
            try:io.close()
            except Exception as exc:report['cleanup_errors'].append(f'close: {exc}')
    if not sweep and step.speed_mps and not report['motion_observed'] and not report['error']:
        if measured_motion['pulse'] or measured_motion['stop_confirmation']:
            report['error'] = (f"Có {len(moving_samples)}/{required_motion_samples} mẫu, "
                               f"bao phủ {span_ms(moving_samples)}/100 ms chuyển động trong đoạn ga; "
                               f"{len(measured_motion['stop_confirmation'])} mẫu ngoài 0 sau STOP; chưa đạt lượt thử")
        else:
            report['error'] = "Không có mẫu tốc độ trên 5 mm/s trong lượt thử; chưa xác nhận bánh quay"
    report['samples'] = len(samples)
    report['commands_sent'] = command_count
    report['moving_samples'] = len(moving_samples)
    report['nonzero_speed_samples_by_phase'] = {phase: len(values) for phase, values in measured_motion.items()}
    report['motion_sample_requirement'] = required_motion_samples
    try:
        report['motion_span_ms'] = span_ms(moving_samples)
    except ValueError:
        report['motion_span_ms'] = None  # Giữ báo cáo lỗi và kết quả STOP dù đồng hồ mẫu đã bị từ chối.
    report['motion_span_ms_requirement'] = 100
    if taper_plan is not None:
        report['holding_moving_samples'] = len(holding_samples)
        try:
            report['holding_motion_span_ms'] = span_ms(holding_samples)
            report['holding_response_observed'] = enough(holding_samples, required_motion_samples, 100)
        except ValueError:
            report['holding_motion_span_ms'] = None
            report['holding_response_observed'] = False
        if not check_hold and not report['holding_response_observed'] and not report['error']:
            report['error'] = 'Chưa đủ 100 ms chuyển động ở mức ga duy trì; không coi khởi động là ga ổn định'
    if check_hold and taper is not None:
        report['hold_stability'] = evaluate_hold(pulse_samples, taper_plan.hold_speed_mps)
        if not report['hold_stability']['steady_window_pass'] and not report['error']:
            reason = report['hold_stability']['reason']
            if reason == 'stalled_or_wrong_direction':
                report['error'] = 'Ga duy trì không giữ được chuyển động đúng chiều trong cửa sổ đo'
            else:
                report['error'] = 'Ga duy trì chưa đạt cửa sổ ổn định: ' + reason
    if sweep:
        try:check_sweep_communication()
        except Exception as exc:
            if not report['error']:report['error']=str(exc)
        report['sweep_results']=[] if sweep_plan is None else summarize_sweep(pulse_samples,sweep_plan)
        report['motion_seen_any_level']=any(s.speed_mps is not None and s.speed_mps>.005 for s in pulse_samples)
        if not report['error'] and any(row['status'] in ('unreached','insufficient_data','sample_gap')
                                       for row in report['sweep_results']):
            report['error']='Bài quét kết thúc nhưng chưa đủ dữ liệu cho mọi mức; xem bảng kết quả'
    # Không để lỗi đầu tiên hoặc vài mẫu 0 cuối lượt che số đo đổi dấu/quá tốc sau STOP.
    report['post_stop_observation'] = summarize_stop(stop_samples, step.speed_mps, step.speed_abort_mps)
    if len(stop_samples)>1:
        span=(stop_samples[-1].device_time_ms-stop_samples[0].device_time_ms)&0xffffffff
        report['post_stop_data_span_ms'] = span if span<0x80000000 else None
    if report['post_stop_observation']['requires_review'] and not report['error']:
        report['error'] = 'Số đo sau STOP cần đối chiếu: ' + ', '.join(report['post_stop_observation']['flags'])
    report['ok'] = bool(report['pulse_complete'] and report['stopped_confirmed'] and not report['error'] and not report['cleanup_errors'])
    report['physical_calibration_verified'] = False
    if sweep:report['sweep_completed']=report['ok']
    if taper is not None:
        report['startup_confirmation'] = taper.confirmation
    return report


def main(argv=None):
    from autopark.power_throttling import apply_ecoqos_policy
    apply_ecoqos_policy("application.motion_bench")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=('neutral','forward','reverse','left','right'),default='neutral')
    p.add_argument('--duration',type=float)
    p.add_argument('--observe-after-stop-s',type=float,default=0.,
                   help='Giữ cùng kết nối để ghi thêm sau STOP/DISARM, tối đa 5 s; không phát thêm ga')
    p.add_argument('--profile',choices=('standard','low-drive','threshold'),default='standard')
    p.add_argument('--telemetry-period-ms',type=int,choices=(20,50),default=20,
                   help='Nhịp báo cho phiên thử; giữ cửa sổ xác nhận 100/200 ms khi tăng nhịp')
    p.add_argument('--esc-direction',type=int,choices=(-1,1),default=-1,
                   help='Chiều xung của bản firmware đang nạp, dùng mô tả kế hoạch; xe hiện tại là -1 sau kiểm 11/12')
    p.add_argument('--speed-mm-s',type=int,help='Mức đặt 1..50 mm/s; profile threshold cho tới 60; chưa phải tốc độ thật')
    p.add_argument('--hold-speed-mm-s', type=int,
                   help='Hạ ga sau 4 mẫu mới/60 ms quay cùng chiều; chỉ profile threshold, không tự thử lại')
    p.add_argument('--startup-timeout-ms', type=int, default=None,
                   help='Hạn chờ bánh quay của thử hạ ga (mặc định 220 ms); hết hạn thì STOP/DISARM')
    p.add_argument('--check-hold', action='store_true',
                   help='Chọn riêng phép kiểm duy trì 600 ms; khởi động ≤45, duy trì ≤35 mm/s lệnh; không tự tăng ga')
    p.add_argument('--execute',action='store_true')
    p.add_argument('--wheels-raised',action='store_true')
    p.add_argument('--pi')
    p.add_argument('--out',type=Path)
    a = p.parse_args(argv)
    try:
        observation_s = _post_stop_window(a.observe_after_stop_s)
        threshold = a.profile == 'threshold'
        if a.check_hold and (not threshold or a.mode != 'forward' or a.hold_speed_mm_s is None):
            p.error('--check-hold cần profile threshold, tiến và mức ga duy trì')
        max_speed_mm = 45 if a.check_hold else 60 if threshold else 50
        if a.speed_mm_s is not None and (a.mode not in ('forward','reverse') or not 1 <= a.speed_mm_s <= max_speed_mm):
            p.error(f'--speed-mm-s chỉ dùng với tiến/lùi, trong 1..{max_speed_mm}')
        if a.profile!='standard' and a.mode not in ('neutral','forward','reverse'):
            p.error('Bản thử ga chỉ dùng trung tính/tiến/lùi')
        requested=((45 if a.check_hold else 50 if threshold else 30) if a.speed_mm_s is None else a.speed_mm_s)/1000.
        v={'forward':requested,'reverse':-requested}.get(a.mode,0.)
        steer={'left':.15,'right':-.15}.get(a.mode,0.)
        duration = (.6 if a.check_hold else .3 if threshold else .4) if a.duration is None else a.duration
        step=(HoldBenchStep if a.check_hold else ThresholdBenchStep if threshold else BenchStep)(v,steer,duration)
        taper_plan = None
        if a.startup_timeout_ms is not None and a.hold_speed_mm_s is None:
            p.error('--startup-timeout-ms cần --hold-speed-mm-s')
        if a.hold_speed_mm_s is not None:
            if not threshold or a.mode not in ('forward','reverse') or a.telemetry_period_ms != 20:
                p.error('Hạ ga cần profile threshold, tiến/lùi và nhịp 20 ms')
            if a.hold_speed_mm_s <= 0:
                p.error('--hold-speed-mm-s phải dương; chiều lấy theo --mode')
            hold = (1 if v > 0 else -1) * a.hold_speed_mm_s / 1000.
            timeout = (220 if a.startup_timeout_ms is None else a.startup_timeout_ms) / 1000.
            taper_plan = (HoldCheckTaperPlan if a.check_hold else StartupTaperPlan)(hold, timeout)
            taper_plan.validate(v, duration)
        if not a.execute:
            info=dict(dry_run=True,opens_connection=False,profile=a.profile,plan=asdict(step),
                      telemetry_period_ms=a.telemetry_period_ms,minimum_motion_span_ms=100,
                      minimum_standstill_before_arm_ms=200,observe_after_stop_s=observation_s)
            if a.profile!='standard':
                cap = 120 if threshold else 80
                effort=max(-cap,min(cap,round(v*2000)))
                info.update(required_firmware=THRESHOLD_BENCH_FIRMWARE_VERSION if threshold else LOW_DRIVE_BENCH_FIRMWARE_VERSION,
                            expected_effort_permille=effort,esc_direction=a.esc_direction,
                            requested_esc_us=1500+a.esc_direction*int(effort*500/1000))
            if taper_plan is not None:
                info.update(throttle_strategy='startup_taper', taper_plan=asdict(taper_plan),
                            hold_requested_esc_us=1500+a.esc_direction*round(hold*1000),
                            actual_speed_calibrated=False, automatic_restart=False,
                            startup_confirmation=dict(required_samples=MOTION_CONFIRM_SAMPLES,
                                required_span_ms=MOTION_CONFIRM_MS,sample_period_ms=MOTION_SAMPLE_PERIOD_MS))
            if a.check_hold:
                info.update(hold_stability_check=True, settling_ms=100, minimum_stable_span_ms=200,
                            minimum_stable_samples=11, maximum_speed_spread_mm_s=10,
                            maximum_half_mean_difference_mm_s=5, startup_duration_cap_ms=round(timeout*1000),
                            physical_acceptance=False)
            print(json.dumps(info,ensure_ascii=False))
            return 0
        if not a.wheels_raised or not a.pi or a.out is None:
            p.error('Chạy thật cần xác nhận bánh kê cao, địa chỉ Pi và thư mục log mới')
        from autopark.transport.vehicle_io import SerialVehicleIO
        from autopark.storage.scenario_store import load_vehicle_config
        cfg=load_vehicle_config(Path(__file__).resolve().parents[2]/'configs/vehicle_measured.json')
        a.out.mkdir(parents=True,exist_ok=False)
        io=SerialVehicleIO.open('ssh://xe@'+a.pi,telemetry_timeout_s=.3,
                               telemetry_period_ms=a.telemetry_period_ms)
        with (a.out/'events.jsonl').open('x',encoding='utf-8',buffering=1) as stream:
            # Cùng gốc thời gian với stamp telemetry để đo trễ gửi lệnh tới mẫu chuyển động đầu tiên.
            report=execute_step(io,cfg,step,require_low_drive=a.profile=='low-drive',
                                require_threshold=threshold, taper_plan=taper_plan,
                                observe_after_stop_s=observation_s,
                                record=lambda r:stream.write(json.dumps(dict(host_io_time_s=io.now(),**r),allow_nan=False)+'\n'))
        # Tổng bộ đếm gồm cả mở cổng; không diễn giải CRC khởi tạo là lỗi trong đoạn ga.
        report['parser_stats_total'] = io.parser.stats.as_dict()
        report['io_stats_total'] = asdict(io.stats)
        (a.out/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False))
        return 0 if report['ok'] else 1
    except (ValueError,OSError) as exc:
        print(str(exc));return 1


if __name__=='__main__':raise SystemExit(main())
