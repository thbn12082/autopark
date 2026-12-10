"""Đồng hồ đơn điệu cho nhịp giao diện, giữ phần lẻ dưới một mili giây."""
from time import perf_counter_ns


class FrameClock:
    """API start/restart như đồng hồ cũ; restart trả mili giây dạng float, không làm tròn mỗi nhịp."""

    def __init__(self, clock_ns=None):
        self._clock_ns = clock_ns or perf_counter_ns
        self.start()

    def start(self) -> None:
        self._last_ns = self._clock_ns()

    def restart(self) -> float:
        now = self._clock_ns()
        elapsed_ms = (now - self._last_ns) / 1_000_000
        self._last_ns = now
        return elapsed_ms
