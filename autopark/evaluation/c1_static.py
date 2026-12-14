"""Chấm gá C1 và vị trí tĩnh từ số đo độc lập. Không mở thiết bị hay đổi cờ nghiệm thu."""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median

import numpy as np

from autopark.domain.types import Pose


@dataclass(frozen=True)
class WallEstimate:
    yaw_deg: float
    distance_m: float
    span_m: float
    count: int
    total: int
    spread_deg: float


def _wall_segment(angles, ranges, normal, distance):
    """Chỉ lấy một dải tia liền nhau đi qua pháp tuyến, tránh nối hai mặt hộp."""
    t = (np.asarray(angles) - normal + np.pi) % (2 * np.pi) - np.pi
    r = np.asarray(ranges)
    # Chỉ xét đoạn gần trục để góc tường và hai vách bên không nhập vào mặt chuẩn.
    keep = np.isfinite(r) & (r > 0) & (np.abs(t) < math.radians(68))
    keep &= np.abs(r * np.sin(t)) <= .48
    i = np.argsort(t[keep])
    t, r = t[keep][i], r[keep][i]
    x, y = r * np.cos(t), r * np.sin(t)
    cuts = np.flatnonzero((np.diff(t) > math.radians(3)) | (np.hypot(np.diff(x), np.diff(y)) > .07)) + 1
    for g in np.split(np.arange(len(t)), cuts):
        if len(g) < 20 or y[g[0]] > -.10 or y[g[-1]] < .10:
            continue
        points = np.column_stack((x[g], y[g]))
        mid = points.mean(axis=0)
        _, _, axes = np.linalg.svd(points - mid, full_matrices=False)
        n = axes[-1] if axes[-1, 0] >= 0 else -axes[-1]
        angle = -math.degrees(math.atan2(n[1], n[0]))
        dist = float(mid @ n)
        span = float(np.ptp(points @ axes[0]))
        # Ngưỡng lọc mặt chuẩn của phép đo, không phải dung sai chạy xe.
        if span < .65 or abs(dist - distance) > .035 or abs(angle) > 15:
            continue
        if np.percentile(np.abs((points - mid) @ n), 95) <= .010:
            return angle, dist, span
    return None


def wall_yaw(scans, *, side: str, distance_m: float) -> WallEstimate:
    """Tường song song thân xe ở trái/phải hoặc vuông góc ở trước/sau. Đo từ tâm C1.

    Đầu vào là các cặp (góc rad, cự ly m) lúc xe đứng yên. Người đo phải xác
    nhận hướng tường bằng thước. Kết quả là góc gá đề xuất, không tự ghi cấu hình.
    """
    if side not in ("left", "right", "front", "rear") or not math.isfinite(distance_m) or distance_m <= 0:
        raise ValueError("Thiếu phía hoặc khoảng cách từ tâm C1 tới mặt chuẩn")
    normal = {"left": math.pi / 2, "right": -math.pi / 2, "front": 0.0, "rear": math.pi}[side]
    samples = [_wall_segment(a, r, normal, distance_m) for a, r in scans]
    good = [row for row in samples if row is not None]
    if len(good) < 20 or len(good) < .9 * len(samples):
        raise ValueError("Thiếu mặt chuẩn thẳng, liên tục dài 65 cm ở đúng phía và cự ly đã đo")
    values = np.asarray(good)
    spread = float(np.ptp(np.percentile(values[:, 0], [5, 95])))
    if spread > .5 or np.ptp(np.percentile(values[:, 1], [5, 95])) > .01:
        raise ValueError("Mặt chuẩn hoặc xe chưa đứng yên")
    return WallEstimate(*map(float, np.median(values, axis=0)), len(good), len(samples), spread)


@dataclass(frozen=True)
class StaticMark:
    """Tư thế thước và các tư thế xe C1 báo OK cùng hệ sàn tại một điểm đứng yên."""
    reference: Pose
    accepted: tuple[Pose, ...]


def static_errors(marks: list[StaticMark]) -> dict:
    """Chấm một loạt DV-1. Trung vị mỗi mốc có cùng trọng số, kiểm sai lớn trên mọi vòng OK."""
    if len({(m.reference.x, m.reference.y) for m in marks}) < 6:
        raise ValueError("Cần ít nhất 6 vị trí thước khác nhau")
    position, heading = [], []
    outliers = count = 0
    max_m = max_deg = 0.0
    for mark in marks:
        if not mark.accepted:
            raise ValueError("Có mốc không có vòng C1 báo OK")
        distances, angles = [], []
        for pose in mark.accepted:
            d = mark.reference.distance_to(pose)
            a = abs(math.degrees(mark.reference.heading_error_to(pose)))
            if not math.isfinite(d) or not math.isfinite(a):
                raise ValueError("Tư thế không hữu hạn")
            max_m, max_deg = max(max_m, d), max(max_deg, a)
            distances.append(d)
            angles.append(a)
            outliers += int(d > .06 or a > 4)
            count += 1
        position.append(median(distances))
        heading.append(median(angles))
    return dict(marks=len(marks), accepted=count, median_m=median(position), max_m=max_m,
                median_deg=median(heading), max_deg=max_deg, outliers=outliers,
                within_limits=median(position) <= .02 and max_m <= .03 and
                median(heading) <= 1 and max_deg <= 2 and outliers == 0)
