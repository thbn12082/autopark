'''Kiểm thử đối kháng ngoại tuyến; tự đóng gói dây, không dùng bộ mã hóa chẩn đoán.'''

import struct

import pytest

from autopark.transport.protocol import cobs_encode, crc16_ccitt_false
from autopark.transport.diagnostic_recorder import decode_capture
from autopark.evaluation.diagnostic_recorder import analyze_capture

ZERO = bytes([0])
CAPTURE_ID = 0x1234ABCD
A0, A1, A2, A3, A4, A5 = range(0xA0, 0xA6)
GROUPS = ((A1, 'raw'), (A2, 'control'), (A3, 'edges'), (A4, 'guards'))
COUNTS = {'raw': 'raw_count', 'control': 'control_count',
          'edges': 'edge_count', 'guards': 'guard_count'}
LAYOUTS = {
    A0: ('<IQIibbBB', (
        'boot_id', 'started_us', 'duration_us', 'um_per_rev',
        'mt_direction', 'esc_direction', 'flags', 'reset_reason')),
    A1: ('<IiHBBIIIB', (
        't_us', 'sample_us', 'mean_raw', 'hi', 'lo', 'read_errors',
        'glitches', 'timing_errors', 'flags')),
    A2: ('<IiiqiIHHhBB', (
        't_us', 'sample_us', 'received_us', 'counts', 'speed_mm_s',
        'errors', 'mean_raw', 'pwm_requested_us', 'effort_permille',
        'state', 'flags')),
    A3: ('<IB', ('t_us', 'level')),
    A4: ('<II', ('t_us', 'loop_gap_ms')),
    A5: ('<9IBI', (
        'ended_us', 'raw_count', 'control_count', 'edge_count',
        'guard_count', 'raw_dropped', 'control_dropped', 'edge_dropped',
        'guard_dropped', 'reason', 'rejected_commands')),
}


def _raw(t_us, mean=1000):
    return dict(t_us=t_us, sample_us=t_us, mean_raw=mean,
                hi=(mean >> 6) & 255, lo=(mean & 63) << 2,
                read_errors=0, glitches=0, timing_errors=0, flags=3)


def _sync_counts(capture):
    for group, field in COUNTS.items():
        capture['end'][field] = len(capture[group])


