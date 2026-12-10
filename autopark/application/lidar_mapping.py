"""Dựng bản đồ xem thử từ các bản ghi C1 đứng yên và kiểm định vị trên vòng quét giữ lại.

Không có mốc neo đo thật: gốc là tâm LiDAR ở chỗ đặt đầu tiên, luôn session_ready=False.
Các vòng kiểm tra không tham gia dựng/ghép bản đồ. Độ lệch đo được chỉ là khả năng lặp lại,
không phải độ chính xác vị trí xe so với sa bàn hay một phép nghiệm thu chạy thật.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, replace
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import threading
import time

import numpy as np

from autopark.lidar.localize import LocalizationMap, LocalizeConfig, load_map, localize
from autopark.lidar.map_builder import (MapBuildConfig, MapBuildResult, PlacementSpec, PlacementResult,
                                      SENSOR_FRAME, build_static_map, read_map_build, render_map, write_map)
from autopark.lidar.recording import Recording, read_recording
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN
from autopark.perception.paths import atomic_write_json
from autopark.power_throttling import apply_ecoqos_policy, ecoqos_state

PROJECT = Path(__file__).resolve().parents[2]
RECORD_ROOT = PROJECT / "runs" / "lidar_pi"
MAP_ROOT = PROJECT / "runs" / "lidar_maps"
PREVIEW_CONFIG = MapBuildConfig(resolution=0.04, max_range=5.0, skip_seconds=1.0)
MIN_PLACEMENT_SCANS = 20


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
class ReplayResult:
    out: Path
    report: dict

    @property
    def image(self) -> Path:
        return self.out / "trajectory.png"


@dataclass(frozen=True)
class TrackingSnapshot:
    status: str
    pose: tuple[float, float, float] | None = None
    matched: float | None = None
    age_s: float | None = None
    reason: str = ""
    published_at: float = 0.0
    reacquired: bool = False


class PreviewTracker:
    """Định vị TÂM LiDAR, không suy ra thân xe khi góc gá chưa đo. Mất khớp không công bố pose cũ."""

    def __init__(self, preview: PreviewResult):
        result = preview.map_result
        if not result.ok or not preview.report["repeatable"] or result.session_ready:
            raise ValueError("Cần bản đồ xem thử đã qua kiểm vòng giữ lại")
        self.map = LocalizationMap(result.states, result.grid, LocalizeConfig(**result.meta["localize_config"]))
        self.guess = result.placements[0].pose
        self._last_stamp = -math.inf
        self._confirmed = False
        self._candidate = None
        self._confirm_count = 0
        self._bad = 0
        self._last_global_at = -math.inf
        self._ever_confirmed = False

    def mark_gap(self):
        self._confirmed = False
        self._candidate = None
        self._confirm_count = 0

    @staticmethod
    def _near(a, b):
        dy = a[2] - b[2]
        return math.hypot(a[0] - b[0], a[1] - b[1]) <= 0.06 and \
            abs(math.atan2(math.sin(dy), math.cos(dy))) <= math.radians(5)

    def update(self, scan, now_s: float) -> TrackingSnapshot:
        age = now_s - scan.stamp.t
        if not scan.stamp.valid or not 0 <= age <= 0.5:
            self.mark_gap()
            return TrackingSnapshot("Dữ liệu quá hạn", age_s=age, reason="Chưa có vòng quét mới dùng được")
        if scan.stamp.t <= self._last_stamp:
            self.mark_gap()
            return TrackingSnapshot("Vòng quét trùng hoặc cũ", age_s=age)
        if scan.stamp.t - self._last_stamp > 0.5:
            self.mark_gap()
        self._last_stamp = scan.stamp.t
        estimate = localize(self.map, scan.angles_rad, scan.ranges_m, self.guess,
                            window=(0.3, 0.3, math.radians(20)))
        if not estimate.ok:
            self.mark_gap()
            self._bad += 1
            # Preview không điều khiển xe. Chỉ thử tìm toàn cục có hạn tần suất; không công bố ngay một đỉnh đơn lẻ.
            if self._bad >= 3 and now_s - self._last_global_at >= 1.0:
                self._last_global_at = now_s
                estimate = localize(self.map, scan.angles_rad, scan.ranges_m, self.guess, global_search=True)
            if not estimate.ok:
                return TrackingSnapshot("Mất định vị", matched=float(estimate.matched_fraction), age_s=age,
                                        reason=f"{estimate.status}: {', '.join(estimate.reasons)}")
        self._bad = 0
        pose = (float(estimate.x), float(estimate.y), float(estimate.theta))
        self.guess = pose
        reacquired = False
        if not self._confirmed:
            self._confirm_count = self._confirm_count + 1 if self._candidate and self._near(pose, self._candidate) else 1
            self._candidate = pose
            if self._confirm_count < 3:
                return TrackingSnapshot("Đang xác nhận vị trí", matched=float(estimate.matched_fraction), age_s=age,
                                        reason=f"{self._confirm_count}/3 vòng nhất quán")
            self._confirmed = True
            reacquired = self._ever_confirmed
            self._ever_confirmed = True
        return TrackingSnapshot("Đã khớp", pose, float(estimate.matched_fraction), age, reacquired=reacquired)


class LivePreviewTracker:
    """Nghe vòng quét từ *luồng Quan sát xe đang mở*; không mở cổng serial, không dùng VehicleIO."""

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
        self._snapshot = TrackingSnapshot("Chờ vòng quét", reason="Quan sát xe phải đang nhận C1", published_at=time.monotonic())
        self._thread = threading.Thread(target=self._run, name="lidar-preview-tracker", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _publish(self, value: TrackingSnapshot):
        with self._lock:
            # stop() may finish its bounded join before read/localize returns.
            # A late result must never revive a stopped preview.
            if not self._stop.is_set():
                self._snapshot = replace(value, published_at=time.monotonic())

    def snapshot(self):
        with self._lock:
            s = self._snapshot
        if s.pose is not None:
            age = (s.age_s or 0.0) + max(0.0, time.monotonic() - s.published_at)
            if age > 0.5:
                return TrackingSnapshot("Dữ liệu quá hạn", age_s=age, reason="Không có kết quả định vị mới")
            return replace(s, age_s=age)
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
                    self.tracker.mark_gap()
                    self._publish(TrackingSnapshot("Chờ vòng quét", reason="Mở Quan sát xe và kiểm C1"))
                    continue
                if scan is None:
                    self._publish(TrackingSnapshot("Mất dữ liệu", reason="Không có vòng quét"))
                    break
                if not self._stop.is_set():
                    value = self.tracker.update(scan, source.now())
                    age = source.now() - scan.stamp.t
                    # Tính toán tìm toàn cục có thể vượt thời gian hiệu lực của vòng đang xử lý.
                    if not 0 <= age <= 0.5:
                        self.tracker.mark_gap()
                        value = TrackingSnapshot("Dữ liệu quá hạn", age_s=age, reason="Vòng quét cũ sau khi khớp")
                    else:
                        value = replace(value, age_s=age)
                    self._publish(value)
        except Exception as exc:
            self._publish(TrackingSnapshot("Lỗi", reason=str(exc)))
        finally:
            if source is not None:
                source.close()

    def stop(self):
        self._stop.set()
        self._thread.join(2.0)
        with self._lock:
            self._snapshot = TrackingSnapshot("Đã dừng", published_at=time.monotonic())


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
    if len(indices) < MIN_PLACEMENT_SCANS:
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
    if len({_hash(p) for p in paths}) != len(paths):
        raise ValueError("Bản ghi trùng nội dung: không coi bản sao khác tên là chỗ đặt độc lập")
    inputs = [split_placement(p, config) for p in paths]
    lcfg = LocalizeConfig(min_range_m=config.min_range, max_range_m=config.max_range)
    result = build_static_map([p.spec for p in inputs], anchor=None, config=config, localize_config=lcfg)
    report = {"kind": "lidar_mapping_preview", "frame": result.frame, "session_ready": False,
              "ecoqos": ecoqos_state(),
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
                                     "holdout_indices": list(p.holdout),
                                     "valid_beam_fraction": p.valid_fraction, "relative_pose": list(pose) if pose else None,
                                     "holdout": verify})
    report["repeatable"] = bool(result.ok and all(p["holdout"] and p["holdout"]["preview_repeatable"] for p in report["placements"]))
    if result.ok and not report["repeatable"]:
        report["warnings"].append("Kiểm vòng giữ lại chưa đạt; giữ C1 đứng yên, ghi lại với cảnh ổn định hoặc thêm chỗ đặt chồng lấp.")
    write_map(result, out)
    if result.ok:
        report["map_sha256"] = _hash(out / "costmap.json")
        report["map_report_sha256"] = _hash(out / "map_build.json")
        report["image_sha256"] = _hash(out / "map.png")
    atomic_write_json(out / "preview_report.json", report)
    return PreviewResult(out, result, report)


def _hash(path: Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def open_preview(out: Path) -> PreviewResult:
    """Mở lại bản đồ xem thử đã lưu; kiểm bằng hash, không nâng thành bản đồ sa bàn."""
    out = Path(out).resolve()
    report = json.loads((out / "preview_report.json").read_text(encoding="utf-8"))
    block = read_map_build(out)
    if (report.get("kind") != "lidar_mapping_preview" or report.get("frame") != SENSOR_FRAME or
            report.get("session_ready") is not False or block.get("session_ready") is not False or
            block.get("frame") != SENSOR_FRAME or report.get("map_ok") is not True):
        raise ValueError("Không phải bản đồ xem thử tương đối hợp lệ")
    if (report.get("map_sha256") != _hash(out / "costmap.json") or
            report.get("map_report_sha256") != _hash(out / "map_build.json") or
            report.get("image_sha256") != _hash(out / "map.png")):
        raise ValueError("Bản đồ cũ chưa có hash hoặc đã thay đổi; dựng lại từ bản ghi")
    full_report = json.loads((out / "map_build.json").read_text(encoding="utf-8"))
    if full_report.get("frame") != SENSOR_FRAME or full_report.get("session_ready") is not False:
        raise ValueError("Báo cáo dựng bản đồ không khớp bản xem thử")
    block = {**block, "localize_config": full_report["localize_config"]}
    lcfg = LocalizeConfig(**block["localize_config"])
    lmap = load_map(out, lcfg)
    placements = []
    stored = full_report["placements"]
    if len(stored) != len(report["placements"]):
        raise ValueError("Số chỗ đặt trong báo cáo không khớp bản đồ")
    config = MapBuildConfig(**full_report["config"])
    for i, (p, m) in enumerate(zip(report["placements"], stored), 1):
        pose = p.get("relative_pose")
        if not isinstance(pose, list) or len(pose) != 3 or not all(math.isfinite(float(v)) for v in pose):
            raise ValueError("Tư thế chỗ đặt trong báo cáo không hợp lệ")
        mp = m["pose"]
        map_pose = (mp["x_m"], mp["y_m"], math.radians(mp["yaw_deg"]))
        path = Path(p["file"]).resolve()
        if (path != Path(m["path"]).resolve() or not np.allclose(pose, map_pose, atol=1e-8, rtol=0) or
                p["train_scans"] != m["scans"]):
            raise ValueError("Chỗ đặt trong báo cáo không khớp bản đồ đã lưu")
        if not path.is_file() or full_report["inputs_sha256"].get(str(path)) != _hash(path):
            raise ValueError(f"Thiếu hoặc đổi bản ghi gốc {path.name}; dựng lại preview để kiểm chứng")
        # Mở lại không phó mặc vào chỉ số holdout/nhãn đạt trong JSON đã lưu.
        split = split_placement(path, config)
        if split.recording.meta.get("mirror") != full_report.get("mirror"):
            raise ValueError("Chiều góc bản ghi gốc không khớp bản đồ đã lưu")
        if (len(split.train) != m["scans"] or m["t1_s"] is None or
                not math.isclose(split.spec.t1_s, m["t1_s"], abs_tol=1e-9) or
                list(split.holdout) != p.get("holdout_indices")):
            raise ValueError("Nhóm vòng giữ lại không khớp với bản ghi gốc và đoạn đã dựng")
        p["holdout"] = _validate_placement(lmap, split, map_pose)
        placements.append(PlacementResult(i, Path(p["file"]).stem, p["file"], None, None,
                                          scans=int(p["train_scans"]), pose=tuple(float(v) for v in pose)))
    if not placements:
        raise ValueError("Bản đồ không có chỗ đặt")
    report["repeatable"] = all(p["holdout"]["preview_repeatable"] for p in report["placements"])
    result = MapBuildResult(True, [], list(report.get("warnings", [])), lmap.states, lmap.grid, None,
                            placements, SENSOR_FRAME, None, block)
    return PreviewResult(out, result, report)


def replay_preview(preview: PreviewResult, recording_path: Path, out: Path | None = None) -> ReplayResult:
    """Phát lại file khác hoặc chỉ phần holdout nếu file đã dùng dựng bản đồ. Lưu vệt chỉ khi pose hợp lệ."""
    import cv2
    from collections import Counter
    recording_path = Path(recording_path).resolve()
    rec = read_recording(recording_path)
    t = np.asarray(rec.t, float)
    if not len(t) or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError("Bản ghi phát lại không có thời gian tăng hợp lệ")
    if rec.meta.get("mirror") != preview.map_result.meta.get("mirror"):
        raise ValueError("Chiều góc của bản ghi phát lại không khớp bản đồ")
    tracker = PreviewTracker(preview)
    out = Path(out) if out is not None else Path(preview.out) / ("replay_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    if out.exists():
        raise ValueError(f"Thư mục kết quả đã có: {out}")
    recording_hash = _hash(recording_path)
    recorded = preview.map_result.meta.get("inputs_sha256", {})
    indices = list(range(len(t)))
    kind = "independent_recording"
    # Cả bản sao khác tên nhưng cùng hash cũng không được dùng các vòng dựng để tự chấm.
    for p in preview.report["placements"]:
        path = str(Path(p["file"]).resolve())
        if Path(path) == recording_path and recorded.get(path) != recording_hash:
            raise ValueError("Bản ghi gốc đã thay đổi; dựng lại bản đồ trước khi phát lại")
        if recorded.get(path) == recording_hash:
            split = split_placement(recording_path, MapBuildConfig(**preview.map_result.meta["config"]))
            indices = list(split.holdout)
            if indices != p.get("holdout_indices") or len(split.train) != p.get("train_scans"):
                raise ValueError("Nhóm vòng giữ lại không khớp; dựng lại bản đồ trước khi kiểm")
            kind = "heldout_only"
            tracker.guess = tuple(float(v) for v in p["relative_pose"])
            break
    if not indices or min(indices) < 0 or max(indices) >= len(t):
        raise ValueError("Không còn vòng quét độc lập dùng để kiểm định vị")
    rows = []
    for i in indices:
        scan = rec.scan(i)
        start = time.perf_counter()
        snapshot = tracker.update(scan, scan.stamp.t)
        elapsed = (time.perf_counter() - start) * 1000
        pose = snapshot.pose
        rows.append({"index": i, "t_s": scan.stamp.t, "status": snapshot.status,
                     "x_m": pose[0] if pose else None, "y_m": pose[1] if pose else None,
                     "yaw_deg": math.degrees(pose[2]) if pose else None, "matched": snapshot.matched,
                     "reacquired": snapshot.reacquired, "time_ms": elapsed, "reason": snapshot.reason})
    accepted = sum(r["x_m"] is not None for r in rows)
    first_lock = next((i for i, r in enumerate(rows) if r["x_m"] is not None), None)
    after = rows[first_lock:] if first_lock is not None else []
    report = {"kind": kind, "frame": SENSOR_FRAME, "session_ready": False,
              "ecoqos": ecoqos_state(),
              "recording": str(recording_path), "recording_sha256": recording_hash, "map": str(preview.out),
              "map_sha256": _hash(preview.out / "costmap.json"), "tested": len(rows), "accepted": accepted,
              "accepted_fraction": accepted / len(rows), "reacquisitions": sum(r["reacquired"] for r in rows),
              "initial_confirmation_scans": first_lock if first_lock is not None else len(rows),
              "tracking_after_lock_fraction": (sum(r["x_m"] is not None for r in after) / len(after)) if after else None,
              "statuses": dict(Counter(r["status"] for r in rows)),
              "p95_compute_ms": float(np.percentile([r["time_ms"] for r in rows], 95)),
              "note": "Định vị tâm LiDAR tương đối; không có chuẩn độc lập về tư thế thật. Không dùng để chạy xe."}
    image = render_map(preview.map_result)
    grid = preview.map_result.grid
    scale = max(1, int(600 / max(preview.map_result.states.shape)))
    def px(x, y):
        return int((grid.y_max-y)/grid.resolution*scale), int((grid.x_max-x)/grid.resolution*scale)
    previous = None
    for r in rows:
        if r["x_m"] is None:
            previous = None
            continue
        here = px(r["x_m"], r["y_m"])
        if previous is not None and not r["reacquired"]:
            cv2.line(image, previous, here, (30, 235, 255), 2, cv2.LINE_AA)
        cv2.circle(image, here, 3, (30, 235, 255), -1)
        previous = here
    out.mkdir(parents=True)
    with (out / "trajectory.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    ok, buf = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("Không ghi được ảnh vệt LiDAR")
    (out / "trajectory.png").write_bytes(buf.tobytes())
    atomic_write_json(out / "replay_report.json", report)
    return ReplayResult(out, report)


def main(argv=None):
    apply_ecoqos_policy("application.lidar_mapping")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--recording", type=Path, action="append", help="dựng bản đồ từ bản ghi đứng yên; có thể lặp")
    inputs.add_argument("--map", type=Path, help="mở lại preview đã lưu (dùng cùng --replay)")
    parser.add_argument("--replay", type=Path, help="bản ghi định vị offline, không mở thiết bị")
    parser.add_argument("--resolution-cm", type=int, choices=(2, 4, 5), default=4,
                        help="độ phân giải bản đồ xem thử; 2 cm chi tiết nhưng tính lâu hơn")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.map and not args.replay:
            parser.error("--map cần --replay")
        r = open_preview(args.map) if args.map else build_preview(args.recording, args.out,
                config=replace(PREVIEW_CONFIG, resolution=args.resolution_cm / 100.0))
        if args.replay:
            replay = replay_preview(r, args.replay, args.out if args.map else None)
            print(replay.out, f"{replay.report['accepted']}/{replay.report['tested']} vòng có vị trí tương đối")
            return 0 if (replay.report["accepted"] >= 3 and replay.report["accepted_fraction"] >= 0.5 and
                         (replay.report["tracking_after_lock_fraction"] or 0) >= 0.8) else 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"Không dựng được: {exc}")
        return 2
    print(r.out, "Bản đồ xem thử" if r.map_result.ok else "Không ghép được", "lặp lại đạt" if r.report["repeatable"] else "chưa đạt")
    return 0 if r.map_result.ok and r.report["repeatable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
