'''Đánh giá trace chuyển động ngoại tuyến; không suy diễn xác minh cơ hoặc đầu nối ESC.'''
from __future__ import annotations

from bisect import bisect_left, bisect_right
from autopark.transport.diagnostic_recorder import _validate_capture
from autopark.evaluation.diagnostic_recorder import _counter, _gaps, _speed_replay

_LIMITS = dict(duration_us=4000000, neutral_us=1500, pulse_tolerance_us=8,
               period_us=20000, period_tolerance_us=100, request_lookback_us=20000,
               timestamp_allowance_us=0, minimum_pulses=3, minimum_periods=2,
               um_per_rev=220980, mt_direction=1, esc_direction=1)
_EXPLANATION = ('Chỉ đối chiếu PWM tại GPIO4 với yêu cầu và tái hiện estimator. '
                'Không xác minh đầu nối ESC, điện áp, chuyển động hay chiều cơ học. '
                'Không đổi dấu mẫu theo lệnh. Không mở thêm 10 ms vì capture không '
                'cung cấp giới hạn bất định timestamp. PWM lệch không quá 8 us so '
                'với neutral chưa đủ phân giải để ghi nhận đã tác động PWM.')

def _counters(records, names):
    result = {name: _counter(records, name) for name in names}
    for value in result.values():
        value['delta'] = None if value['initial'] is None else value['final'] - value['initial']
    return result

def _ranges(capture):
    control, finish = capture['control'], capture['end']['ended_us']
    active = [i for i, r in enumerate(control) if r['pwm_requested_us'] != 1500]
    def span(start, end):
        rows = [r for r in control if start <= r['t_us'] < end]
        raw = [r for r in capture['raw'] if start <= r['t_us'] < end]
        def extent(key):
            values = [r[key] for r in rows]
            return [min(values), max(values)] if values else None
        return dict(start_us=start, end_us=end, control_count=len(rows), raw_count=len(raw),
                    speed_mm_s=extent('speed_mm_s'), pwm_requested_us=extent('pwm_requested_us'),
                    effort_permille=extent('effort_permille'),
                    counts_delta=rows[-1]['counts'] - rows[0]['counts'] if rows else None,
                    input_invalid=sum(not (r['flags'] & 1) for r in rows),
                    raw_counters=_counters(raw, ('read_errors', 'glitches', 'timing_errors')),
                    guards=[dict(r) for r in capture['guards'] if start <= r['t_us'] < end])
    if not active:
        ranges = dict(baseline=span(0, finish), pulse=None, post=None)
    else:
        start, last = control[active[0]]['t_us'], active[-1]
        stop = control[last + 1]['t_us'] if last + 1 < len(control) else finish
        ranges = dict(baseline=span(0, start), pulse=span(start, stop), post=span(stop, finish))
    ranges['basis'] = 'Khoảng [bắt đầu, kết thúc), chia theo PWM yêu cầu khác 1500 us.'
    ranges['requested_runs'] = sum(i == 0 or control[i - 1]['pwm_requested_us'] == 1500 for i in active)
    return ranges

