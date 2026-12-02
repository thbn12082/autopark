"""Telemetry statistics for an existing APW1 stream, without opening additional devices.

Pi monotonic stamps and laptop receive time are separate clocks. Sequence gaps can be
sender-side replacement of old images; they are not TCP packet loss. Only report age
since reception, not unmeasured absolute one-way latency.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import math

import numpy as np


@dataclass
class SourceTiming:
    count: int = 0
    sequence_gaps: int = 0
    first_seq: int | None = None
    last_seq: int | None = None
    first_receive: float | None = None
    last_receive: float | None = None
    first_pi_ns: int | None = None
    last_pi_ns: int | None = None
    max_receive_gap_s: float = 0.0
    max_pi_gap_s: float = 0.0
    receive_gaps: deque = field(default_factory=lambda: deque(maxlen=4096))
    pi_to_send_ms: deque = field(default_factory=lambda: deque(maxlen=4096))

    def observe(self, seq: int, stamp_ns: int, tx_ns: int, at: float):
        if self.last_seq is not None:
            if seq <= self.last_seq or at < self.last_receive or stamp_ns < self.last_pi_ns:
                raise ValueError("Mẫu stream không tăng theo thứ tự")
            self.sequence_gaps += seq - self.last_seq - 1
            gap = at - self.last_receive
            self.receive_gaps.append(gap)
            self.max_receive_gap_s = max(gap, self.max_receive_gap_s)
            self.max_pi_gap_s = max((stamp_ns-self.last_pi_ns)/1e9, self.max_pi_gap_s)
        else:
            self.first_seq, self.first_receive, self.first_pi_ns = seq, at, stamp_ns
        self.count += 1
        self.last_seq, self.last_receive, self.last_pi_ns = seq, at, stamp_ns
        self.pi_to_send_ms.append((tx_ns-stamp_ns)/1e6)

    def summary(self, now: float) -> dict:
        receive_span = self.last_receive-self.first_receive if self.count > 1 else 0
        source_span = (self.last_pi_ns-self.first_pi_ns)/1e9 if self.count > 1 else 0
        return {"count": self.count, "sequence_gaps": self.sequence_gaps, "first_seq": self.first_seq,
                "last_seq": self.last_seq, "receive_span_s": receive_span,
                "receive_rate_hz": (self.count-1)/receive_span if receive_span > 0 else None,
                "pi_stamp_rate_hz": (self.count-1)/source_span if source_span > 0 else None,
                "max_receive_gap_s": self.max_receive_gap_s, "max_pi_gap_s": self.max_pi_gap_s,
                "p95_recent_receive_gap_s": float(np.percentile(self.receive_gaps,95)) if self.receive_gaps else None,
                "p95_recent_pi_to_send_ms": float(np.percentile(self.pi_to_send_ms,95)) if self.pi_to_send_ms else None,
                "age_since_receive_s": max(0., now-self.last_receive) if self.last_receive is not None else None}


class StreamMetrics:
    def __init__(self, sources):
        self.sources = {name: SourceTiming() for name in sources}
        self.start = None
        self.end = None

    def observe(self, kind, seq, stamp_ns, tx_ns, at):
        if not math.isfinite(at) or tx_ns < stamp_ns:
            raise ValueError("Dấu thời gian stream không hợp lệ")
        self.sources[kind].observe(seq, stamp_ns, tx_ns, at)

    def summary(self, now):
        return {"sources": {name: source.summary(now) for name, source in self.sources.items()},
                "start": deepcopy(self.start), "end": deepcopy(self.end),
                "note": "Sequence gaps có thể do Pi thay mẫu cũ; không phải đo mất gói TCP. Tuổi từ lúc nhận; không đo trễ tuyệt đối."}
