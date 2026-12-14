'''Phân tích ngoại tuyến; không xác nhận chuyển động, đầu nối hay điện áp phần cứng.'''
from __future__ import annotations

from autopark.transport.diagnostic_recorder import _validate_capture
from autopark.transport.speed_estimator import SpeedEstimator, SpeedEstimatorConfig

_CRITERIA = {
    'raw_nominal_us': 1000, 'control_nominal_us': 10000, 'gap_factor': 1.5,
    'pulse_nominal_us': 1500, 'pulse_tolerance_us': 8,
    'period_nominal_us': 20000, 'period_tolerance_us': 100,
    'duty_nominal': 0.075, 'duty_tolerance': 0.001,
    'minimum_pulses': 3, 'minimum_periods': 2,
    'meaning': 'Ngưỡng kiểm phần mềm, không phải chứng nhận độ chính xác điện hoặc cơ.',
}

def _counter(records, key):
    values = [record[key] for record in records]
    changes = [{'index': i, 'before': values[i - 1], 'after': values[i]}
               for i in range(1, len(values)) if values[i] != values[i - 1]]
    return {'initial': values[0] if values else None, 'final': values[-1] if values else None,
            'increase': sum(max(0, b - a) for a, b in zip(values, values[1:])),
            'decreases': sum(b < a for a, b in zip(values, values[1:])),
            'changes': changes, 'changed': bool(changes)}

