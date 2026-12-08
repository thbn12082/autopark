"""Small, thread-safe planning telemetry; no search work or UI dependencies."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True, slots=True)
class PlanTraceEvent:
    rung: str
    phase: str
    detail: str = ""
    algorithm: str = ""
    elapsed: float = 0.0
    expanded: int | None = None
    length_m: float | None = None
    cusps: int | None = None


class PlanTrace:
    """An isolated run's ordered events, bounded even for a custom ladder.

    Emit only at branch transitions, never per search node. Snapshots share
    immutable events, but never expose the mutable queue to the UI thread.
    """

    MAX_EVENTS = 256

    def __init__(self) -> None:
        self._events: deque[PlanTraceEvent] = deque(maxlen=self.MAX_EVENTS)
        self._lock = Lock()

    def emit(self, event: PlanTraceEvent) -> None:
        with self._lock:
            self._events.append(event)

    def snapshot(self) -> tuple[PlanTraceEvent, ...]:
        with self._lock:
            return tuple(self._events)