def _capture(moving=False):
    '''Dữ liệu tổng hợp xác định; không phải kết quả đo phần cứng.'''
    step = 16 if moving else 0
    duration = 400000
    capture = {
        'capture_id': CAPTURE_ID,
        'header': dict(boot_id=7, started_us=12000000000,
                       duration_us=duration, um_per_rev=220980,
                       mt_direction=1, esc_direction=1, flags=3, reset_reason=1),
        'raw': [_raw(t, 1000 + step * (t // 10000))
                for t in range(0, duration, 1000)],
        'control': [], 'edges': [], 'guards': [],
        'end': dict(ended_us=duration, raw_count=0, control_count=0,
                    edge_count=0, guard_count=0, raw_dropped=0,
                    control_dropped=0, edge_dropped=0, guard_dropped=0,
                    reason=1, rejected_commands=0),
    }
    for i, t in enumerate(range(0, duration, 10000)):
        # Hai phép chia nguyên dương giống công thức C++ đã được cung cấp.
        speed = ((5 * step * 220980) // 16384) // 50 if i >= 5 else 0
        capture['control'].append(dict(
            t_us=t, sample_us=t, received_us=t, counts=(1 << 40) + 321 + i * step,
            speed_mm_s=speed, errors=0, mean_raw=1000 + i * step,
            pwm_requested_us=1500, effort_permille=0, state=0,
            flags=3 if i >= 5 else 1))
    for rise in range(1000, duration - 1500, 20000):
        capture['edges'].extend([dict(t_us=rise, level=1),
                                 dict(t_us=rise + 1500, level=0)])
    _sync_counts(capture)
    return capture


def _records(capture):
    result = [(A0, capture['header'])]
    for kind, group in GROUPS:
        result.extend((kind, row) for row in capture[group])
    return result + [(A5, capture['end'])]


def _payload(kind, row):
    if isinstance(row, bytes):
        return row
    fmt, fields = LAYOUTS[kind]
    return struct.pack(fmt, *(row[field] for field in fields))


def _packet(kind, row, sequence, capture_id=CAPTURE_ID, version=2):
    body = struct.pack('<BBIH', version, kind, capture_id, sequence)
    body += _payload(kind, row)
    return body + struct.pack('<H', crc16_ccitt_false(body))


def _wire(capture, records=None, sequences=None, capture_ids=None, versions=None):
    records = _records(capture) if records is None else records
    sequences, capture_ids, versions = sequences or {}, capture_ids or {}, versions or {}
    frames = []
    for i, (kind, row) in enumerate(records):
        packet = _packet(kind, row, sequences.get(i, i),
                         capture_ids.get(i, capture['capture_id']), versions.get(i, 2))
        frames.append(cobs_encode(packet) + ZERO)
    return b''.join(frames)


def _reject(data):
    with pytest.raises(ValueError):
        decode_capture(data)


def _report(capture):
    report = analyze_capture(decode_capture(_wire(capture)))
    assert isinstance(report['capture_complete'], bool)
    assert isinstance(report['data_quality_ok'], bool)
    assert report['motion_verified'] is False
    assert report['pwm_connector_verified'] is False
    return report


def _bad_quality(capture, complete=True):
    report = _report(capture)
    assert report['capture_complete'] is complete
    assert report['data_quality_ok'] is False


def _unsafe(capture):
    # Ràng buộc an toàn có thể bị chặn ở giải mã hoặc ở đánh giá.
    try:
        decoded = decode_capture(_wire(capture))
    except ValueError:
        return
    report = analyze_capture(decoded)
    assert report['data_quality_ok'] is False
    assert report['motion_verified'] is False
    assert report['pwm_connector_verified'] is False


def test_nominal_stationary_capture_is_observable_but_not_physically_verified():
    capture = _capture()
    decoded = decode_capture(_wire(capture))
    assert decoded['capture_id'] == CAPTURE_ID
    assert decoded['header']['started_us'] == 12000000000
    for group, count in COUNTS.items():
        assert len(decoded[group]) == decoded['end'][count] == len(capture[group])
    report = _report(capture)
    assert report['capture_complete'] is True
    assert report['data_quality_ok'] is True


def test_signed_lookback_is_not_reinterpreted_as_unsigned():
    capture = _capture()
    capture['raw'][0]['sample_us'] = -4000
    capture['control'][0].update(sample_us=-2000, received_us=-1000)
    decoded = decode_capture(_wire(capture))
    assert decoded['raw'][0]['sample_us'] == -4000
    assert decoded['control'][0]['sample_us'] == -2000
    assert decoded['control'][0]['received_us'] == -1000


def test_leading_zero_is_allowed():
    assert decode_capture(ZERO + _wire(_capture()))['capture_id'] == CAPTURE_ID


@pytest.mark.parametrize('duration', [100000, 4000000])
def test_duration_limits_are_inclusive(duration):
    capture = _capture()
    capture['header']['duration_us'] = duration
    capture['end']['ended_us'] = duration
    for _, group in GROUPS:
        capture[group] = [row for row in capture[group] if row['t_us'] < duration]
    _sync_counts(capture)
    assert decode_capture(_wire(capture))['header']['duration_us'] == duration


def test_corrupted_crc_is_rejected_without_changing_payload():
    capture = _capture()
    frames = _wire(capture).split(ZERO)[:-1]
    packet = bytearray(_packet(A1, capture['raw'][0], 1))
    packet[-1] ^= 128
    frames[1] = cobs_encode(bytes(packet))
    _reject(ZERO.join(frames) + ZERO)


@pytest.mark.parametrize('location', ['header', 'raw', 'end'])
def test_normal_vehicle_version_is_rejected_anywhere(location):
    capture = _capture()
    index = {'header': 0, 'raw': 1, 'end': len(_records(capture)) - 1}[location]
    _reject(_wire(capture, versions={index: 1}))


@pytest.mark.parametrize('index,sequence', [(0, 1), (1, 0), (2, 3), (2, 65535)])
def test_sequences_must_start_at_zero_and_be_contiguous(index, sequence):
    _reject(_wire(_capture(), sequences={index: sequence}))


def test_capture_id_must_be_nonzero_and_consistent():
    capture = _capture()
    _reject(_wire(capture, capture_ids={10: CAPTURE_ID + 1}))
    capture['capture_id'] = 0
    _reject(_wire(capture))


def test_two_complete_captures_are_not_one_dump():
    first, second = _capture(), _capture()
    second['capture_id'] += 1
    _reject(_wire(first) + _wire(second))


def test_type_reordering_is_rejected_even_with_recomputed_sequence_and_crc():
    capture = _capture()
    records = _records(capture)
    records.insert(1, records.pop(1 + len(capture['raw'])))
    _reject(_wire(capture, records=records))


@pytest.mark.parametrize('change', ['missing_end', 'duplicate_end', 'duplicate_header'])
def test_required_unique_header_and_footer(change):
    capture = _capture()
    records = _records(capture)
    if change == 'missing_end':
        records.pop()
    elif change == 'duplicate_end':
        records.append(records[-1])
    else:
        records.insert(1, records[0])
    _reject(_wire(capture, records=records))


@pytest.mark.parametrize('change', ['empty', 'zero_only', 'prefix', 'suffix',
                                    'missing_delimiter', 'truncated', 'bad_cobs'])
def test_strict_dump_rejects_text_partial_frames_and_bad_cobs(change):
    wire = _wire(_capture())
    cases = dict(empty=b'', zero_only=ZERO, prefix=b'HELLO' + wire,
                 suffix=wire + b'STATUS', missing_delimiter=wire[:-1],
                 truncated=wire[:-9], bad_cobs=bytes([5, 1, 2, 0]) + wire)
    _reject(cases[change])


@pytest.mark.parametrize('kind', [A0, A1, A2, A3, A4, A5])
@pytest.mark.parametrize('extra', [False, True])
def test_exact_payload_lengths(kind, extra):
    capture = _capture()
    capture['guards'] = [dict(t_us=50000, loop_gap_ms=100)]
    _sync_counts(capture)
    records = _records(capture)
    index = next(i for i, (tag, _) in enumerate(records) if tag == kind)
    payload = _payload(*records[index])
    records[index] = (kind, payload + ZERO if extra else payload[:-1])
    _reject(_wire(capture, records=records))


def test_unknown_type_and_oversized_frame_with_valid_crc():
    capture = _capture()
    for kind, payload in [(0xAF, b''), (A1, bytes(100))]:
        records = _records(capture)
        records[1] = (kind, payload)
        _reject(_wire(capture, records=records))


@pytest.mark.parametrize('group', ['header', 'raw', 'control'])
@pytest.mark.parametrize('unknown_bit', [4, 128])
def test_unknown_flag_bits_are_rejected(group, unknown_bit):
    capture = _capture()
    row = capture[group] if group == 'header' else capture[group][0]
    row['flags'] |= unknown_bit
    _reject(_wire(capture))


@pytest.mark.parametrize('group,field,value', [
    ('header', 'duration_us', 0), ('header', 'duration_us', 99999),
    ('header', 'duration_us', 4000001), ('header', 'duration_us', 0xFFFFFFFF),
    ('header', 'um_per_rev', 0), ('header', 'um_per_rev', -1),
    ('header', 'mt_direction', 0), ('header', 'esc_direction', 2),
    ('raw', 'mean_raw', 16384), ('control', 'mean_raw', 65535),
    ('edges', 'level', 2), ('edges', 'level', 255),
    ('end', 'ended_us', 400001), ('end', 'reason', 0),
    ('end', 'reason', 4), ('end', 'reason', 255),
])
def test_invalid_ranges_are_rejected(group, field, value):
    capture = _capture()
    row = capture[group] if group in ('header', 'end') else capture[group][0]
    row[field] = value
    _reject(_wire(capture))


@pytest.mark.parametrize('group', ['raw', 'control', 'edges', 'guards'])
@pytest.mark.parametrize('extra', [0, 1])
def test_record_timestamp_must_be_strictly_before_deadline(group, extra):
    capture = _capture()
    capture['guards'] = [dict(t_us=1000, loop_gap_ms=100)]
    capture[group][-1]['t_us'] = capture['header']['duration_us'] + extra
    _sync_counts(capture)
    _reject(_wire(capture))


@pytest.mark.parametrize('group', ['raw', 'control', 'edges', 'guards'])
def test_timestamp_regression_inside_each_type_is_rejected(group):
    capture = _capture()
    capture['guards'] = [dict(t_us=10000, loop_gap_ms=100),
                          dict(t_us=20000, loop_gap_ms=100)]
    capture[group][2 if len(capture[group]) > 2 else 1]['t_us'] = 0
    _sync_counts(capture)
    _reject(_wire(capture))


def test_equal_timestamps_and_cross_type_time_restart_are_allowed():
    capture = _capture()
    capture['raw'][1] = dict(capture['raw'][0])
    decoded = decode_capture(_wire(capture))
    assert decoded['raw'][0]['t_us'] == decoded['raw'][1]['t_us']
    assert decoded['control'][0]['t_us'] < decoded['raw'][-1]['t_us']


@pytest.mark.parametrize('field', list(COUNTS.values()))
def test_absurd_footer_counts_are_rejected(field):
    capture = _capture()
    capture['end'][field] = 0xFFFFFFFF
    _reject(_wire(capture))


def test_small_footer_count_mismatch_is_rejected():
    capture = _capture()
    capture['end']['raw_count'] += 1
    _reject(_wire(capture))


@pytest.mark.parametrize('group,limit', [('raw', 4200), ('control', 512),
                                        ('edges', 512), ('guards', 64)])
def test_capacity_cannot_be_exceeded_even_with_matching_footer(group, limit):
    capture = _capture()
    row = dict(t_us=0, loop_gap_ms=100) if group == 'guards' else capture[group][0]
    capture[group] = [dict(row) for _ in range(limit + 1)]
    _sync_counts(capture)
    _reject(_wire(capture))


@pytest.mark.parametrize('group', ['raw', 'control', 'edges'])
def test_missing_observations_are_not_good_quality(group):
    capture = _capture()
    capture[group] = []
    _sync_counts(capture)
    _bad_quality(capture)


def test_invalid_raw_word_is_preserved_as_nonmeasurement():
    capture = _capture()
    capture['raw'][100].update(flags=0, mean_raw=65535, hi=255, lo=255)
    row = decode_capture(_wire(capture))['raw'][100]
    assert (row['mean_raw'], row['hi'], row['lo'], row['flags']) == (65535, 255, 255, 0)
    _bad_quality(capture)


@pytest.mark.parametrize('field', ['read_errors', 'glitches', 'timing_errors'])
def test_increasing_raw_counters_fail_quality(field):
    capture = _capture()
    for row in capture['raw'][150:]:
        row[field] = 1
    _bad_quality(capture)


def test_increasing_control_errors_fail_quality():
    capture = _capture()
    for row in capture['control'][15:]:
        row['errors'] = 1
    _bad_quality(capture)


def test_stable_historical_errors_are_not_new_errors():
    capture = _capture()
    for group, field in [('raw', 'read_errors'), ('control', 'errors')]:
        for row in capture[group]:
            row[field] = 7
    assert _report(capture)['data_quality_ok'] is True


@pytest.mark.parametrize('group', ['raw', 'control'])
def test_large_observation_gap_fails_quality(group):
    capture = _capture()
    capture[group] = [r for r in capture[group] if not 100000 <= r['t_us'] < 200000]
    _sync_counts(capture)
    _bad_quality(capture)


def test_loop_guard_and_failed_pwm_setup_fail_quality():
    capture = _capture()
    capture['guards'] = [dict(t_us=123000, loop_gap_ms=250)]
    _sync_counts(capture)
    _bad_quality(capture)
    capture = _capture()
    capture['header']['flags'] = 1
    _bad_quality(capture)


@pytest.mark.parametrize('requested', [1100, 1700])
def test_declared_neutral_cannot_hide_nonneutral_requested_pwm(requested):
    capture = _capture()
    capture['control'][20]['pwm_requested_us'] = requested
    _unsafe(capture)


@pytest.mark.parametrize('effort', [-100, 100])
def test_neutral_capture_cannot_hide_nonzero_effort(effort):
    capture = _capture()
    capture['control'][20]['effort_permille'] = effort
    _unsafe(capture)


def test_repeated_edge_level_fails_quality():
    capture = _capture()
    capture['edges'][10]['level'] = capture['edges'][9]['level']
    _bad_quality(capture)


def test_missing_whole_pwm_cycle_fails_quality():
    capture = _capture()
    del capture['edges'][8:10]
    _sync_counts(capture)
    _bad_quality(capture)


@pytest.mark.parametrize('fault', ['width', 'period'])
def test_measured_waveform_is_checked_independently_of_requested_pwm(fault):
    capture = _capture()
    if fault == 'width':
        for row in capture['edges'][1::2]:
            row['t_us'] += 1000
    else:
        capture['edges'] = []
        for rise in range(1000, 398500, 30000):
            capture['edges'].extend([dict(t_us=rise, level=1),
                                     dict(t_us=rise + 1500, level=0)])
    _sync_counts(capture)
    assert all(row['pwm_requested_us'] == 1500 for row in capture['control'])
    _bad_quality(capture)


def test_speed_replay_uses_count_deltas_with_large_existing_history():
    capture = _capture(moving=True)
    assert capture['control'][0]['counts'] > (1 << 32)
    assert _report(capture)['data_quality_ok'] is True


def test_first_window_may_contain_speed_from_precapture_history():
    capture = _capture(moving=True)
    for row in capture['control'][:5]:
        row.update(speed_mm_s=777, flags=3)
    assert _report(capture)['data_quality_ok'] is True


@pytest.mark.parametrize('field', ['speed_mm_s', 'counts'])
def test_wrong_speed_or_count_delta_after_warmup_fails_quality(field):
    capture = _capture(moving=True)
    capture['control'][20][field] += 1000
    _bad_quality(capture)


def test_invalid_input_and_new_cold_window_are_not_valid_measurements():
    capture = _capture()
    capture['control'][12].update(flags=0, speed_mm_s=0)
    for row in capture['control'][13:18]:
        row.update(flags=1, speed_mm_s=0)
    for row in capture['control'][12:]:
        row['errors'] = 1
    capture['raw'][120].update(flags=0, mean_raw=65535, hi=255, lo=255)
    for row in capture['raw'][120:]:
        row['read_errors'] = 1
    _bad_quality(capture)


def test_abort_is_not_complete_even_with_consistent_counts():
    capture = _capture()
    capture['end']['reason'] = 2
    assert _report(capture)['capture_complete'] is False


def test_real_capacity_overflow_is_incomplete_and_bad_quality():
    capture = _capture()
    capture['header']['duration_us'] = 4000000
    capture['raw'] = [_raw(i * 900) for i in range(4200)]
    capture['end'].update(ended_us=3780000, reason=3, raw_dropped=1)
    _sync_counts(capture)
    _bad_quality(capture, complete=False)


def test_rejected_commands_metadata_survives_decode():
    capture = _capture()
    capture['end']['rejected_commands'] = 19
    assert decode_capture(_wire(capture))['end']['rejected_commands'] == 19