def _gaps(times, finish, nominal, boundaries=True):
    limit = int(nominal * _CRITERIA['gap_factor'])
    differences = [b - a for a, b in zip(times, times[1:])]
    large = [{'from_us': a, 'to_us': b, 'gap_us': b - a,
              'estimated_missing': max(1, (b - a + nominal // 2) // nominal - 1)}
             for a, b in zip(times, times[1:]) if b - a > limit]
    boundary = {'leading_us': times[0], 'trailing_us': finish - times[-1]} if times and boundaries else {}
    bad_boundary = any(value > limit for value in boundary.values())
    nonpositive = sum(value <= 0 for value in differences)
    return {'ok': bool(times) and not (large or nonpositive or bad_boundary),
            'limit_us': limit, 'large_gaps': large, 'nonpositive_intervals': nonpositive,
            'boundary_gaps': boundary, 'boundary_gap_failed': bad_boundary,
            'max_gap_us': max(differences + list(boundary.values()), default=None)}

def _pwm(edges, finish):
    '''Chỉ dùng cạnh đo tại pad; độ rộng yêu cầu không tham gia phép đo.'''
    nominal, period = _CRITERIA['pulse_nominal_us'], _CRITERIA['period_nominal_us']
    wt, pt = _CRITERIA['pulse_tolerance_us'], _CRITERIA['period_tolerance_us']
    rises = [edge['t_us'] for edge in edges if edge['level'] == 1]
    widths = [b['t_us'] - a['t_us'] for a, b in zip(edges, edges[1:])
              if a['level'] == 1 and b['level'] == 0]
    periods = [b - a for a, b in zip(rises, rises[1:])]
    repeated = [i for i in range(1, len(edges)) if edges[i]['level'] == edges[i - 1]['level']]
    duties = [(b['t_us'] - a['t_us']) / (c['t_us'] - a['t_us'])
              for a, b, c in zip(edges, edges[1:], edges[2:])
              if (a['level'], b['level'], c['level']) == (1, 0, 1) and c['t_us'] > a['t_us']]
    bad_widths = [i for i, value in enumerate(widths) if abs(value - nominal) > wt]
    bad_periods = [i for i, value in enumerate(periods) if abs(value - period) > pt]
    bad_duties = [i for i, value in enumerate(duties)
                  if abs(value - _CRITERIA['duty_nominal']) > _CRITERIA['duty_tolerance']]
    boundary = [rises[0], finish - rises[-1]] if rises else []
    bad_boundary = not rises or any(value > period + pt for value in boundary)
    missing = sum(max(0, (value + period // 2) // period - 1) for value in periods)
    missing += sum(max(1, (value - 1) // period) for value in boundary if value > period + pt)
    if not rises:
        missing = finish // period
    unfinished = bool(edges and edges[-1]['level'] == 1 and finish - edges[-1]['t_us'] > nominal + wt)
    leading_high = bool(edges and edges[0]['level'] == 0 and edges[0]['t_us'] > nominal + wt)
    observable = (len(widths) >= _CRITERIA['minimum_pulses']
                  and len(periods) >= _CRITERIA['minimum_periods'] and len(duties) >= 2)
    ok = observable and not (repeated or bad_widths or bad_periods or bad_duties
                             or bad_boundary or unfinished or leading_high)
    return {'source': 'GPIO4_CHANGE_ISR', 'measured_ok': bool(ok), 'observable': observable,
            'edge_count': len(edges), 'high_widths_us': widths, 'rise_periods_us': periods,
            'duty_fractions': duties, 'repeated_levels': repeated, 'missing_cycles': missing,
            'bad_width_indices': bad_widths, 'bad_period_indices': bad_periods,
            'bad_duty_indices': bad_duties, 'rise_boundary_gaps_us': boundary,
            'boundary_failed': bad_boundary, 'unfinished_high': unfinished,
            'leading_high_overlong': leading_high}

def _speed_replay(header, records):
    '''Tái hiện tại thời điểm mẫu tuyệt đối; bỏ cửa sổ đầu và so chênh lệch count.'''
    config = SpeedEstimatorConfig(um_per_rev=header['um_per_rev'], direction=header['mt_direction'],
                                  window_samples=5, max_failures=0)
    estimator = SpeedEstimator(config)
    previous_observed = previous_replayed = None
    synchronized = False
    count_checks = speed_checks = ignored = 0
    count_mismatches, speed_mismatches = [], []
    for index, record in enumerate(records):
        now_ms = ((header['started_us'] + record['sample_us']) // 1000) & 0xFFFFFFFF
        estimator.update(now_ms, bool(record['flags'] & 1), record['mean_raw'])
        if previous_observed is not None:
            observed = record['counts'] - previous_observed
            expected = estimator.total_counts - previous_replayed
            count_checks += 1
            if observed != expected:
                count_mismatches.append({'index': index, 'observed_delta': observed, 'expected_delta': expected})
        previous_observed, previous_replayed = record['counts'], estimator.total_counts
        synchronized = synchronized or estimator.valid
        if not synchronized:
            ignored += 1
            continue
        speed_checks += 1
        observed_valid = bool(record['flags'] & 2)
        if record['speed_mm_s'] != estimator.speed_mm_s or observed_valid != estimator.valid:
            speed_mismatches.append({'index': index, 'sample_us': record['sample_us'],
                                     'observed_mm_s': record['speed_mm_s'], 'expected_mm_s': estimator.speed_mm_s,
                                     'observed_valid': observed_valid, 'expected_valid': estimator.valid})
    observable = count_checks > 0 and speed_checks > 0
    status = 'fail' if count_mismatches or speed_mismatches else ('pass' if observable else 'unknown')
    return {'status': status, 'observable': observable, 'config': config.to_dict(),
            'count_checks': count_checks, 'speed_checks': speed_checks, 'ignored_warmup': ignored,
            'count_mismatches': count_mismatches, 'speed_mismatches': speed_mismatches,
            'time_basis': 'Chia nguyên started_us + sample_us cho 1000, sau đó lấy modulo 2^32.'}

def analyze_capture(capture: dict) -> dict:
    '''Tách hợp lệ, hoàn tất, chất lượng dữ liệu và xác minh vật lý.'''
    result = {'capture_valid': False, 'capture_complete': False, 'data_quality_ok': False,
              'motion_verified': False, 'pwm_connector_verified': False,
              'mechanical_acceptance': 'unverified', 'software_criteria': dict(_CRITERIA),
              'raw_to_mean_replay': {'status': 'unknown',
                  'reason': 'Chưa tái hiện chính xác trạng thái cửa sổ trước capture và thời điểm cập nhật bộ thu mẫu.'}}
    try:
        _validate_capture(capture)
    except (ValueError, KeyError, TypeError) as exc:
        result['validation_errors'] = [str(exc)]
        return result
    h, end = capture['header'], capture['end']
    raw, control, edges, guards = (capture[key] for key in ('raw', 'control', 'edges', 'guards'))
    finish = end['ended_us']
    result.update(capture_valid=True, capture_complete=end['reason'] == 1, validation_errors=[])
    raw_summary = {'stored': len(raw), 'transport_invalid': sum(not (r['flags'] & 1) for r in raw),
                   'mean_invalid': sum(not (r['flags'] & 2) for r in raw),
                   'suspicious_words': sum(r['hi'] == r['lo'] == 255 for r in raw)}
    control_summary = {'stored': len(control), 'input_invalid': sum(not (r['flags'] & 1) for r in control),
                       'speed_invalid': sum(not (r['flags'] & 2) for r in control)}
    errors = {key: _counter(raw, key) for key in ('read_errors', 'glitches', 'timing_errors')}
    errors['control_errors'] = _counter(control, 'errors')
    gaps = {'raw': _gaps([r['t_us'] for r in raw], finish, 1000),
            'control': _gaps([r['t_us'] for r in control], finish, 10000),
            'control_samples': _gaps([r['sample_us'] for r in control if r['flags'] & 1],
                                      finish, 10000, boundaries=False)}
    pwm = _pwm(edges, finish)
    if h['flags'] & 4:
        pwm['source'] = 'GPIO4_MCPWM_CAPTURE'
        pwm['reference_bracket_max_us'] = 4
    pwm['setup_ok'] = bool(h['flags'] & 2)
    pwm['requested_us'] = [r['pwm_requested_us'] for r in control]
    pwm['requested_neutral_ok'] = bool(control) and all(
        r['pwm_requested_us'] == 1500 and r['effort_permille'] == 0 and r['state'] in (0, 1) for r in control)
    replay = _speed_replay(h, control)
    dropped = {key: end[key] for key in ('raw_dropped', 'control_dropped', 'edge_dropped', 'guard_dropped')}
    checks = {
        'neutral_only_missing': not (h['flags'] & 1),
        'pwm_setup_failed': not pwm['setup_ok'], 'requested_not_neutral': not pwm['requested_neutral_ok'],
        'raw_invalid': any(raw_summary[key] for key in ('transport_invalid', 'mean_invalid', 'suspicious_words')),
        # Cửa sổ đầu có thể chưa đủ lịch sử. Mất validity sau đó vẫn là lỗi.
        'control_invalid': bool(control_summary['input_invalid'] or any(not(r['flags'] & 2) for r in control[5:])),
        'error_counters_changed': any(value['changed'] for value in errors.values()),
        'data_gaps': any(not value['ok'] for value in gaps.values()),
        'dropped_records': any(dropped.values()), 'guard_triggered': bool(guards),
        'no_edges': not edges, 'pwm_measurement_failed': not pwm['measured_ok'],
        'insufficient_observability': len(raw) < 10 or not pwm['observable'] or not replay['observable'],
        'speed_replay_not_verified': replay['status'] != 'pass',
    }
    failures = [key for key, failed in checks.items() if failed]
    result.update(data_quality_ok=not failures, quality_failures=failures, raw=raw_summary,
                  control=control_summary, errors=errors, gaps=gaps, pwm=pwm, speed_replay=replay,
                  guards=list(guards), dropped=dropped, end=dict(end))
    return result
