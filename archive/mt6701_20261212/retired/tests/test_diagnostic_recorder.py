'''Kiểm ngoại tuyến bằng bộ đệm bộ nhớ; không mở cổng hay truy cập phần cứng.'''
from copy import deepcopy
import struct

import pytest

from autopark.evaluation.diagnostic_recorder import analyze_capture
from autopark.transport.diagnostic_recorder import decode_capture, encode_frame
from autopark.transport.protocol import crc16_ccitt_false, cobs_encode, cobs_decode
from autopark.transport.speed_estimator import SpeedEstimator, SpeedEstimatorConfig

_ZERO = bytes((0,))
_LAYOUTS = [(0xA0, 'header', '<IQIibbBB'), (0xA1, 'raw', '<IiHBBIIIB'),
            (0xA2, 'control', '<IiiqiIHHhBB'), (0xA3, 'edges', '<IB'),
            (0xA4, 'guards', '<II'), (0xA5, 'end', '<9IBI')]

def _footer(capture, reason=1, ended=None, drops=(0, 0, 0, 0)):
    capture['end'] = dict(ended_us=capture['header']['duration_us'] if ended is None else ended,
                          raw_count=len(capture['raw']), control_count=len(capture['control']),
                          edge_count=len(capture['edges']), guard_count=len(capture['guards']),
                          raw_dropped=drops[0], control_dropped=drops[1], edge_dropped=drops[2],
                          guard_dropped=drops[3], reason=reason, rejected_commands=0)
    return capture

