"""Giữ dấu và các bất thường sau STOP; không suy số đo thành chuyển động vật lý."""
from __future__ import annotations

import math

from autopark.evaluation.hold_stability import HoldSample


def summarize_stop(samples: list[HoldSample], command_mps: float, limit_mps: float) -> dict:
    """Chấm toàn bộ đoạn dừng, độc lập với lỗi đầu tiên và xác nhận đứng yên cuối lượt."""
    observed = {}
    for sample in samples:
        observed.setdefault((sample.sequence, sample.device_time_ms), sample)
    valid = [s for s in observed.values() if s.speed_mps is not None and math.isfinite(s.speed_mps)]
    moving = [s for s in valid if abs(s.speed_mps) > .005]
    opposite = [s for s in moving if s.speed_mps * command_mps < 0]
    overspeed = [s for s in valid if abs(s.speed_mps) > limit_mps]
    flags = []
    if len(valid) != len(observed):
        flags.append('invalid_speed')
    if overspeed:
        flags.append('overspeed')
    if opposite:
        flags.append('opposite_to_command')
    if command_mps == 0 and moving:
        flags.append('motion_after_neutral')
    return dict(samples=len(observed), valid_samples=len(valid),
                min_speed_mps=min((s.speed_mps for s in valid), default=None),
                max_speed_mps=max((s.speed_mps for s in valid), default=None),
                overspeed_samples=len(overspeed), opposite_samples=len(opposite),
                sign_changes=sum(a.speed_mps*b.speed_mps < 0 for a,b in zip(moving,moving[1:])),
                flags=flags, requires_review=bool(flags),
                cause='undetermined', physical_reversal_confirmed=False,
                first_overspeed=None if not overspeed else dict(
                    sequence=overspeed[0].sequence, device_time_ms=overspeed[0].device_time_ms,
                    speed_mps=overspeed[0].speed_mps))
