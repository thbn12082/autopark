"""Đối chiếu các chặng từ nhật ký trên sàn, chỉ đọc tệp đã ghi.

Chạy từ gốc dự án bằng python -m tools.audit_c1_legs
Kiểm hình học riêng tại tư thế cuối không xác nhận xe có thể đi tiếp.
"""
import argparse
import json
import math
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace as NS

from autopark.control.parking_progress import can_join_next_leg, on_return_straight
from autopark.domain.types import Pose
from autopark.control.lidar_throttle import LidarThrottle
from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config


FOCUS = ('134908', '134804')


def valid(x):
    return type(x) in (int, float) and math.isfinite(x)


def signs(rows, key):
    result = ''
    for row in rows:
        value = row.get(key)
        if valid(value) and value:
            sign = '+' if value > 0 else '-'
            if not result.endswith(sign):
                result += sign
    return result


def terminal(row):
    f = row.get('fraction')
    if valid(f) and f:
        return 'negative' if f < 0 else 'positive'
    if row.get('kind') == 'C1_WAIT' or row.get('direction_wait'):
        return 'WAIT'
    if row.get('curve_mode') == 'coast' or row.get('post_brake_hold'):
        return 'coast'
    return 'neutral' if f == 0 else 'unknown'


def geometry(data, segment, cfg, reserve):
    directions = data['leg_directions']
    if segment is None or not 0 <= segment < len(directions)-1:
        return {'status': 'no_next_segment' if segment is not None else 'unknown_segment'}
    points = [NS(pose=Pose(r['x_m'], r['y_m'], r['yaw_rad']),
                 s=r['s_m'], steer=r['steer_rad'], direction=r['direction'],
                 segment=r['segment']) for r in data['reference_path']]
    segments = []
    for i, group in groupby(points, key=lambda p: p.segment):
        rows = list(group)
        start = segments[-1][1]+1 if segments else 0
        if (i != len(segments) or i >= len(directions)
                or directions[i] not in (-1, 1)
                or any(p.direction != directions[i] or not all(map(valid,
                       (p.s, p.steer, p.pose.x, p.pose.y, p.pose.yaw))) for p in rows)
                or any(b.s < a.s for a, b in zip(rows, rows[1:]))):
            raise ValueError('invalid reference segment')
        segments.append((start, start+len(rows)-1))
    if len(segments) != len(directions):
        raise ValueError('incomplete reference path')
    path = NS(points=points, segments=segments, n_cusps=len(segments)-1)
    pose = Pose.from_dict(data['final_estimate']['pose'])
    if not all(map(valid, (pose.x, pose.y, pose.yaw))):
        raise ValueError('invalid final pose')
    a, b = segments[segment+1]
    origin = points[a].pose
    d = points[a].direction
    x, y = origin.to_body(pose.x, pose.y)
    available = points[b].s-points[a].s-max(0., d*x)
    gains = data.get('reverse_gains' if d < 0 else 'forward_gains')
    result = dict(next_direction=d, x_mm=round(x*1000, 2), y_mm=round(y*1000, 2),
                  heading_deg=round(math.degrees(origin.heading_error_to(pose)), 3),
                  available_m=round(available, 6),
                  margin_3wb_mm=round(1000*(available-3*cfg.wheelbase), 3),
                  straight=on_return_straight(pose, path, segment, reserve))
    if not (isinstance(gains, (list, tuple)) and len(gains) == 2
            and all(valid(g) and 0 < g <= 1 for g in gains)):
        return dict(result, status='missing_or_invalid_gains')
    return dict(result, status='evaluated', gains=gains,
                join=can_join_next_leg(pose, path, segment, cfg, gains, reserve))


