"""Dựng bản đồ xem thử từ các bản ghi C1 đứng yên và kiểm định vị trên vòng quét giữ lại.

Không có mốc neo đo thật: gốc là tâm LiDAR ở chỗ đặt đầu tiên, luôn session_ready=False.
Các vòng kiểm tra không tham gia dựng/ghép bản đồ. Độ lệch đo được chỉ là khả năng lặp lại,
không phải độ chính xác vị trí xe so với sa bàn hay một phép nghiệm thu chạy thật.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import math
from pathlib import Path
import threading
import time

import numpy as np

from autopark.lidar.localize import LocalizationMap, LocalizeConfig, localize
from autopark.lidar.map_builder import MapBuildConfig, MapBuildResult, PlacementSpec, build_static_map, write_map
from autopark.lidar.recording import Recording, read_recording
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN
from autopark.perception.paths import atomic_write_json

PROJECT = Path(__file__).resolve().parents[2]
RECORD_ROOT = PROJECT / "runs" / "lidar_pi"
MAP_ROOT = PROJECT / "runs" / "lidar_maps"
PREVIEW_CONFIG = MapBuildConfig(resolution=0.04, max_range=5.0, skip_seconds=1.0)


def recordings_in(root: Path = RECORD_ROOT) -> list[Path]:
    """Không mở thiết bị; chỉ tìm bản ghi đã lưu, mới nhất trước."""
    return sorted((p for p in Path(root).glob("*.npz") if p.is_file()),
                  key=lambda p: p.stat().st_mtime_ns, reverse=True)


def new_preview_dir(root: Path = MAP_ROOT) -> Path:
    return Path(root) / ("preview_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))


@dataclass(frozen=True)
class PlacementInput:
    path: Path
    recording: Recording
    spec: PlacementSpec
    train: tuple[int, ...]
    holdout: tuple[int, ...]
    duration: float
    valid_fraction: float


@dataclass(frozen=True)
class PreviewResult:
    out: Path
    map_result: MapBuildResult
    report: dict

    @property
    def image(self) -> Path | None:
        p = self.out / "map.png"
        return p if self.map_result.ok and p.is_file() else None


@dataclass(frozen=True)
class TrackingSnapshot:
    status: str
    pose: tuple[float, float, float] | None = None
    matched: float | None = None
    age_s: float | None = None
    reason: str = ""
    published_at: float = 0.0


class PreviewTracker:
    """Định vị TÂM LiDAR, không suy ra thân xe khi góc gá chưa đo. Mất khớp không công bố pose cũ."""

    def __init__(self, preview: PreviewResult):
        result = preview.map_result
        if not result.ok or not preview.report["repeatable"] or result.session_ready:
            raise ValueError("Cần bản đồ xem thử đã qua kiểm vòng giữ lại")
        self.map = LocalizationMap(result.states, result.grid, LocalizeConfig(**result.meta["localize_config"]))
        self.guess = result.placements[0].pose

    def update(self, scan, now_s: float) -> TrackingSnapshot:
        age = now_s - scan.stamp.t
        if not scan.stamp.valid or not 0 <= age <= 0.5:
            return TrackingSnapshot("Dữ liệu quá hạn", age_s=age, reason="Chưa có vòng quét mới dùng được")
        estimate = localize(self.map, scan.angles_rad, scan.ranges_m, self.guess,
                            window=(0.3, 0.3, math.radians(20)))
        if not estimate.ok:
            return TrackingSnapshot("Mất định vị", matched=float(estimate.matched_fraction), age_s=age,
                                    reason=f"{estimate.status}: {', '.join(estimate.reasons)}")
        self.guess = (float(estimate.x), float(estimate.y), float(estimate.theta))
        return TrackingSnapshot("Đã khớp", self.guess, float(estimate.matched_fraction), age)


class LivePreviewTracker:
    """Nghe vòng quét từ *luồng Quan sát Pi đang mở*; không mở cổng serial, không dùng VehicleIO."""

    def __init__(self, preview: PreviewResult, *, source_factory=None):
        self.tracker = PreviewTracker(preview)
        self.mirror = preview.map_result.meta.get("mirror")
        if not isinstance(self.mirror, bool):
            raise ValueError("Bản ghi chưa xác định chiều góc LiDAR để theo dõi trực tiếp")
        if source_factory is None:
            from autopark.lidar.pi_source import PiLidarSource
            source_factory = PiLidarSource
        self.source_factory = source_factory
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._snapshot = TrackingSnapshot("Chờ vòng quét", reason="Quan sát Pi phải đang nhận C1", published_at=time.monotonic())
        self._thread = threading.Thread(target=self._run, name="lidar-preview-tracker", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _publish(self, value: TrackingSnapshot):
        from dataclasses import replace
        with self._lock:
            self._snapshot = replace(value, published_at=time.monotonic())

    def snapshot(self):
        with self._lock:
            s = self._snapshot
        if s.pose is not None and time.monotonic() - s.published_at > 0.7:
            return TrackingSnapshot("Dữ liệu quá hạn", reason="Không có kết quả định vị mới")
        return s

    def _run(self):
        source = None
        try:
            source = self.source_factory()
            source.mirror = self.mirror
            source.start()
            while not self._stop.is_set():
                try:
                    scan = source.read()
                except TimeoutError:
                    self._publish(TrackingSnapshot("Chờ vòng quét", reason="Mở Quan sát Pi và kiểm C1"))
                    continue
                if scan is None:
                    self._publish(TrackingSnapshot("Mất dữ liệu", reason="Không có vòng quét"))
                    break
                if not self._stop.is_set():
                    self._publish(self.tracker.update(scan, source.now()))
        except Exception as exc:
            self._publish(TrackingSnapshot("Lỗi", reason=str(exc)))
        finally:
            if source is not None:
                source.close()

    def stop(self):
        self._stop.set()
        self._thread.join(2.0)
        self._publish(TrackingSnapshot("Đã dừng"))


def split_placement(path: Path, config: MapBuildConfig, *, holdout_fraction=0.30) -> PlacementInput:
    """Tách theo thời gian, không để vòng kiểm tra rơi vào đoạn dựng bản đồ."""
    path = Path(path).resolve()
    recording = read_recording(path)
    t = np.asarray(recording.t, dtype=float)
    if not len(t) or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError(f"{path.name}: thời gian vòng quét thiếu hoặc không tăng")
    if not 0.1 <= holdout_fraction <= 0.5:
        raise ValueError("tỷ lệ giữ lại phải từ 0,1 đến 0,5")
    rel = t - t[0]
    indices = np.flatnonzero(rel >= config.skip_seconds - 1e-9)
    if len(indices) < 20:
        raise ValueError(f"{path.name}: chỉ {len(indices)} vòng sau khởi động; ghi ít nhất 10 giây khi C1 đứng yên")
    cut = min(max(8, int(len(indices) * (1 - holdout_fraction))), len(indices) - 5)
    train = tuple(int(v) for v in indices[:cut])
    holdout = tuple(int(v) for v in indices[cut:])
    end = float((rel[train[-1]] + rel[holdout[0]]) / 2)
    valid = total = 0
    for i in indices:
        _, r, _ = recording.beams(int(i))
        r = np.asarray(r, dtype=float)
        valid += int((np.isfinite(r) & (r >= config.min_range) & (r <= config.max_range)).sum())
        total += len(r)
    if valid == 0:
        raise ValueError(f"{path.name}: không có điểm LiDAR hợp lệ trong tầm bản đồ")
    spec = PlacementSpec(path, t1_s=end, name=path.stem)
    return PlacementInput(path, recording, spec, train, holdout, float(rel[-1]), valid / total if total else 0.0)


def _pick(indices: tuple[int, ...], limit: int) -> list[int]:
    if len(indices) <= limit:
        return list(indices)
    return [indices[int(round(v))] for v in np.linspace(0, len(indices) - 1, limit)]


def _validate_placement(lmap: LocalizationMap, data: PlacementInput, expected, *, limit=8) -> dict:
    rows = []
    for i in _pick(data.holdout, limit):
        a, r, _ = data.recording.beams(i)
        estimate = localize(lmap, a, r, expected, window=(0.3, 0.3, math.radians(20)))
        dm = math.hypot(estimate.x - expected[0], estimate.y - expected[1]) if estimate.ok else None
        dy = estimate.theta - expected[2]
        dd = abs(math.degrees(math.atan2(math.sin(dy), math.cos(dy)))) if estimate.ok else None
        rows.append({"index": i, "t_s": float(data.recording.t[i] - data.recording.t[0]),
                     "status": estimate.status, "reasons": list(estimate.reasons),
                     "x_m": float(estimate.x) if estimate.ok else None, "y_m": float(estimate.y) if estimate.ok else None,
                     "yaw_deg": math.degrees(estimate.theta) if estimate.ok else None, "deviation_m": dm,
                     "deviation_deg": dd, "matched_fraction": float(estimate.matched_fraction),
                     "time_ms": float(estimate.time_ms)})
    good = [r for r in rows if r["deviation_m"] is not None]
    max_m = max((r["deviation_m"] for r in good), default=None)
    max_deg = max((r["deviation_deg"] for r in good), default=None)
    # Chỉ ngưỡng xem thử, không phải cờ nghiệm thu của configs/dinh_vi_lidar_v0.json.
    passed = bool(good and len(good) / len(rows) >= 0.8 and max_m <= 0.05 and max_deg <= 2.0)
    return {"tested": len(rows), "ok": len(good), "max_deviation_m": max_m, "max_deviation_deg": max_deg,
            "preview_repeatable": passed, "rows": rows}


def build_preview(paths, out: Path | None = None, *, config: MapBuildConfig = PREVIEW_CONFIG) -> PreviewResult:
    """Offline, không mở C1 hay gửi lệnh xe. Kết quả không thể dùng làm map sa bàn để START."""
    paths = [Path(p).resolve() for p in paths]
    if not paths or len(set(paths)) != len(paths):
        raise ValueError("Chọn ít nhất một bản ghi khác nhau, một file cho mỗi chỗ đặt đứng yên")
    if len(paths) > 8:
        raise ValueError("Giới hạn 8 chỗ đặt cho một lượt xem thử")
    out = Path(out) if out is not None else new_preview_dir()
    if out.exists():
        raise ValueError(f"Thư mục kết quả đã tồn tại: {out}")
    inputs = [split_placement(p, config) for p in paths]
    lcfg = LocalizeConfig(min_range_m=config.min_range, max_range_m=config.max_range)
    result = build_static_map([p.spec for p in inputs], anchor=None, config=config, localize_config=lcfg)
    report = {"kind": "lidar_mapping_preview", "frame": result.frame, "session_ready": False,
              "map_ok": result.ok, "warnings": list(result.warnings_vi), "reasons": list(result.reasons_vi),
              "verification": "Vòng giữ lại tại cùng chỗ đặt; không phải độ chính xác tuyệt đối.",
              "placements": [], "repeatable": False}
    lmap = None
    if result.ok:
        try:
            lmap = LocalizationMap(result.states, result.grid, lcfg)
        except ValueError as exc:
            report["warnings"].append(str(exc))
        report["cells"] = {"free": int(np.sum(result.states == FREE)), "occupied": int(np.sum(result.states == OCCUPIED)),
                           "unknown": int(np.sum(result.states == UNKNOWN))}
    for i, p in enumerate(inputs):
        pose = result.placements[i].pose if i < len(result.placements) else None
        verify = _validate_placement(lmap, p, pose) if lmap is not None and pose is not None else None
        report["placements"].append({"file": str(p.path), "source": p.recording.meta.get("source_id", "unknown"),
                                     "duration_s": p.duration, "train_scans": len(p.train), "holdout_scans": len(p.holdout),
                                     "valid_beam_fraction": p.valid_fraction, "relative_pose": list(pose) if pose else None,
                                     "holdout": verify})
    report["repeatable"] = bool(result.ok and all(p["holdout"] and p["holdout"]["preview_repeatable"] for p in report["placements"]))
    if result.ok and not report["repeatable"]:
        report["warnings"].append("Kiểm vòng giữ lại chưa đạt; giữ C1 đứng yên, ghi lại với cảnh ổn định hoặc thêm chỗ đặt chồng lấp.")
    write_map(result, out)
    atomic_write_json(out / "preview_report.json", report)
    return PreviewResult(out, result, report)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recording", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        r = build_preview(args.recording, args.out)
    except (OSError, ValueError, KeyError) as exc:
        print(f"Không dựng được: {exc}")
        return 2
    print(r.out, "Bản đồ xem thử" if r.map_result.ok else "Không ghép được", "lặp lại đạt" if r.report["repeatable"] else "chưa đạt")
    return 0 if r.map_result.ok and r.report["repeatable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
