"""Đánh giá đoạn giữ nguyên ga từ mẫu thật; không dùng tốc độ lệnh làm chuẩn.

Đầu vào chỉ gồm telemetry trong pha phát lệnh, chưa STOP. Bỏ 100 ms đầu sau
khi bo báo đúng mức duy trì; đánh giá toàn bộ phần còn lại, không tìm một
cửa sổ đẹp để che mẫu xấu. Đây là tiêu chí thử bàn ngắn, không phải nghiệm
thu tốc độ có tải hoặc hiệu chuẩn bộ điều khiển. Không mở hoặc giữ I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import statistics


@dataclass(frozen=True)
class HoldSample:
    device_time_ms: int
    sequence: int
    state: int
    speed_mps: float | None
    speed_ref_mps: float
    effort: float


def evaluate_hold(samples: list[HoldSample], hold_command_mps: float) -> dict:
    """Yêu cầu 200 ms liên tục sau chờ 100 ms; biên độ ≤10 và lệch hai nửa ≤5 mm/s."""
    result = dict(steady_window_pass=False, reason='hold_not_observed', settling_ms=100,
                  required_span_ms=200, required_samples=11, expected_period_ms=20,
                  max_spread_mps=.010, max_half_mean_difference_mps=.005,
                  holding_samples=0, evaluated_samples=0, evaluated_span_ms=0,
                  physical_acceptance=False, scope='raised_wheel_short_window')
    if (isinstance(hold_command_mps, bool) or not math.isfinite(hold_command_mps)
            or not 0 < abs(hold_command_mps) <= .035):
        raise ValueError('Mức lệnh duy trì phải hữu hạn, khác 0 và không quá 35 mm/s')
    direction = 1 if hold_command_mps > 0 else -1
    previous = None
    elapsed = 0
    held = []
    for sample in samples:
        if previous is not None and sample.sequence == previous.sequence:
            if sample != previous:
                result['reason'] = 'conflicting_duplicate'
                return result
            continue
        if (type(sample.device_time_ms) is not int or not 0 <= sample.device_time_ms <= 0xffffffff or
                type(sample.sequence) is not int or not 0 <= sample.sequence <= 65535 or
                any(v is None or isinstance(v, bool) or not math.isfinite(v)
                    for v in (sample.speed_mps, sample.speed_ref_mps, sample.effort))):
            result['reason'] = 'invalid_sample'
            return result
        matching = (sample.state == 3 and
                    math.isclose(sample.speed_ref_mps, hold_command_mps, abs_tol=1e-9) and
                    math.isclose(sample.effort, hold_command_mps*2, abs_tol=1e-9))
        if not held and not matching:
            previous = sample
            continue
        if not matching:
            result['reason'] = 'hold_reference_changed'
            return result
        if held:
            dt = (sample.device_time_ms-previous.device_time_ms) & 0xffffffff
            if dt != 20:
                result['reason'] = 'sample_gap_or_clock_error'
                return result
            elapsed += dt
        previous = sample
        held.append((elapsed, sample.speed_mps*direction))
    result['holding_samples'] = len(held)
    if not held:
        return result
    values = [(t,v) for t,v in held if t >= result['settling_ms']]
    result['evaluated_samples'] = len(values)
    result['evaluated_span_ms'] = values[-1][0]-values[0][0] if len(values) > 1 else 0
    if values:
        speeds = [v for _,v in values]
        result.update(mean_speed_mps=statistics.fmean(speeds)*direction,
                      min_speed_magnitude_mps=min(speeds), max_speed_magnitude_mps=max(speeds),
                      spread_mps=max(speeds)-min(speeds), std_mps=statistics.pstdev(speeds))
    if len(values) < result['required_samples'] or result['evaluated_span_ms'] < result['required_span_ms']:
        result['reason'] = 'insufficient_hold_window'
        return result
    speeds = [v for _,v in values]
    split = len(speeds)//2
    drift = abs(statistics.fmean(speeds[:split])-statistics.fmean(speeds[split:]))
    result['half_mean_difference_mps'] = drift
    if any(v <= .005 for v in speeds):
        result['reason'] = 'stalled_or_wrong_direction'
    elif result['spread_mps'] > result['max_spread_mps']+1e-12:
        result['reason'] = 'speed_spread'
    elif drift > result['max_half_mean_difference_mps']+1e-12:
        result['reason'] = 'speed_drift'
    else:
        result.update(steady_window_pass=True, reason='short_window_pass')
    return result
