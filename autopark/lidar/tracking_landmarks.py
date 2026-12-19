"""Mốc phụ từ các vòng C1 đã kiểm chéo, chỉ dùng để khớp vòng kế tiếp."""
from collections import deque
import math

import numpy as np

from autopark.lidar.localize import LocalizationMap, scan_points
from autopark.perception.costmap import UNKNOWN, OCCUPIED


class TrackingLandmarks:
    """Giữ nguyên bản đồ gốc. Mỗi lượt chạy có một lớp mốc độc lập, không gửi sang lập đường."""

    def __init__(self, base: LocalizationMap):
        self.base = base
        self.reset()

    def reset(self):
        self.current = self.base
        self._views = deque(maxlen=8)
        self._last_xy = None
        self._last_t = None

    def observe(self, step, angles, ranges):
        """Chỉ học sau khi vòng đã được chấp nhận và hai cách khớp C1 đồng ý."""
        if (step.decision != "OK" or not step.check_used or step.b_locked or step.b_retried
                or not step.a_conflict_fraction <= .04 or not step.a_matched_fraction >= .73
                or (step.a_second_ratio is not None and not step.a_second_ratio <= .84)):
            return
        m = self.base
        position = (step.a_x, step.a_y)
        if self._last_t is not None and (step.t <= self._last_t or
                                        math.dist(position, self._last_xy) < .3 * m.res):
            return
        points = scan_points(angles, ranges, m.config)
        if len(points) < m.config.min_valid_beams:
            return
        c, s = math.cos(step.a_yaw), math.sin(step.a_yaw)
        x, y = (points @ np.array([[c, s], [-s, c]]) + position).T
        # Luôn cần mốc tĩnh gốc, tránh nhận các mốc phụ làm căn cứ duy nhất để học tiếp.
        support = np.count_nonzero(m.distance_at(x, y)[0] <= m.config.match_dist_m)
        if support < max(m.config.min_matched, .8 * m.config.min_matched_fraction * len(points)):
            return
        rows = np.floor((y - m.grid.y_min) / m.res).astype(int)
        cols = np.floor((x - m.grid.x_min) / m.res).astype(int)
        valid = (rows >= 0) & (cols >= 0) & (rows < m.states.shape[0]) & (cols < m.states.shape[1])
        cells = np.ravel_multi_index((rows[valid], cols[valid]), m.states.shape)
        # Chỉ bổ sung mặt khuất đã thấy nhiều lần. Không ghi đè tường hay sàn đã biết.
        new = (self.current.states.flat[cells] == UNKNOWN) & (m.distance.flat[cells] >= 3 * m.res)
        self._views.append(np.unique(cells[new]))
        self._last_xy, self._last_t = position, step.t
        if len(self._views) < 4:
            return
        cells, votes = np.unique(np.concatenate(self._views), return_counts=True)
        keep = cells[(votes >= 3) & (self.current.states.flat[cells] == UNKNOWN)]
        if len(keep):
            states = self.current.states.copy()
            states.flat[keep] = OCCUPIED
            states.setflags(write=False)
            self.current = LocalizationMap(states, m.grid, m.config, source=m.source)
