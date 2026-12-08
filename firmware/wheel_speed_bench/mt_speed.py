"""Angular speed from timestamped MT6701 samples during the bench drive window."""
import math


def summarize(samples, errors, overflow, *, drive_us=600000, circumference_mm=232.478):
    if drive_us <= 0 or not math.isfinite(circumference_mm) or circumference_mm <= 0:
        raise ValueError("Invalid wheel scale or drive duration")
    report = dict(samples=len(samples), read_errors=errors, overflow=overflow,
                  assumed_circumference_mm=circumference_mm,
                  magnet_revolutions_per_wheel_revolution=1,
                  average_rpm=None, equivalent_speed_m_s=None,
                  equivalent_speed_km_h=None)
    if errors or overflow or any(s["error"] or not 0 <= s["raw"] < 16384 for s in samples):
        return dict(report, status="invalid_sensor_capture")
    if any(b["t_us"] <= a["t_us"] for a, b in zip(samples, samples[1:])):
        return dict(report, status="invalid_timestamps")
    drive = [s for s in samples if 0 <= s["t_us"] < drive_us]
    if len(drive) < 10 or drive[-1]["t_us"] - drive[0]["t_us"] < drive_us * .8:
        return dict(report, status="insufficient_drive_samples")
    gaps = [b["t_us"] - a["t_us"] for a, b in zip(drive, drive[1:])]
    steps = [(b["raw"] - a["raw"] + 8192) % 16384 - 8192 for a, b in zip(drive, drive[1:])]
    total = sum(steps)
    path = sum(abs(d) for d in steps)
    elapsed = drive[-1]["t_us"] - drive[0]["t_us"]
    report.update(drive_samples=len(drive), observed_us=elapsed, max_gap_us=max(gaps),
                  net_angle_deg=total * 360 / 16384, total_angle_path_deg=path * 360 / 16384,
                  max_step_deg=max(map(abs, steps)) * 360 / 16384)
    if max(gaps) > 30000 or any(s["duration_us"] > 5000 for s in drive):
        return dict(report, status="sampling_gap")
    if max(map(abs, steps)) >= 4096:
        return dict(report, status="ambiguous_angle_jump")
    if path and abs(total) / path < .8:
        return dict(report, status="inconsistent_rotation")
    if abs(total) * 360 / 16384 < 5:
        return dict(report, status="insufficient_angle_change")
    revolutions_per_second = total * 1e6 / (16384 * elapsed)
    speed = abs(revolutions_per_second) * circumference_mm / 1000
    return dict(report, status="measured", average_rpm=revolutions_per_second * 60,
                equivalent_speed_m_s=speed, equivalent_speed_km_h=speed * 3.6,
                accuracy_calibrated=False)