def _capture(step=4, cold=False, bad=None):
    header = dict(boot_id=17, started_us=2000321, duration_us=200000, um_per_rev=220980,
                  mt_direction=1, esc_direction=1, flags=3, reset_reason=1)
    capture = dict(capture_id=42, header=header, raw=[], control=[], edges=[], guards=[])
    for t in range(0, header['duration_us'], 1000):
        word = (1000 + step * (10 + t // 10000)) % 16384
        capture['raw'].append(dict(t_us=t, sample_us=t - 4500, mean_raw=word, hi=word >> 6,
                                   lo=(word & 63) << 2, read_errors=7, glitches=0, timing_errors=0, flags=3))
    estimator = SpeedEstimator(SpeedEstimatorConfig(220980, 1, 5, max_failures=0))
    for i in range(0 if cold else -10, 20):
        t = i * 10000
        sample = t - 4500 + (i % 3) * 400
        word, ok = (1000 + step * (i + 10)) % 16384, i != bad
        estimator.update((header['started_us'] + sample) // 1000, ok, word)
        if i >= 0:
            capture['control'].append(dict(t_us=t, sample_us=sample, received_us=t - 100,
                counts=5000 + estimator.total_counts, speed_mm_s=estimator.speed_mm_s,
                errors=estimator.read_errors + estimator.glitches, mean_raw=word, pwm_requested_us=1500,
                effort_permille=0, state=0, flags=int(ok) | (int(estimator.valid) << 1)))
    for t in range(0, header['duration_us'], 20000):
        capture['edges'].extend([dict(t_us=t, level=1), dict(t_us=t + 1500, level=0)])
    return _footer(capture)

def _dump(capture, layouts=None):
    # Thứ tự trường fixture được viết độc lập theo đặc tả trên dây.
    frames = []
    for kind, key, fmt in _LAYOUTS if layouts is None else layouts:
        records = [capture[key]] if key in ('header', 'end') else capture[key]
        for record in records:
            frames.append(encode_frame(kind, capture['capture_id'], len(frames), struct.pack(fmt, *record.values())))
    return b''.join(frames)

def _analyze(capture):
    return analyze_capture(decode_capture(_dump(capture)))

@pytest.mark.parametrize('step', [4, -4, 0])
def test_valid_signed_and_stationary_capture(step):
    capture = decode_capture(_ZERO * 2 + _dump(_capture(step)))
    result = analyze_capture(capture)
    assert capture['raw'][0]['sample_us'] == -4500
    assert capture['control'][0]['received_us'] == -100
    assert result['capture_valid'] and result['capture_complete'] and result['data_quality_ok']
    assert result['speed_replay']['status'] == 'pass'
    assert result['pwm']['high_widths_us'] == [1500] * 10
    assert result['pwm']['rise_periods_us'] == [20000] * 9
    assert result['pwm']['duty_fractions'] == pytest.approx([0.075] * 9)
    assert result['raw_to_mean_replay']['status'] == 'unknown'
    assert not result['motion_verified'] and not result['pwm_connector_verified']
    if step < 0:
        assert all(record['speed_mm_s'] < 0 for record in capture['control'])

def test_corruption_and_truncation():
    payload = _dump(_capture())
    parts = payload.split(_ZERO)
    damaged = bytearray(cobs_decode(parts[1]))
    damaged[8] ^= 1
    parts[1] = cobs_encode(bytes(damaged))
    broken = [_ZERO.join(parts), payload[:-1], payload[:-5], b'HELLO' + payload, payload + _ZERO,
              payload[:payload.rfind(_ZERO, 0, -1) + 1], bytes((255,)) + _ZERO]
    for data in broken:
        with pytest.raises(ValueError):
            decode_capture(data)


def test_negative_mount_direction_is_replayed_from_header():
    """Góc giảm phải ra tốc độ tiến khi gá đã kiểm có direction=-1."""
    c=_capture(step=-4)
    c['header']['mt_direction']=-1
    for r in c['control']:
        r['speed_mm_s']=-r['speed_mm_s']
    a=_analyze(c)
    assert a['speed_replay']['status']=='pass'
    assert a['speed_replay']['config']['direction']==-1
    c['header']['mt_direction']=1
    assert _analyze(c)['speed_replay']['status']=='fail'


def test_hardware_edge_source_is_preserved_in_neutral_report():
    c=_capture(step=0)
    c['header']['flags']|=4
    result=_analyze(c)
    assert result['data_quality_ok']
    assert result['pwm']['source']=='GPIO4_MCPWM_CAPTURE'

@pytest.mark.parametrize('field,value', [(0, 1), (1, 255), (2, 0), (2, 43), (3, 8)])
def test_envelope_rejections_with_correct_crc(field, value):
    parts = _dump(_capture()).split(_ZERO)
    packet = cobs_decode(parts[1])
    envelope = list(struct.unpack('<BBIH', packet[:8]))
    envelope[field] = value
    raw = struct.pack('<BBIH', *envelope) + packet[8:-2]
    parts[1] = cobs_encode(raw + struct.pack('<H', crc16_ccitt_false(raw)))
    with pytest.raises(ValueError):
        decode_capture(_ZERO.join(parts))

@pytest.mark.parametrize('group,key,value', [
    ('header', 'flags', 8), ('header', 'duration_us', 99999), ('header', 'um_per_rev', 220981),
    ('header', 'mt_direction', 0), ('header', 'esc_direction', -1), ('end', 'reason', 0),
    ('end', 'raw_count', 201), ('end', 'ended_us', 199999), ('raw', 'mean_raw', 16384),
    ('raw', 'flags', 4), ('raw', 'sample_us', 1), ('raw', 't_us', 200000),
    ('control', 'state', 5), ('control', 'flags', 4), ('control', 'received_us', 1),
    ('control', 'effort_permille', 1001), ('edges', 'level', 2),
])
def test_payload_ranges_and_counts(group, key, value):
    capture = _capture()
    target = capture[group] if group in ('header', 'end') else capture[group][0]
    target[key] = value
    with pytest.raises(ValueError):
        decode_capture(_dump(capture))

def test_type_order_and_timestamp_order():
    capture = _capture()
    with pytest.raises(ValueError):
        decode_capture(_dump(capture, [_LAYOUTS[i] for i in (0, 2, 1, 3, 4, 5)]))
    capture['raw'][2]['t_us'] = 999
    with pytest.raises(ValueError):
        decode_capture(_dump(capture))

def test_overflow_and_capacity():
    capture = _capture()
    seed = capture['control'][0]
    capture.update(raw=[], edges=[], control=[dict(seed, t_us=i * 100, sample_us=i * 100 - 4500,
                                                 received_us=i * 100 - 100) for i in range(512)])
    _footer(capture, reason=3, ended=51200, drops=(0, 1, 0, 0))
    result = _analyze(capture)
    assert result['capture_valid'] and not result['capture_complete'] and not result['data_quality_ok']
    assert result['dropped']['control_dropped'] == 1
    capture['end']['control_dropped'] = 2
    with pytest.raises(ValueError):
        decode_capture(_dump(capture))
    capture = _capture()
    capture['raw'] = [deepcopy(capture['raw'][0]) for _ in range(4201)]
    with pytest.raises(ValueError):
        decode_capture(_dump(_footer(capture)))

def test_measured_pwm_is_independent_of_request():
    capture = _capture()
    for edge in capture['edges']:
        if edge['level'] == 0:
            edge['t_us'] += 1500
    result = _analyze(capture)
    assert result['pwm']['requested_neutral_ok']
    assert not result['pwm']['measured_ok'] and not result['data_quality_ok']
    assert result['pwm']['high_widths_us'] == [3000] * 10
    assert result['pwm']['duty_fractions'] == pytest.approx([0.15] * 9)

def test_missing_and_repeated_edges():
    capture = _capture()
    del capture['edges'][4:6]
    result = _analyze(_footer(capture))
    assert result['pwm']['missing_cycles'] >= 1 and not result['pwm']['measured_ok']
    capture = _capture()
    capture['edges'][1]['level'] = 1
    assert _analyze(capture)['pwm']['repeated_levels']
    capture['edges'] = []
    assert 'no_edges' in _analyze(_footer(capture))['quality_failures']

def test_acquisition_errors_invalid_words_and_gaps():
    capture = _capture()
    for record in capture['raw'][80:]:
        record['read_errors'] += 1
    capture['raw'][80].update(flags=0, hi=255, lo=255)
    del capture['raw'][40]
    result = _analyze(_footer(capture))
    assert result['capture_complete'] and not result['data_quality_ok']
    assert result['raw']['mean_invalid'] == result['raw']['suspicious_words'] == 1
    assert result['errors']['read_errors']['increase'] == 1
    assert result['gaps']['raw']['large_gaps'][0]['gap_us'] == 2000

@pytest.mark.parametrize('cold,bad', [(True, None), (False, 8)])
def test_replay_cold_window_and_failure_reset(cold, bad):
    result = _analyze(_capture(cold=cold, bad=bad))
    assert result['speed_replay']['status'] == 'pass'
    assert result['speed_replay']['ignored_warmup'] == 5
    # Thiếu lịch sử đầu capture là dự kiến; mất input giữa lượt mới làm quality trượt.
    assert result['data_quality_ok'] is (bad is None)


def test_actual_disarmed_enum_and_neutral_resolution():
    capture = _capture()
    for record in capture['control']:
        record['state'] = 1  # protocol.State.DISARMED; 0 là BOOT.
    assert _analyze(capture)['data_quality_ok']
    capture['control'][10]['state'] = 3
    assert not _analyze(capture)['data_quality_ok']
    capture['control'][10]['state'] = 1
    for edge in capture['edges']:
        if edge['level'] == 0:
            edge['t_us'] += 45
    # Sai 45 us bằng cả dải thử trước; không được dùng dung sai 100 us để bỏ qua.
    assert not _analyze(capture)['pwm']['measured_ok']

@pytest.mark.parametrize('field', ['speed_mm_s', 'counts'])
def test_injected_replay_error(field):
    capture = _capture(step=-4)
    capture['control'][12][field] += 1
    result = _analyze(capture)
    assert result['capture_complete'] and result['speed_replay']['status'] == 'fail'
    assert not result['data_quality_ok']

def test_quality_completeness_and_metadata_are_separate():
    capture = _capture()
    _footer(capture, reason=2)
    capture['end']['rejected_commands'] = 37
    result = _analyze(capture)
    assert not result['capture_complete'] and result['data_quality_ok']
    assert result['end']['rejected_commands'] == 37
    capture['header']['flags'] = 1
    capture['guards'].append(dict(t_us=60000, loop_gap_ms=20))
    result = _analyze(_footer(capture))
    assert {'pwm_setup_failed', 'guard_triggered'} <= set(result['quality_failures'])
    capture['end']['raw_count'] += 1
    invalid = analyze_capture(capture)
    assert not invalid['capture_valid'] and not invalid['capture_complete']