def audit(data, cfg, reserve):
    trace = data.get('control_trace') or []
    frames = data.get('motor_feedback') or []
    commands = [c for c in data.get('commands', []) if c.get('sent')
                and type(c.get('segment')) is int and c['segment'] >= 0]
    last = trace[-1] if trace else {}
    cmd = commands[-1] if commands else {}
    stops = [str(e.get('code') or 'UNKNOWN') for e in data.get('events', [])
             if e.get('action') == 'STOP']
    code = next((s for s in stops if 'NO_PROGRESS' in s.upper()),
                stops[0] if stops else str(data.get('reason') or data.get('outcome') or 'UNKNOWN'))
    upper = code.upper().replace(' ', '_')
    category = ('NO_PROGRESS' if 'NO_PROGRESS' in upper else
                'timing' if any(k in upper for k in ('STALE', 'TIMEOUT', 'OVERRUN',
                            'DEADLINE', 'EXPIRED', 'TIMING', 'C1_COMMAND_GAP', 'LOOP_LATE', 'SCAN_GAP')) else 'other')
    effort = signs(frames, 'effort')
    ages = [1000*(r['send_t_io']-r['sample_t_io']) for r in trace
            if valid(r.get('send_t_io')) and valid(r.get('sample_t_io'))]
    times = [r['send_t_io'] for r in trace if valid(r.get('send_t_io'))]
    gaps = [1000*(b-a) for a, b in zip(times, times[1:])]
    try:
        geo = geometry(data, cmd.get('segment'), cfg, reserve)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        geo = {'status': 'unavailable', 'error': str(exc)}
    return dict(category=category, code=code, stops=stops, terminal=terminal(last),
                planned=data['leg_directions'], sent_segments=sorted({c['segment'] for c in commands}),
                last_segment=cmd.get('segment'), trace_signs=signs(trace, 'fraction'),
                effort_signs=effort, effort_changes=max(0, len(effort)-1) if effort else None,
                fraction=last.get('fraction'), curve_mode=last.get('curve_mode'),
                last_effort=frames[-1].get('effort') if frames else None,
                distance_to_end_m=cmd.get('distance_to_end_m'), speed_mps=cmd.get('obs_speed_mps'),
                waits=sum(r.get('kind') == 'C1_WAIT' or bool(r.get('direction_wait')) for r in trace),
                max_sample_age_ms=round(max(ages), 2) if ages else None,
                max_send_gap_ms=round(max(gaps), 2) if gaps else None,
                clock_reversal=any(x < 0 for x in ages+gaps), geometry=geo)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('build'))
    parser.add_argument('--vehicle', type=Path, default=CONFIGS_DIR / "vehicle_measured.json")
    parser.add_argument('--all', action='store_true', help='In từng lượt có đổi chiều')
    args = parser.parse_args()
    cfg = load_vehicle_config(args.vehicle)
    reserve = LidarThrottle().launch_stop_reserve_m
    counts = defaultdict(Counter)
    found = set()
    for file in sorted(args.root.glob('field*/actual/*.json')):
        try:
            data = json.loads(file.read_text(encoding='utf-8-sig'))
            if not isinstance(data, dict) or len(data.get('leg_directions') or []) < 2:
                continue
            if any(data.get(k) for k in ('simulated', 'fake_board', 'mock_board')):
                counts['excluded']['simulated'] += 1
                continue
            row = audit(data, cfg, reserve)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            counts['excluded']['unreadable'] += 1
            print(json.dumps(dict(file=str(file), error=str(exc))))
            continue
        category = row['category']
        counts['multi'][category] += 1
        counts['stop_codes'][row['code']] += 1
        counts[category+'_terminal'][row['terminal']] += 1
        flips = row['effort_changes']
        counts['effort_changes'][str(flips) if flips is not None else 'no_nonzero_evidence'] += 1
        geo = row['geometry']
        comparison = (f"straight={geo['straight']} join={geo['join']}"
                      if geo['status'] == 'evaluated' else geo['status'])
        counts[category+'_geometry'][comparison] += 1
        matches = {s for s in FOCUS if s in file.stem}
        found.update(matches)
        if args.all or matches:
            print(json.dumps(dict(file=str(file), **row), ensure_ascii=False))
    print(json.dumps(dict(multi_total=sum(counts['multi'].values()),
                          wheelbase_m=cfg.wheelbase, max_steer_rad=cfg.max_steer,
                          reserve_m=reserve, missing_focus=sorted(set(FOCUS)-found),
                          counts=counts, geometry_only=True), indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
