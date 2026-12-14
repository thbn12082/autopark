"""Kế hoạch quét ga hữu hạn; chỉ chọn mức đặt, không giữ hoặc mở I/O."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SweepLevel:
    index: int
    pwm_us: int
    command_mps: float
    effort_permille: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class ThrottleSweepPlan:
    """Đi tiến trên bản 1.6 theo chiều xung đã khai báo, tối đa lệch 50 µs."""
    span_us: int = 50
    step_us: int = 5
    esc_direction: int = -1

    def __post_init__(self):
        if any(type(v) is not int for v in (self.span_us,self.step_us,self.esc_direction)):
            raise ValueError('Dải và bước quét phải là số nguyên µs')
        if self.esc_direction not in (-1,1):
            raise ValueError('Chiều xung ESC phải là −1 hoặc +1 theo firmware đã nạp')
        if not 5 <= self.step_us <= self.span_us <= 50 or self.span_us % self.step_us:
            raise ValueError('Chọn dải ≤50 µs, bước ≥5 µs và chia hết dải; không vượt 1450–1550 µs')

    @property
    def duration_s(self):
        return .3 + (self.span_us//self.step_us)*.4

    @property
    def max_command_mps(self):
        return self.span_us/1000.

    def levels(self) -> tuple[SweepLevel,...]:
        values=[SweepLevel(0,1500,0.,0,0.,.3)]
        for i,offset in enumerate(range(self.step_us,self.span_us+1,self.step_us),start=1):
            values.append(SweepLevel(i,1500+self.esc_direction*offset,offset/1000.,offset*2,.3+(i-1)*.4,.3+i*.4))
        return tuple(values)

    def level_at(self, elapsed_s: float) -> SweepLevel:
        if isinstance(elapsed_s,bool) or not math.isfinite(elapsed_s) or not 0 <= elapsed_s < self.duration_s:
            raise ValueError('Thời gian ngoài bài quét')
        return next(level for level in self.levels() if elapsed_s < level.end_s)
