"""Cooperative cancellation and wall-clock budgets for background computations.

A context is local to the current thread/task. Nested computations share the
cancel event and may shorten the deadline. Checkpoints belong in search and
simulation loops, not in the live vehicle's physics step.
"""
from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from autopark.domain.plan_trace import PlanTrace


_yield_at: ContextVar[float | None] = ContextVar("autopark_yield_at", default=None)


@contextmanager
def planning_timeslice():
    """Chỉ nhường CPU ở luồng lập đường nền trên Pi, kể cả trong nấc con."""
    token = _yield_at.set(time.perf_counter() + .008)
    try:
        yield
    finally:
        _yield_at.reset(token)


class ComputationCancelled(RuntimeError):
    pass


class ComputationTimedOut(RuntimeError):
    pass


@dataclass(frozen=True)
class ComputationControl:
    deadline: float = math.inf
    cancel_event: threading.Event = field(default_factory=threading.Event)
    trace: PlanTrace | None = None
    # Chỉ luồng tìm đường nền mới nhận tín hiệu nhường CPU. Giới
    # hạn thời gian thực của tác vụ vẫn bao gồm cả lúc nhường.
    priority_idle: threading.Event | None = None

    def cancel(self) -> None:
        self.cancel_event.set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise ComputationCancelled("Đã hủy tính toán")

    def check(self) -> None:
        self.check_cancelled()
        if self.priority_idle is not None and not self.priority_idle.is_set():
            self.priority_idle.wait(.001)
            self.check_cancelled()
        now = time.perf_counter()
        due = _yield_at.get()
        if due is not None and now >= due:
            # Nhường GIL cho nhận STOP và phản hồi SSH trong vòng tìm
            # kiếm Cython dài. Không cộng thêm thời gian vào hạn lập đường.
            time.sleep(.0001)
            self.check_cancelled()
            now = time.perf_counter()
            _yield_at.set(now + .008)
        if now >= self.deadline:
            raise ComputationTimedOut("Đã hết thời gian tính toán")

    def with_timeout(self, seconds: float) -> ComputationControl:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Ngân sách thời gian phải hữu hạn và >= 0")
        return ComputationControl(min(self.deadline, time.perf_counter() + seconds),
                                  self.cancel_event, self.trace, self.priority_idle)


_active: ContextVar[ComputationControl | None] = ContextVar("autopark_computation", default=None)


def current_control() -> ComputationControl | None:
    return _active.get()


def checkpoint() -> None:
    control = _active.get()
    if control is not None:
        control.check()


@contextmanager
def computation_scope(control: ComputationControl | None):
    # None inherits an enclosing scope, so helpers need no repeated parameters.
    if control is None:
        checkpoint()
        yield
        return
    token = _active.set(control)
    try:
        control.check()
        yield
    finally:
        _active.reset(token)
