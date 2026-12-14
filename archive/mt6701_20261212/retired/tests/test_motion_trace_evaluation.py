'''Dữ liệu tổng hợp độc lập; không thể dùng kết quả làm xác nhận chuyển động thật.'''
import binascii
from copy import deepcopy
import struct
import pytest

from autopark.evaluation.motion_trace import analyze_motion_trace
from autopark.transport.diagnostic_recorder import decode_capture

ZERO = bytes(1)
_LAYOUTS = [
    ('<IQIibbBB', 'boot_id started_us duration_us um_per_rev mt_direction esc_direction flags reset_reason'),
    ('<IiHBBIIIB', 't_us sample_us mean_raw hi lo read_errors glitches timing_errors flags'),
    ('<IiiqiIHHhBB', 't_us sample_us received_us counts speed_mm_s errors mean_raw pwm_requested_us effort_permille state flags'),
    ('<IB', 't_us level'), ('<II', 't_us loop_gap_ms'),
    ('<9IBI', 'ended_us raw_count control_count edge_count guard_count raw_dropped control_dropped edge_dropped guard_dropped reason rejected_commands'),
]

def capture(pulse=True, step=-20):
    '''Góc có dấu độc lập với xung yêu cầu; tốc độ kỳ vọng tính bằng số nguyên.'''
    def pwm(t):
        return 1530 if pulse and 1000000 <= t < 1200000 else 1500
    raw, control, edges = [], [], []
    for t in range(0, 4000000, 1000):
        angle = (5000 + (t // 1000) * (step // 10)) % 16384
        raw.append(dict(t_us=t, sample_us=t, mean_raw=angle, hi=angle >> 6, lo=(angle & 63) << 2,
                        read_errors=0, glitches=0, timing_errors=0, flags=3))
    speed = (abs(step) * 5 * 220980 // 16384 // 50) * (-1 if step < 0 else 1)
    for i, t in enumerate(range(0, 4000000, 10000)):
        control.append(dict(t_us=t, sample_us=t, received_us=t, counts=i * step,
                            speed_mm_s=speed if i >= 5 else 0, errors=0,
                            mean_raw=(5000 + i * step) % 16384, pwm_requested_us=pwm(t),
                            effort_permille=60 if pwm(t) != 1500 else 0,
                            state=3 if pwm(t) != 1500 else 1, flags=3 if i >= 5 else 1))
    for t in range(0, 4000000, 20000):
        edges.extend([dict(t_us=t, level=1), dict(t_us=t + pwm(t), level=0)])
    return dict(capture_id=42,
                header=dict(boot_id=7, started_us=1000000, duration_us=4000000, um_per_rev=220980,
                            mt_direction=1, esc_direction=1, flags=2, reset_reason=1),
                raw=raw, control=control, edges=edges, guards=[],
                end=dict(ended_us=4000000, raw_count=len(raw), control_count=len(control),
                         edge_count=len(edges), guard_count=0, raw_dropped=0, control_dropped=0,
                         edge_dropped=0, guard_dropped=0, reason=1, rejected_commands=0))

def dump(c):
    rows = [(0, c['header'])]
    for kind, key in enumerate(('raw', 'control', 'edges', 'guards'), 1):
        rows.extend((kind, row) for row in c[key])
    rows.append((5, c['end']))
    frames = []
    for sequence, (kind, row) in enumerate(rows):
        fmt, names = _LAYOUTS[kind]
        raw = struct.pack('<BBIH', 2, 0xA0 + kind, c['capture_id'], sequence)
        raw += struct.pack(fmt, *(row[name] for name in names.split()))
        packet = raw + struct.pack('<H', binascii.crc_hqx(raw, 0xFFFF))
        frames.append(b''.join(bytes((len(p) + 1,)) + p for p in packet.split(ZERO)) + ZERO)
    return b''.join(frames)

def test_independent_dump_signed_replay_and_no_physical_inference():
    original = capture()
    c = decode_capture(dump(original))
    before = deepcopy(c)
    result = analyze_motion_trace(c)
    assert c == before == original
    assert result['capture_complete'] and result['data_quality_ok']
    assert result['pwm_exercised'] and result['pwm_match_status'] == 'pass'
    assert result['speed_replay']['status'] == 'pass'
    assert not result['motion_verified'] and not result['esc_connector_verified']
    assert result['ranges']['pulse']['speed_mm_s'] == [-26, -26]
    assert result['ranges']['pulse']['counts_delta'] < 0
    assert result['ranges']['baseline']['end_us'] == 1000000
    assert result['ranges']['post']['start_us'] == 1200000

@pytest.mark.parametrize('mutation', ['duplicate', 'missing', 'crc'])
def test_dump_replay_missing_frame_and_crc_rejected(mutation):
    frames = dump(capture())[:-1].split(ZERO)
    if mutation == 'duplicate':
        frames.insert(10, frames[10])
    elif mutation == 'missing':
        del frames[10]
    else:
        broken = bytearray(frames[10])
        broken[-1] ^= 1
        frames[10] = bytes(broken)
    with pytest.raises(ValueError):
        decode_capture(ZERO.join(frames) + ZERO)

def test_all_neutral_is_not_motion_acceptance_and_states_zero_to_four_are_allowed():
    c = capture(pulse=False, step=0)
    for state in range(5):
        c['control'][state]['state'] = state
    result = analyze_motion_trace(c)
    assert result['data_quality_ok'] and result['pwm_match_status'] == 'pass'
    assert not result['pwm_exercised'] and not result['motion_verified']
    assert result['ranges']['pulse'] is None

@pytest.mark.parametrize('key', ['speed_mm_s', 'counts'])
def test_speed_replay_mismatch(key):
    c = capture()
    c['control'][100][key] += 1
    result = analyze_motion_trace(c)
    assert result['speed_replay']['status'] == 'fail'
    assert 'speed_replay_not_verified' in result['quality_failures']

@pytest.mark.parametrize('group,prefix', [('raw', 'raw'), ('control', 'control'), ('edges', 'edge')])
def test_missing_samples_or_edges_fail(group, prefix):
    c = capture()
    c[group].pop(101)
    c['end'][prefix + '_count'] -= 1
    result = analyze_motion_trace(c)
    assert result['capture_valid'] and not result['data_quality_ok']
    if group == 'edges':
        assert result['pwm']['repeated_levels'] and result['pwm_match_status'] == 'fail'
    else:
        assert 'data_gaps' in result['quality_failures']

@pytest.mark.parametrize('shift', [9, -9])
def test_width_mismatch_beyond_tolerance(shift):
    c = capture()
    c['edges'][103]['t_us'] += shift
    result = analyze_motion_trace(c)
    assert result['pwm_match_status'] == 'fail' and not result['data_quality_ok']

def test_period_error_and_repeated_sample_time_fail():
    c = capture()
    for index in (100, 101):
        c['edges'][index]['t_us'] += 101
    c['control'][100]['sample_us'] = c['control'][99]['sample_us']
    result = analyze_motion_trace(c)
    assert result['pwm']['bad_period_indices']
    assert result['gaps']['control_samples']['nonpositive_intervals'] == 1
    assert not result['data_quality_ok']

def test_matching_uses_preceding_period_never_future_request():
    c = capture()
    c['edges'][101]['t_us'] = 1000000 + 1500
    assert analyze_motion_trace(c)['pwm_match_status'] == 'pass'
    c['edges'][99]['t_us'] = 980000 + 1530
    assert analyze_motion_trace(c)['pwm_match_status'] == 'fail'

@pytest.mark.parametrize('requested', [False, True])
def test_exercise_needs_requested_and_observed_non_neutral(requested):
    c = capture(pulse=requested)
    if requested:
        for index in range(1, len(c['edges']), 2):
            c['edges'][index]['t_us'] = c['edges'][index - 1]['t_us'] + 1500
    else:
        c['edges'][101]['t_us'] += 30
    result = analyze_motion_trace(c)
    assert not result['pwm_exercised'] and result['pwm_match_status'] == 'fail'

def test_invalid_samples_counters_and_guards_remain_evidence():
    c = capture()
    c['raw'][100]['flags'] = 0
    for row in c['raw'][100:]:
        row['read_errors'] = 1
    c['guards'] = [dict(t_us=1100000, loop_gap_ms=25)]
    c['end']['guard_count'] = 1
    before = deepcopy(c)
    result = analyze_motion_trace(c)
    assert c == before and result['raw']['stored'] == 4000
    assert result['raw']['transport_invalid'] == 1
    assert result['errors']['read_errors']['increase'] == result['errors']['read_errors']['delta'] == 1
    assert result['guard_hits'] == 1 and result['ranges']['pulse']['guards'] == c['guards']
    assert not result['data_quality_ok']

@pytest.mark.parametrize('flags,failure', [(0, 'pwm_setup_failed'), (3, 'neutral_only_flag_set')])
def test_motion_header_flags(flags, failure):
    c = capture()
    c['header']['flags'] = flags
    assert failure in analyze_motion_trace(c)['quality_failures']

def test_incomplete_invalid_and_unobservable_have_explicit_results():
    c = capture()
    c['end']['reason'] = 2
    result = analyze_motion_trace(c)
    assert not result['capture_complete'] and not result['data_quality_ok']
    c['edges'] = []
    c['end']['edge_count'] = 0
    assert analyze_motion_trace(c)['pwm_match_status'] == 'unknown'
    c['control'][0]['state'] = 5
    result = analyze_motion_trace(c)
    assert not result['capture_valid'] and result['quality_failures'] == ['invalid_capture']


@pytest.mark.parametrize('key,value',[('um_per_rev',232478),('mt_direction',-1),('esc_direction',-1)])
def test_changed_calibration_cannot_pass(key,value):
    c=capture();c['header'][key]=value
    result=analyze_motion_trace(c)
    assert not result['data_quality_ok']
    # Đổi riêng nhãn chiều nhưng giữ số tốc độ cũ phải thất bại khi phát lại.
    expected='speed_replay_not_verified' if key=='mt_direction' else 'invalid_capture'
    assert result['quality_failures']==[expected]


def test_hardware_capture_keeps_same_pwm_tolerance():
    """Đổi nguồn timestamp không được biến xung thực sai thành đạt."""
    c=capture();c['header']['flags']|=4
    r=analyze_motion_trace(c)
    assert r['data_quality_ok'] and r['pwm']['source']=='GPIO4_MCPWM_CAPTURE'
    c['edges'][11]['t_us']+=25
    r=analyze_motion_trace(c)
    assert not r['data_quality_ok'] and 'pwm_not_verified' in r['quality_failures']


def test_rejected_commands_are_not_promoted_to_clean_trace():
    c=capture();c['end']['rejected_commands']=1
    result=analyze_motion_trace(c)
    assert not result['data_quality_ok'] and 'commands_rejected' in result['quality_failures']