def _pwm(control, edges, finish):
    times = [r['t_us'] for r in control]
    def window(t):
        return control[bisect_left(times, t - 20000):bisect_right(times, t)]
    def ceiling(t):
        return max((r['pwm_requested_us'] for r in window(t)
                    if 0 < r['pwm_requested_us'] < 20000), default=1500) + 8
    pulses, exercised = [], False
    for a, b in zip(edges, edges[1:]):
        if (a['level'], b['level']) != (1, 0):
            continue
        width = b['t_us'] - a['t_us']
        candidates = window(a['t_us'])
        matched = [r['pwm_requested_us'] for r in candidates
                   if abs(width - r['pwm_requested_us']) <= 8]
        status = ('pass' if matched else 'fail') if candidates else 'unknown'
        exercised |= abs(width - 1500) > 8 and any(abs(value - 1500) > 8 for value in matched)
        pulses.append(dict(rise_us=a['t_us'], fall_us=b['t_us'], width_us=width, status=status,
                           requests=[dict(t_us=r['t_us'], pwm_requested_us=r['pwm_requested_us'])
                                     for r in candidates], matched_requested_us=matched))
    rises = [r['t_us'] for r in edges if r['level'] == 1]
    periods = [b - a for a, b in zip(rises, rises[1:])]
    repeated = [i for i in range(1, len(edges)) if edges[i]['level'] == edges[i - 1]['level']]
    nonpositive = [i for i in range(1, len(edges)) if edges[i]['t_us'] <= edges[i - 1]['t_us']]
    bad_periods = [i for i, value in enumerate(periods) if abs(value - 20000) > 100]
    boundaries = [rises[0], finish - rises[-1]] if rises else []
    boundary_failed = not rises or any(value > 20100 for value in boundaries)
    unfinished = bool(edges and edges[-1]['level'] == 1
                      and finish - edges[-1]['t_us'] > ceiling(edges[-1]['t_us']))
    leading_missing = bool(edges and edges[0]['level'] == 0
                           and edges[0]['t_us'] > ceiling(edges[0]['t_us']))
    missing = sum(max(0, (value + 10000) // 20000 - 1) for value in periods)
    missing += sum(max(1, (value - 1) // 20000) for value in boundaries if value > 20100)
    if not rises:
        missing = finish // 20000
    observable = len(pulses) >= 3 and len(periods) >= 2
    failed = bool(repeated or nonpositive or bad_periods or unfinished or leading_missing
                  or (edges and boundary_failed) or any(p['status'] == 'fail' for p in pulses))
    unknown = not observable or any(p['status'] == 'unknown' for p in pulses)
    status = 'fail' if failed else 'unknown' if unknown else 'pass'
    return dict(source='GPIO4_CHANGE_ISR', status=status, observable=observable,
                measured_ok=status == 'pass', exercised=bool(exercised), pulses=pulses,
                high_widths_us=[p['width_us'] for p in pulses], rise_periods_us=periods,
                repeated_levels=repeated, nonpositive_intervals=nonpositive,
                bad_period_indices=bad_periods, missing_cycles=missing,
                rise_boundary_gaps_us=boundaries, boundary_failed=boundary_failed,
                unfinished_high=unfinished, leading_high_overlong=leading_missing,
                boundary_note='Xung bị cắt tại biên capture không được dùng làm phép đo HIGH hoàn chỉnh.')

def analyze_motion_trace(capture: dict) -> dict:
    '''Trả bằng chứng phần mềm riêng với hoàn tất capture và xác minh vật lý.'''
    result = dict(capture_valid=False, capture_complete=False, data_quality_ok=False,
                  motion_verified=False, esc_connector_verified=False, pwm_exercised=False,
                  pwm_match_status='unknown', speed_replay=dict(status='unknown', observable=False),
                  quality_failures=[], limits=dict(_LIMITS), explanation=_EXPLANATION)
    try:
        _validate_capture(capture)
    except (ValueError, KeyError, TypeError) as exc:
        result.update(validation_errors=[str(exc)], quality_failures=['invalid_capture'])
        return result
    h, end = capture['header'], capture['end']
    result['limits']['mt_direction'] = h['mt_direction']
    raw, control, edges, guards = (capture[key] for key in ('raw', 'control', 'edges', 'guards'))
    finish = end['ended_us']
    raw_summary = dict(stored=len(raw), transport_invalid=sum(not (r['flags'] & 1) for r in raw),
                       mean_invalid=sum(not (r['flags'] & 2) for r in raw),
                       suspicious_words=sum(r['hi'] == r['lo'] == 255 for r in raw))
    control_summary = dict(stored=len(control), input_invalid=sum(not (r['flags'] & 1) for r in control),
                           speed_invalid=sum(not (r['flags'] & 2) for r in control),
                           states={str(s): sum(r['state'] == s for r in control) for s in range(5)})
    errors = _counters(raw, ('read_errors', 'glitches', 'timing_errors'))
    errors['control_errors'] = _counters(control, ('errors',))['errors']
    gaps = dict(raw=_gaps([r['t_us'] for r in raw], finish, 1000),
                control=_gaps([r['t_us'] for r in control], finish, 10000),
                control_samples=_gaps([r['sample_us'] for r in control if r['flags'] & 1],
                                      finish, 10000, boundaries=False))
    pwm, replay = _pwm(control, edges, finish), _speed_replay(h, control)
    if h['flags'] & 4:
        pwm['source']='GPIO4_MCPWM_CAPTURE'
        pwm['reference_bracket_max_us']=4
    dropped = {key: end[key] for key in ('raw_dropped', 'control_dropped', 'edge_dropped', 'guard_dropped')}
    checks = {
        'capture_incomplete': end['reason'] != 1, 'duration_not_4000_ms': h['duration_us'] != 4000000,
        'commands_rejected': bool(end['rejected_commands']),
        'neutral_only_flag_set': bool(h['flags'] & 1), 'pwm_setup_failed': not (h['flags'] & 2),
        'raw_invalid': any(raw_summary[k] for k in ('transport_invalid', 'mean_invalid', 'suspicious_words')),
        'control_invalid': bool(control_summary['input_invalid'] or any(not (r['flags'] & 2) for r in control[5:])),
        'error_counters_changed': any(value['changed'] for value in errors.values()),
        'data_gaps': any(not value['ok'] for value in gaps.values()),
        'dropped_records': any(dropped.values()), 'guard_triggered': bool(guards),
        'requested_pwm_out_of_period': any(not 0 < r['pwm_requested_us'] < 20000 for r in control),
        'pwm_not_verified': pwm['status'] != 'pass', 'insufficient_raw': len(raw) < 10,
        'speed_replay_not_verified': replay['status'] != 'pass',
    }
    failures = [key for key, failed in checks.items() if failed]
    result.update(capture_valid=True, capture_complete=end['reason'] == 1, validation_errors=[],
                  data_quality_ok=not failures, quality_failures=failures,
                  pwm_exercised=pwm['exercised'], pwm_match_status=pwm['status'], pwm=pwm,
                  speed_replay=replay, raw=raw_summary, control=control_summary, errors=errors, gaps=gaps,
                  ranges=_ranges(capture), guards=[dict(r) for r in guards], guard_hits=len(guards),
                  dropped=dropped, rejected_commands=end['rejected_commands'], end=dict(end),
                  raw_to_mean_replay=dict(status='unknown',
                      reason='Không có đầy đủ lịch sử cửa sổ acquisition trước capture.'))
    return result
