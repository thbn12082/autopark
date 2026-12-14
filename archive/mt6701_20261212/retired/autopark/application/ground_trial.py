"""Một nhịp tiến trên sàn có giám sát; MT chỉ ghi, không dùng làm phản hồi ga.

Đầu vào là phiên trung tính đang mở. Dịch vụ sở hữu lượt chạy và kết thúc IO;
TraceSession giữ bản ghi, VehicleIO sở hữu giao thức, bo tự giới hạn 300 ms.
"""
from dataclasses import asdict
import json
import math
import time

from autopark.application.motion_trace import PreparedTrace, TraceSession
from autopark.transport.protocol import State
from autopark.transport.vehicle_io import GROUND_TRIAL_FIRMWARE_VERSION


def run_ground_trial(prepared, destination, *, esc_on_confirmed=False,
                     vehicle_on_floor_confirmed=False, clear_area_confirmed=False,
                     operator_present_confirmed=False, sleep=time.sleep,
                     cancelled=lambda: False):
    """Chạy đúng một lần; không tăng ga, đổi chiều, xóa lỗi hoặc mở USB lại."""
    if not all(v is True for v in (esc_on_confirmed, vehicle_on_floor_confirmed,
                                  clear_area_confirmed, operator_present_confirmed)):
        raise ValueError('Cần xác nhận ESC bật, xe trên sàn trống và người ở cạnh')
    if (not isinstance(prepared, PreparedTrace) or prepared.used or
            prepared.io.transport is not prepared.transport or
            prepared.firmware_version != GROUND_TRIAL_FIRMWARE_VERSION):
        raise ValueError('Cần phiên thử sàn 1.9 chưa dùng; không dùng quyền thử trên kê')
    io = prepared.io
    if (io.hello is None or not io.hello.ground_trial or
            io.hello.boot_id != prepared.boot_id):
        raise ValueError('Bo đã thay đổi sau chuẩn bị')
    prepared.used = True
    trace = TraceSession(io, destination, expected_boot_id=prepared.boot_id,
        expected_firmware=GROUND_TRIAL_FIRMWARE_VERSION,
        expected_mt_direction=prepared.mt_direction, hold_neutral_s=3.5, sleep=sleep)
    # Giữ cùng phiên USB/HELLO; tiếp tục số thứ tự trace sau lượt trung tính.
    trace.sequence = prepared.trace_sequence
    report = dict(kind='supervised_floor_trial', firmware='1.9', arm_attempted=False,
        command_complete=False, output_neutral_confirmed=False, physical_motion_verified=False,
        requested_pwm_us=1560, command_mps=.06, duration_s=.3, validity_s=.15,
        speed_used_for_control=False, automatic_retry=False, error='', cleanup_errors=[])
    events = (trace.directory/'events.jsonl').open('x', encoding='utf-8')

    def log(kind, **values):
        events.write(json.dumps(dict(kind=kind, t=io.now(), **values), ensure_ascii=False)+'\n')
        events.flush()

    def check(allowed):
        trace._pump()
        frame = io.latest()
        if (not io.connected or io.rearm_required or frame is None or not frame.stamp.valid or
                not 0 <= io.now()-frame.stamp.t <= .25):
            raise ValueError('Mất phiên hoặc dữ liệu liên lạc quá hạn')
        if frame.state not in allowed or frame.fault:
            raise ValueError('Bo đã kết thúc nhịp hoặc báo lỗi; không tự chạy tiếp')
        if not math.isfinite(frame.effort) or abs(frame.effort) > .12:
            raise ValueError('Đầu ra vượt trần của lượt đã chọn')
        if cancelled():
            raise ValueError('Đã yêu cầu dừng')
        return frame

    try:
        check((State.DISARMED,))
        trace.before_arm(io)
        report['arm_attempted'] = True
        io.arm(timeout_s=.5, allow_ground_trial=True)
        log('arm')
        until = io.now()+.5
        while check((State.DISARMED, State.ARMED)).state != State.ARMED:
            if io.now() >= until:
                raise TimeoutError('Chưa có ARMED mới')
            sleep(.005)
        start = io.now()
        end = start+.3
        command_deadline = None
        while io.now() < end:
            check((State.ARMED, State.RUNNING))
            now = io.now()
            if command_deadline is not None and now >= command_deadline:
                raise TimeoutError('Lệnh hết hạn; không nối lại chuyển động')
            remaining = end-now
            ttl = min(.15, math.floor(remaining*1000)/1000)
            if ttl < .001:
                break
            command_deadline = now+ttl
            seq = io.send(.06, 0., validity_s=ttl)
            log('command', sequence=seq, enable=True, validity_s=ttl, requested_pwm_us=1560)
            sleep(min(.02, max(0., end-io.now())))
        report['command_complete'] = True
    except (Exception, KeyboardInterrupt) as exc:
        report['error'] = str(exc) or type(exc).__name__
    finally:
        if report['arm_attempted']:
            for action in ('stop', 'disarm'):
                try:
                    getattr(io, action)(**({'timeout_s': .3} if action=='disarm' else {'validity_s': .15}))
                    log(action, enable=False)
                except Exception as exc:
                    report['cleanup_errors'].append(f'{action}: {exc}')
        try:
            until = io.now()+3.2
            neutral_since = None
            while io.now() < until:
                trace._pump()
                frame = io.latest()
                if (frame is not None and frame.stamp.valid and 0 <= io.now()-frame.stamp.t <= .25
                        and frame.state in (State.DISARMED, State.FAULT)
                        and frame.effort == 0 and frame.speed_ref_mps == 0):
                    if neutral_since is None:
                        neutral_since = frame.device_time_ms
                    if 100 <= ((frame.device_time_ms-neutral_since)&0xffffffff) < 0x80000000:
                        report['output_neutral_confirmed'] = True
                else:
                    neutral_since = None
                    report['output_neutral_confirmed'] = False
                sleep(.01)
            if trace.started:
                report['trace'] = trace.after_stop(io, report)
        except Exception as exc:
            report['cleanup_errors'].append(f'record: {exc}')
        finally:
            events.close()
            io.close()
            trace.finish(report)
    report['capture_quality_ok'] = bool(report.get('trace', {}).get('data_quality_ok'))
    report['controller_completed'] = bool(report['command_complete'] and
        report['output_neutral_confirmed'] and not report['error'] and not report['cleanup_errors'])
    (trace.directory/'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
