"""Kiểm khe hẹp giữa hai hướng C1 có phản hồi lặp lại trên cùng một bản đồ."""
import math

import numpy as np

from autopark.perception.costmap import UNKNOWN, FREE


def bridge_scan_gaps(states, grid, scans, max_range):
    """Nội suy riêng lưới lập đường. Không sửa phép đo và lưới định vị."""
    bins = 1440
    step = math.tau / bins
    counts = np.zeros(bins, np.int32)
    closest = np.full(bins, np.inf)
    for (angles, ranges), _ in scans:
        ok = np.isfinite(angles) & np.isfinite(ranges) & (ranges > 0.)
        idx = np.floor(angles[ok] / step).astype(np.int32) % bins
        counts[np.unique(idx)] += 1
        np.minimum.at(closest, idx, ranges[ok])

    # Lấy tia ngắn nhất kể cả khi nó chỉ xuất hiện một lần. Không bắc
    # qua một điểm trúng gần hơn hoặc suy diễn ra sau một vật che khuất.
    strong = np.flatnonzero(counts >= 3)
    if len(strong) < 2:
        return states
    reach = np.zeros(bins)
    span = np.zeros(bins)
    crossed = np.zeros(bins, dtype=bool)
    for left, right in zip(strong, np.r_[strong[1:], strong[0]+bins]):
        if right-left > 24:  # Không nối góc khuất rộng hơn 6 độ.
            continue
        band = np.arange(left, right+1) % bins
        distance = min(max_range, float(closest[band].min()))
        reach[band[:-1]] = distance
        span[band[:-1]] = (right-left)*step
        crossed[band[:-1]] = np.any(counts[band[1:-1]] >= 2)

    row, col = np.nonzero(states == UNKNOWN)
    x = grid.x_min + (col+.5)*grid.resolution
    y = grid.y_min + (row+.5)*grid.resolution
    distance = np.hypot(x, y)
    idx = np.floor(np.arctan2(y, x) / step).astype(np.int32) % bins
    # Chỉ nối khe tới 4 cm. Cho thêm 1 cm khi trong khe cũng đã có
    # ít nhất hai vòng xuyên qua. Chừa hai ô trước điểm trúng gần nhất.
    width = np.where(crossed[idx], .05, .04)
    ok = ((distance >= .05) & (distance + 2*grid.resolution < reach[idx])
          & (distance*span[idx] <= width))
    result = states.copy()
    result[row[ok], col[ok]] = FREE
    return result
