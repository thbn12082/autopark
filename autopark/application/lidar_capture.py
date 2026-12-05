"""Ghi một chỗ đặt C1 đứng yên từ luồng Quan sát Pi đang mở; không mở thiết bị.

Mỗi phiên dùng một token ghi riêng. Chỉ tự thêm vào danh sách dựng bản đồ nếu
phiên đủ thời lượng, đủ vòng và nhất quán; tệp chưa đạt được giữ riêng ở ``partial``.
Không suy ra xe thật đứng yên chỉ vì ghi đủ vòng (người dùng phải giữ xe tại chỗ).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path
import time
from uuid import uuid4
from zipfile import BadZipFile

import numpy as np

from autopark.lidar.recording import read_recording


FRESH_SCAN_S = 0.75


@dataclass(frozen=True)
class CaptureSnapshot:
    state: str                    # recording / done / error / cancelled
    count: int = 0
    remaining_s: float = 0.0
    message: str = ""
    path: Path | None = None
    accepted: bool = False


_CURRENT_CAPTURE_LINK = object()


class PlacementCapture:
    """Phiên ghi có thời hạn cho wizard. Không start/stop chính luồng Quan sát Pi."""

    def __init__(self, link, record_root, *, duration_s=15.0, min_duration_s=10.0,
                 min_scans=80, clock=time.monotonic):
        if (not math.isfinite(duration_s) or not math.isfinite(min_duration_s) or
                not 0 < min_duration_s <= duration_s or
                type(min_scans) is not int or min_scans < 2):
            raise ValueError("Thời lượng/số vòng ghi LiDAR không hợp lệ")
        self.link = link
        self.record_root = Path(record_root).resolve()
        self.duration_s = float(duration_s)
        self.min_duration_s = float(min_duration_s)
        self.min_scans = min_scans
        self.clock = clock
        self._owner = object()
        self._started_at = None
        self._generation = None
        self._path = None
        self._snapshot: CaptureSnapshot | None = None

    @staticmethod
    def _fresh(view, now):
        scan = getattr(view, "scan", None)
        scan_at = getattr(view, "scan_at", None)
        return (getattr(view, "status", None) == "live" and scan is not None and
                getattr(getattr(scan, "stamp", None), "valid", False) and scan_at is not None and
                0 <= now - scan_at <= FRESH_SCAN_S)

    def _new_path(self) -> Path:
        # Tệp chưa đạt nằm ngoài danh sách mặc định glob *.npz. Không ghi đè bản ghi cũ.
        pending = self.record_root / "partial"
        pending.mkdir(parents=True, exist_ok=True)
        while True:
            name = f"c1_cho_dat_{datetime.now():%Y%m%d_%H%M%S_%f}_{uuid4().hex}.npz"
            path = pending / name
            if all(not p.exists() for folder in (pending, self.record_root)
                   for p in (folder / name, (folder / name).with_suffix(".json"))):
                return path

    def start(self):
        if self._snapshot is not None:
            raise RuntimeError("Phiên ghi đã bắt đầu; tạo phiên mới cho chỗ đặt khác")
        if self.link is None:
            raise RuntimeError("Chưa có kết nối C1")
        view = self.link.snapshot()
        if not self._fresh(view, self.clock()):
            raise RuntimeError("Chưa có vòng C1 mới; kết nối Pi và chờ LiDAR cập nhật trước khi ghi")
        if self.link.lidar_recording_count() is not None:
            raise RuntimeError("Đang có phiên ghi LiDAR khác; hãy dừng phiên đó trước")
        self._generation = getattr(view, "stream_generation", None)
        self._path = Path(self.link.start_lidar_recording(
            self._new_path(), {"capture_mode": "wizard_placement", "placement_static_requested": True,
                               "requested_duration_s": self.duration_s},
            cameras=False, owner=self._owner))
        self._started_at = self.clock()
        self._snapshot = CaptureSnapshot("recording", 0, self.duration_s,
                                         "Đang ghi C1 — giữ xe đứng yên", self._path)
        return self

    def _live_problem(self, current_link, now) -> str:
        if current_link is not self.link:
            return "Luồng Pi đã thay đổi hoặc ngắt khi đang ghi"
        view = self.link.snapshot()
        if getattr(view, "stream_generation", None) != self._generation:
            return "Luồng Pi đã kết nối lại khi đang ghi"
        if not self._fresh(view, now):
            return "Mất vòng C1 mới khi đang ghi"
        if self.link.lidar_recording_count(owner=self._owner) is None:
            return "Phiên ghi C1 không còn hoạt động"
        return ""

    def poll(self, current_link) -> CaptureSnapshot:
        """Được gọi từ timer/UI; tự chốt khi đủ thời gian, không nhận tệp nếu mất luồng."""
        if self._snapshot is None:
            raise RuntimeError("Chưa bắt đầu ghi LiDAR")
        if self._snapshot.state != "recording":
            return self._snapshot
        now = self.clock()
        problem = self._live_problem(current_link, now)
        if problem:
            return self._complete("error", problem)
        elapsed = now - self._started_at
        if elapsed >= self.duration_s:
            return self._complete("done", "")
        count = self.link.lidar_recording_count(owner=self._owner)
        self._snapshot = CaptureSnapshot("recording", count or 0, self.duration_s - elapsed,
                                         "Đang ghi C1 — giữ xe đứng yên", self._path)
        return self._snapshot

    def finish(self, current_link=_CURRENT_CAPTURE_LINK) -> CaptureSnapshot:
        """Chốt sớm theo yêu cầu: vẫn phải đủ thời lượng/số vòng và luồng C1 còn mới."""
        if self._snapshot is None:
            raise RuntimeError("Chưa bắt đầu ghi LiDAR")
        if self._snapshot.state != "recording":
            return self._snapshot
        if current_link is _CURRENT_CAPTURE_LINK:
            current_link = self.link
        problem = self._live_problem(current_link, self.clock())
        return self._complete("error" if problem else "done", problem)

    def cancel(self) -> CaptureSnapshot:
        """Hủy việc thêm chỗ đặt nhưng vẫn lưu dữ liệu đã thu; không đóng luồng Pi."""
        if self._snapshot is None:
            self._snapshot = CaptureSnapshot("cancelled", message="Đã hủy ghi C1")
        elif self._snapshot.state == "recording":
            return self._complete("cancelled", "Đã hủy ghi C1")
        return self._snapshot

    def _promote(self, path: Path) -> Path:
        # Metadata trước, NPZ sau để danh sách chỉ thấy một bản ghi hoàn chỉnh.
        final = self.record_root / path.name
        meta, final_meta = path.with_suffix(".json"), final.with_suffix(".json")
        if final.exists() or final_meta.exists():
            raise FileExistsError("Tên bản ghi đã tồn tại; giữ tệp ở thư mục partial")
        meta.rename(final_meta)
        try:
            path.rename(final)
        except OSError:
            final_meta.rename(meta)
            raise
        return final

    def _validate_file(self, path, count, elapsed) -> None:
        if elapsed < self.min_duration_s or count < self.min_scans:
            raise ValueError(f"Chỉ ghi {elapsed:.1f} giây / {count} vòng; cần ít nhất "
                             f"{self.min_duration_s:g} giây và {self.min_scans} vòng")
        recording = read_recording(path)
        meta = recording.meta
        if (meta.get("scans") != count or meta.get("source_id") != "pi_lidar" or
                meta.get("capture_mode") != "wizard_placement" or meta.get("mirror") is not False or
                meta.get("clock") != "pi_monotonic_s" or meta.get("placement_static_requested") is not True or
                meta.get("requested_duration_s") != self.duration_s):
            raise ValueError("Tệp mô tả không khớp dữ liệu phiên ghi C1")
        t = np.asarray(recording.t, dtype=float)
        if len(t) != count or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
            raise ValueError("Số vòng/thời gian ghi không nhất quán")
        # C1 có mẫu rời rạc ~10Hz. Cho phép sai số tối đa bằng ngưỡng tuổi mẫu, nhưng
        # không nhận bản ghi gom/bù dữ liệu thiếu hoặc gián đoạn dài giữa các vòng.
        span = t[-1] - t[0]
        if (not self.min_duration_s - FRESH_SCAN_S <= span <= elapsed + FRESH_SCAN_S or
                np.any(np.diff(t) > FRESH_SCAN_S)):
            raise ValueError("Thời lượng vòng thực không đủ hoặc có gián đoạn C1")
        # Cùng giới hạn và thời gian bỏ đầu với bản dựng xem thử. Chỉ kiểm tra
        # dữ liệu đủ cơ bản để đưa sang bước dựng; không khẳng định khớp hình học.
        from autopark.application.lidar_mapping import PREVIEW_CONFIG
        points = (np.isfinite(recording.angles) & np.isfinite(recording.ranges) &
                  (recording.ranges >= PREVIEW_CONFIG.min_range) &
                  (recording.ranges <= PREVIEW_CONFIG.max_range))
        usable = sum(bool(points[recording.offsets[i]:recording.offsets[i + 1]].any())
                     for i in np.flatnonzero(t - t[0] >= PREVIEW_CONFIG.skip_seconds - 1e-9))
        if usable < min(20, self.min_scans):
            raise ValueError(f"Chỉ {usable} vòng có điểm trong tầm bản đồ sau khi bỏ đoạn đầu; ghi lại C1")

    def _complete(self, state: str, message: str) -> CaptureSnapshot:
        # Chỉ dừng token của phiên này, kể cả khi trang khác đã mở luồng mới.
        elapsed = max(0.0, self.clock() - self._started_at)
        path, count = self._path, self._snapshot.count
        saved = None
        try:
            saved = self.link.stop_lidar_recording(owner=self._owner)
        except (OSError, RuntimeError, ValueError) as exc:
            state = "error"
            message = f"{message}. Lỗi lưu C1: {exc}" if message else f"Lỗi lưu C1: {exc}"
        if saved is not None:
            saved_path, count = saved
            saved_path = Path(saved_path)
            if saved_path != path:
                state, message = "error", "Đường dẫn bản ghi không khớp phiên ghi này"
            elif state == "done":
                try:
                    self._validate_file(path, count, elapsed)
                    path = self._promote(path)
                except (OSError, RuntimeError, ValueError, KeyError, EOFError, BadZipFile) as exc:
                    state, message = "error", str(exc)
        elif state == "done":
            state, message = "error", "Phiên ghi đã dừng trước khi đủ dữ liệu"

        if path is not None and not path.is_file():
            path = None
        elif path is not None and saved is None:
            # close() của luồng có thể đã ghi tệp trước khi UI nhìn thấy mất kết nối.
            try:
                count = len(read_recording(path))
            except (OSError, ValueError, KeyError, EOFError, BadZipFile):
                pass
        if state == "done":
            message = f"Đã ghi {count} vòng C1; đã thêm chỗ đặt vào danh sách."
        else:
            message = message or "Bản ghi chưa đạt yêu cầu"
            if path is not None:
                message += " · Giữ bản ghi dang dở, không thêm vào danh sách."
        self._snapshot = CaptureSnapshot(state, count, 0.0, message, path, state == "done")
        return self._snapshot
