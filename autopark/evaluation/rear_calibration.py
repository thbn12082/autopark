"""Chấm thử tĩnh MN300 theo thước và tường. Không mở cổng, không ghi cấu hình."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class Turn:
    """Góc tích phân Z và khoảng ghi của một lần xoay giữa hai lần đứng yên."""
    start_s: float
    end_s: float
    angle_deg: float
    peak_deg_s: float


def signed_turns(device_ms, gyro_z_rad_s) -> tuple[Turn, ...]:
    """Tách các lần xoay bằng quãng nghỉ, tích phân theo đồng hồ ESP32.

    Chỉ tính những lần xoay rõ có mẫu đứng yên trước/sau. Mốc góc đối chiếu
    do người đo cung cấp riêng. Không suy ra chuyển động từ mức ga.
    """
    t = np.asarray(device_ms, dtype=float) * .001
    w = np.rad2deg(np.asarray(gyro_z_rad_s, dtype=float))
    if (t.ndim != 1 or t.shape != w.shape or len(t) < 4 or not np.isfinite(t).all()
            or not np.isfinite(w).all() or np.any(np.diff(t) <= 0)):
        raise ValueError("Thiếu mẫu gyro hoặc đồng hồ bo không liên tục")
    moving = np.flatnonzero(np.abs(w) >= 3.0)
    if not len(moving):
        return ()
    result = []
    for group in np.split(moving, np.flatnonzero(np.diff(t[moving]) > .8) + 1):
        left = int(np.searchsorted(t, t[group[0]] - .45))
        right = int(np.searchsorted(t, t[group[-1]] + .45, side="right"))
        times, speeds = t[left:right], w[left:right]
        dt = np.diff(times)
        if t[group[0]] - times[0] < .25 or times[-1] - t[group[-1]] < .25 or np.max(dt) > .10 + 1e-8:
            raise ValueError("Đoạn xoay thiếu mốc đứng yên hoặc bị gián đoạn")
        angle = np.sum(dt * (speeds[:-1] + speeds[1:]) / 2)
        result.append(Turn(float(times[0]), float(times[-1]), float(angle), float(np.max(np.abs(speeds)))))
    return tuple(result)


def wall_response(reference_mm, ranges_mm, tilt_deg: float) -> dict:
    """So cự ly với khoảng cách vuông góc từ chính mắt đo đến mặt phẳng.

    tilt_deg là độ lệch tia so với pháp tuyến. Không dùng mốc ở giữa đuôi
    cho mắt góc nếu chưa biết chúng có cùng mặt phẳng gá hay không.
    """
    ref = np.asarray(reference_mm, dtype=float)
    if (ref.ndim != 1 or len(ref) < 3 or not np.isfinite(ref).all() or np.any(ref <= 0)
            or len(np.unique(ref)) < 3 or len(ranges_mm) != len(ref)
            or not math.isfinite(tilt_deg) or abs(tilt_deg) >= 90):
        raise ValueError("Cần ít nhất ba mốc thước khác nhau và hướng đo hợp lệ")
    measured, counts = [], []
    for values in ranges_mm:
        v = np.asarray(values, dtype=float)
        ok = np.isfinite(v) & (v >= 40) & (v < 1300)
        if v.ndim != 1 or not np.any(ok):
            raise ValueError("Có mốc không có cự ly dùng được")
        measured.append(float(np.median(v[ok])))
        counts.append([int(ok.sum()), len(v)])
    normal = np.asarray(measured) * math.cos(math.radians(tilt_deg))
    err = normal - ref
    return dict(expected_normal_mm=ref.tolist(), median_range_mm=measured, valid_total=counts,
                normal_error_mm=err.round(2).tolist(), worst_mm=round(float(np.max(abs(err))), 2))
