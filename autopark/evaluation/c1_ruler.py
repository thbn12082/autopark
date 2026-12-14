"""Chấm DV-1 bằng thước trên sàn nhìn từ camera sau, không kết nối xe.

Dùng ảnh và nội/ngoại tham đã đo để tính tư thế tham chiếu trước khi mở
bản ghi C1. Đầu vào gồm vạch in đã đọc trên ảnh và cửa sổ xe đứng yên.
Không dùng mốc đích yêu cầu hay tư thế LiDAR để chỉnh mốc thước.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from autopark.application.fsd_localization import build_fsd_source
from autopark.application.lidar_real_parking import build_real_map
from autopark.domain.types import Pose
from autopark.evaluation.c1_static import StaticMark, static_errors
from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.lidar.recording import ScanRecorder, read_recording
from autopark.perception.bev import load_rig
from autopark.storage.scenario_store import load_vehicle_config

ROOT = Path(__file__).resolve().parents[2]
MEASURED_RIG = ROOT / "configs/rig/camera_rig_extrinsics_v1.json"


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rear_camera(rig=MEASURED_RIG):
    """Ảnh dải thước trích từ cổng 2, khung gốc 1280 × 720."""
    cameras, _, _ = load_rig(extrinsics_path=rig, sizes={2: (1280, 720)})
    camera = cameras["p2"]
    if (camera.direction != "rear" or not camera.extrinsics_measured or
            not camera.acceptance_all_pass or camera.synthetic):
        raise ValueError("Cần nội và ngoại tham đã đo của camera sau")
    return camera


def _centerline(img):
    """Khớp riêng hai mép thước, loại các nét số in bị nhận nhầm là mép."""
    if img.shape != (434, 390, 3):
        raise ValueError("Sai vùng cắt ảnh thước")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(float)
    smooth = cv2.GaussianBlur(gray, (5, 19), 1.3, sigmaY=5)
    gradients = smooth[:, 4:] - smooth[:, :-4]
    points = []
    for row in range(12, 419, 4):
        g = gradients[row]
        width = 34 + row * .117
        best = None
        for left in np.flatnonzero(g > 10):
            start = int(left + .74 * width)
            end = int(left + 1.26 * width)
            if start >= len(g):
                continue
            right = start + np.argmin(g[start:end])
            if g[right] > -5:
                continue
            strength = g[left] - g[right] - 1.5 * abs(right - left - width)
            if best is None or strength > best[0]:
                best = (strength, left + 2, right + 2)
        if best is not None:
            points.append((row, *best[1:]))
    pts = np.array(points)
    good = np.ones(len(pts), dtype=bool)
    for _ in range(3):
        if good.sum() < 50 or np.ptp(pts[good, 0]) < 300:
            raise ValueError("Không thấy đủ hai mép thước")
        edges = [np.polyfit(pts[good, 0], pts[good, k], 2) for k in (1, 2)]
        err = np.maximum(*[abs(np.polyval(p, pts[:, 0]) - pts[:, k])
                           for p, k in zip(edges, (1, 2))])
        good = err <= max(3, 2.5 * float(np.median(err)))
    return np.mean(edges, axis=0)


def read_mark(img, ticks, calibration):
    """Tính tư thế tâm trục sau theo vạch in. Số thước tăng khi lùi.

    Hai hàng biên của ô số cách nhau 1 cm, trên dải đã lật 180°.
    Phép chiếu luôn dùng pixel gốc trước khi cắt. Cùng một quy ước
    gán mép trái của ô số cho mọi lần dừng nên hằng số triệt tiêu.
    """
    number, u, v = ticks
    if not 0 <= u <= 133 <= v < 434 or v <= u or not math.isfinite(number):
        raise ValueError("Cần hai vạch kề bao quanh hàng đọc")
    line = _centerline(img)
    def ground(rows):
        y = np.asarray(rows, dtype=float)
        xy, ok = calibration.pixel_to_ground(np.polyval(line, y) + 445, y + 285)
        if not np.all(ok) or not np.isfinite(xy).all():
            raise ValueError("Tia nằm ngoài vùng chiếu xuống sàn")
        return xy
    xy = ground(np.arange(28, 414))
    yaw = math.atan(float(np.polyfit(-xy[:, 0], xy[:, 1], 1)[0]))
    lo, p, hi = ground([433-u, 300, 433-v])
    gap = float(np.linalg.norm(hi-lo))
    if not .008 <= gap <= .012:
        raise ValueError("Độ dài vạch kiểm không khớp 1 cm")
    along = .01 * (number + float(np.linalg.norm(p-lo)) / gap)
    c, s = math.cos(yaw), math.sin(yaw)
    x, y = p
    return Pose(float(-x*c+y*s-along), float(-x*s-y*c), yaw), gap


def relative(origin, pose):
    return Pose(*origin.to_body(pose.x, pose.y), origin.heading_error_to(pose))


def optical_reference(camera, folders, series):
    ref = []
    for mark in series:
        low, high = mark["images"]
        files = [f for f in folders if low <= int(f.stem) <= high]
        if len(files) < 2:
            raise ValueError("Thiếu ảnh lặp tại mốc")
        frames = [cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), 1) for f in files]
        if any(f is None for f in frames):
            raise ValueError("Không đọc được ảnh thước")
        pose, gap = read_mark(np.median(frames, axis=0).astype(np.uint8), mark["ticks"], camera.calibration)
        repeats = [read_mark(img, mark["ticks"], camera.calibration)[0] for img in frames]
        repeat_mm = 1000 * max(pose.distance_to(v) for v in repeats)
        repeat_deg = math.degrees(max(abs(pose.heading_error_to(v)) for v in repeats))
        if repeat_mm > 6.67 or repeat_deg > 1/3:
            raise ValueError("Ảnh thước biến động quá lớn trong một lần dừng")
        ref.append((pose, dict(image_count=len(files), tick_mm=gap*1000, repeat_mm=repeat_mm,
                               repeat_deg=repeat_deg,
                               images_sha256=hashlib.sha256("".join(map(_digest, files)).encode()).hexdigest())))
    return [(relative(ref[0][0], pose), info) for pose, info in ref]


def _series(r, series, reference, config, cfg, scratch):
    """Không tái sử dụng vòng dựng bản đồ để chấm. Không đưa mốc thước vào bộ định vị."""
    start, last = series[0]["scans"]
    end = min(start + 44, last - 10)
    if end-start < 30:
        raise ValueError("Thiếu vòng dựng bản đồ riêng")
    with ScanRecorder(scratch, {"source_id": "pi_lidar", "mirror": False}) as rec:
        for i in range(start, end+1):
            rec.add(r.scan(i, source_id="pi_lidar"), r.beams(i)[2])
    x, y, yaw = config.mount.as_tuple()
    real = build_real_map([scratch], mount=((x, y), yaw))
    src = build_fsd_source(real, cfg, config, mirror=False, threaded=False)
    decisions, poses = Counter(), {}
    try:
        for i in range(end+1, series[-1]["scans"][1]+1):
            a, b, _ = r.beams(i)
            step = src.estimator.process(a, b, float(r.t[i]))
            decisions[step.decision] += 1
            if step.decision == "OK":
                if step.vehicle is None:
                    raise ValueError("Vòng báo OK nhưng thiếu tư thế")
                poses[i] = relative(real.start, step.vehicle)
    finally:
        src.close()
    marks, details = [], []
    for point, (expected, quality) in zip(series, reference, strict=True):
        a, b = point["scans"]
        samples = tuple(v for i, v in poses.items() if a <= i <= b)
        if len(samples) < 5:
            raise ValueError("Không đủ vòng định vị tại mốc")
        marks.append(StaticMark(expected, samples))
        details.append(dict(**quality, reference=expected.to_dict(), accepted=len(samples),
                            frames=[max(a,end+1),b], measured_median=np.median(
                                [[v.x, v.y, math.degrees(v.yaw)] for v in samples], axis=0).tolist()))
    return dict(map_frames=[start,end], decisions=dict(decisions), details=details, score=static_errors(marks))


def evaluate(manifest):
    camera = rear_camera()
    cfg = load_vehicle_config(ROOT / "configs/vehicle_measured.json")
    config = load_lidar_pose_config()
    path = ROOT / manifest["recording"]
    if _digest(path) != manifest["sha256"]:
        raise ValueError("Bản ghi đã thay đổi")
    series = manifest["series"]
    if len(series) != 2 or any(len(s) != 6 for s in series):
        raise ValueError("Cần hai lượt, mỗi lượt sáu mốc")
    prev = -1
    for s in series:
        for m in s:
            a, b = m["scans"]
            lo, hi = m["images"]
            if not prev < a <= lo-1 <= hi-1 <= b:
                raise ValueError("Vòng quét trùng hoặc ảnh ngoài cửa sổ đứng yên")
            prev = b
    files = sorted(path.with_name(path.stem + "_ruler").glob("*.jpg"))
    refs = [optical_reference(camera, files, s) for s in series]
    r = read_recording(path)
    if r.meta.get("source_id") != "pi_lidar" or r.meta.get("mirror") is not False or prev >= len(r):
        raise ValueError("Sai nguồn quét, chiều góc hoặc số vòng")
    with TemporaryDirectory() as tmp:
        results = [_series(r,s,ref,config,cfg,Path(tmp)/f"map{i}.npz")
                   for i,(s,ref) in enumerate(zip(series,refs))]
    return dict(recording_sha256=manifest["sha256"], mount_yaw_deg=config.mount.yaw_deg,
                camera_height_m=camera.calibration.extrinsics.translation[2],
                rig_sha256=_digest(MEASURED_RIG), intrinsics_sha256=_digest(Path(camera.intrinsics_source)),
                series=results, within_limits=all(s["score"]["within_limits"] for s in results))
