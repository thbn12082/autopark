"""Hạ ga một lần sau khi có chuỗi số đo quay liên tục trong nhịp thử hữu hạn.

Đầu vào là mức lệnh, tốc độ đã kiểm hợp lệ và thời gian từ đầu nhịp. Lớp này
giữ trạng thái khởi động/duy trì/dừng, không mở I/O. Mức lệnh là đầu vào của
firmware mạch hở, không phải tốc độ thật đã hiệu chuẩn. Chốt tốc độ độc lập
phải được kiểm trước khi dùng quyết định; không có PI, tăng ga hay thử lại.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

MOTION_CONFIRM_SAMPLES = 4
MOTION_CONFIRM_MS = 60
MOTION_SAMPLE_PERIOD_MS = 20


@dataclass(frozen=True)
class StartupTaperPlan:
    """Mức duy trì phải cùng chiều và nhỏ hơn mức khởi động, đúng đơn vị trên dây."""

    hold_speed_mps: float
    startup_timeout_s: float = .22

    def validate(self, start_speed_mps: float, duration_s: float) -> None:
        self._validate(start_speed_mps, duration_s, max_start_mps=.06, max_duration_s=.3)

    def _validate(self, start_speed_mps: float, duration_s: float, *, max_start_mps: float,
                  max_duration_s: float) -> None:
        values = (self.hold_speed_mps, self.startup_timeout_s, start_speed_mps, duration_s)
        if any(isinstance(v, bool) or not math.isfinite(v) for v in values):
            raise ValueError('Thông số hạ ga phải hữu hạn')
        if not 0 < abs(self.hold_speed_mps) < abs(start_speed_mps) <= max_start_mps:
            raise ValueError(f'Ga duy trì phải nhỏ hơn ga khởi động, tối đa {max_start_mps*1000:g} mm/s lệnh')
        if self.hold_speed_mps * start_speed_mps <= 0:
            raise ValueError('Hai mức ga phải cùng chiều')
        if not (.02 <= self.startup_timeout_s <= .22 and self.startup_timeout_s < duration_s <= max_duration_s):
            raise ValueError(f'Hạn khởi động phải 20–220 ms và ngắn hơn nhịp thử tối đa {max_duration_s*1000:g} ms')
        if any(not math.isclose(v * 1000, round(v * 1000), abs_tol=1e-9)
               for v in (self.hold_speed_mps, start_speed_mps)):
            raise ValueError('Mức ga phải là số nguyên mm/s để hai mức không trùng sau lượng tử')


@dataclass(frozen=True)
class HoldCheckTaperPlan(StartupTaperPlan):
    """Pha kiểm riêng 600 ms: chọn trước một mức giữ ga, không tự tăng khi chạy."""

    def validate(self, start_speed_mps: float, duration_s: float) -> None:
        self._validate(start_speed_mps, duration_s, max_start_mps=.045, max_duration_s=.6)
        if duration_s != .6 or self.startup_timeout_s > .22 or abs(self.hold_speed_mps) > .035:
            raise ValueError('Kiểm duy trì: nhịp 600 ms, khởi động ≤220 ms, mức duy trì ≤35 mm/s lệnh')


@dataclass(frozen=True)
class TaperDecision:
    """Quyết định thuần; STOP ở đây vẫn cần application gửi STOP/DISARM."""

    stage: str
    command_mps: float
    reason: str = ''


class StartupTaper:
    """Chỉ chuyển STARTING → HOLDING → STOPPED, không trở lại ga khởi động."""

    def __init__(self, start_speed_mps: float, duration_s: float, plan: StartupTaperPlan):
        plan.validate(start_speed_mps, duration_s)
        self.plan = plan
        self.duration_s = duration_s
        self._decision = TaperDecision('starting', start_speed_mps)
        self._direction = 1 if start_speed_mps > 0 else -1
        self._elapsed_s = 0.
        self._last_sample: tuple[int, int, float, bool] | None = None
        self._motion_first_ms: int | None = None
        self._motion_count = 0
        self._motion_span_ms = 0
        self._confirmed = False

    @property
    def confirmation(self) -> dict:
        """Bằng chứng của chuỗi hiện tại; đã xác nhận thì giữ để ghi báo cáo."""
        return dict(confirmed=self._confirmed, samples=self._motion_count, span_ms=self._motion_span_ms,
                    required_samples=MOTION_CONFIRM_SAMPLES, required_span_ms=MOTION_CONFIRM_MS,
                    sample_period_ms=MOTION_SAMPLE_PERIOD_MS, first_device_time_ms=self._motion_first_ms)

    def update(self, *, elapsed_s: float, measured_speed_mps: float,
               sequence: int, device_time_ms: int, drive_active: bool) -> TaperDecision:
        """Chỉ hạ sau 4 mẫu mới >5 mm/s, cùng chiều, cách 20 ms, bao phủ 60 ms.

        Cửa sổ dài hơn bộ lọc tốc độ 50 ms để loại một cú nhích đơn lẻ. Đây
        vẫn là xác nhận theo số đo, không thay phép kiểm vật lý hoặc ga có tải.
        drive_active do application xác nhận bo đang RUNNING với mức khởi động.
        """
        if self._decision.stage == 'stopped':
            return self._decision
        if any(isinstance(v, bool) or not math.isfinite(v) for v in (elapsed_s, measured_speed_mps)):
            return self._stop('invalid_feedback')
        if elapsed_s < self._elapsed_s:
            return self._stop('clock_regression')
        self._elapsed_s = elapsed_s
        if elapsed_s >= self.duration_s:
            return self._stop('duration_complete')
        if self._direction * measured_speed_mps < -.005:
            return self._stop('wrong_direction')
        if self._decision.stage == 'starting':
            # Chưa xác nhận đủ trước hạn thì dừng, không kéo dài pha đề để chờ.
            if elapsed_s >= self.plan.startup_timeout_s:
                return self._stop('startup_timeout')
        if (type(sequence) is not int or not 0 <= sequence <= 65535 or
                type(device_time_ms) is not int or not 0 <= device_time_ms <= 0xffffffff or
                type(drive_active) is not bool):
            return self._stop('invalid_sample_identity')
        sample = (sequence, device_time_ms, measured_speed_mps, drive_active)
        gap = False
        if self._last_sample is not None:
            last_seq, last_ms, _, _ = self._last_sample
            if sequence == last_seq:
                return self._decision if sample == self._last_sample else self._stop('conflicting_duplicate')
            seq_delta = (sequence-last_seq)&0xffff
            dt = (device_time_ms-last_ms)&0xffffffff
            if seq_delta >= 0x8000 or dt == 0 or dt >= 0x80000000:
                return self._stop('sample_order_error')
            gap = dt != MOTION_SAMPLE_PERIOD_MS
        self._last_sample = sample
        if self._decision.stage == 'starting':
            if gap or not drive_active or self._direction*measured_speed_mps <= .005:
                self._motion_first_ms = None
                self._motion_count = self._motion_span_ms = 0
            if drive_active and self._direction*measured_speed_mps > .005:
                if self._motion_first_ms is None:
                    self._motion_first_ms = device_time_ms
                self._motion_count += 1
                self._motion_span_ms = (device_time_ms-self._motion_first_ms)&0xffffffff
                if self._motion_count >= MOTION_CONFIRM_SAMPLES and self._motion_span_ms >= MOTION_CONFIRM_MS:
                    self._confirmed = True
                    self._decision = TaperDecision('holding', self.plan.hold_speed_mps, 'continuous_motion_confirmed')
        return self._decision

    def _stop(self, reason: str) -> TaperDecision:
        self._decision = TaperDecision('stopped', 0., reason)
        return self._decision
