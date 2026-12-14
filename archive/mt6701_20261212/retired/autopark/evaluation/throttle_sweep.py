"""Thống kê từng mức ga từ tham chiếu/effort bo đã báo, không từ giờ laptop đặt."""
import math
import statistics
from autopark.control.throttle_sweep import ThrottleSweepPlan
from autopark.evaluation.hold_stability import HoldSample


def summarize_sweep(samples: list[HoldSample], plan: ThrottleSweepPlan) -> list[dict]:
    """Chỉ nhận mẫu trong đoạn quét, bỏ quá độ 100 ms; không thay bằng mẫu sau STOP."""
    rows=[]
    for level in plan.levels():
        observed={}
        for s in samples:
            if (s.speed_mps is not None and math.isfinite(s.speed_mps) and
                    (s.state==3 or level.index==0 and s.state==2) and
                    math.isclose(s.speed_ref_mps,level.command_mps,abs_tol=1e-9) and
                    math.isclose(s.effort,level.effort_permille/1000.,abs_tol=1e-9)):
                observed.setdefault((s.sequence,s.device_time_ms),s)
        group=list(observed.values())
        settled=[]
        if group:
            t0=group[0].device_time_ms
            settled=[s for s in group if 100 <= ((s.device_time_ms-t0)&0xffffffff) < 0x80000000]
        span=((settled[-1].device_time_ms-settled[0].device_time_ms)&0xffffffff) if len(settled)>1 else 0
        contiguous=all(((b.device_time_ms-a.device_time_ms)&0xffffffff)==20 for a,b in zip(group,group[1:]))
        row=dict(index=level.index,requested_pwm_us=level.pwm_us,reference_mm_s=round(level.command_mps*1000),
                 expected_effort_permille=level.effort_permille,samples=len(group),settled_samples=len(settled),
                 settled_span_ms=span,status='unreached' if not group else 'insufficient_data',
                 mean_speed_mm_s=None,min_speed_mm_s=None,max_speed_mm_s=None,
                 spread_mm_s=None,short_window_stable=False,physical_acceptance=False)
        if settled:
            values=[s.speed_mps*1000 for s in settled]
            row.update(mean_speed_mm_s=statistics.fmean(values),min_speed_mm_s=min(values),max_speed_mm_s=max(values),
                       spread_mm_s=max(values)-min(values))
        if not contiguous:
            row['status']='sample_gap'
        elif level.index==0 and group:
            row['status']='neutral_checked' if all(abs(s.speed_mps)<=.005 for s in group) else 'unexpected_motion'
        elif len(settled)>=11 and span>=200:
            values=[s.speed_mps*1000 for s in settled]
            split=len(values)//2
            drift=abs(statistics.fmean(values[:split])-statistics.fmean(values[split:]))
            row['half_mean_difference_mm_s']=drift
            if all(abs(v)<=5 for v in values):row['status']='no_motion'
            elif all(v>5 for v in values) and row['spread_mm_s']<=10+1e-9 and drift<=5+1e-9:
                row.update(status='short_window_stable',short_window_stable=True)
            else:row['status']='motion_not_stable'
        rows.append(row)
    return rows
