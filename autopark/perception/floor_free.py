"""Tìm vùng trống bằng camera KHÔNG cần huấn luyện (thay mạng học sâu và WoodScape, 04/12/2026).

Đầu ra giống hệt mạng cũ: P(không trống) cho từng điểm ảnh, nên mọi bước sau giữ nguyên (`fusion.camera_ai`: chặn khi
hiệu chuẩn chưa đạt, chiếu xuống sàn bằng `bev.build_bev`, đặt lên bản đồ, lọc 2/3 lô, camera chỉ THÊM vật cản).

Hai cách, ghép bằng "lấy giá trị lớn hơn" (một trong hai báo không trống là đủ):

1. **Màu sàn (cách chính).** Dải sàn sát quanh thân xe (`seed_near_m`..`seed_far_m` tính từ hộp thân xe) gần như chắc
   chắn là sàn. Mỗi camera giữ một mẫu màu sàn riêng (camera khác nhau cân màu khác nhau): biểu đồ tần suất 2 chiều của
   sắc độ (a, b của không gian Lab) và biểu đồ 1 chiều của độ sáng L, làm mịn để chịu được nhiễu. Điểm ảnh có màu hiếm
   gặp trong mẫu → không trống. Lô đầu tiên có đủ điểm mồi thì HỌC (giả định quanh xe đang trống, như lúc kiểm tra trước
   khi chạy); sau đó mẫu chỉ được cập nhật chậm bằng các điểm mồi ĐÃ khớp mẫu, và chỉ khi phần lớn dải mồi khớp (nếu
   không, dải mồi đang có vật lạ: không học). `relearn()` xóa mẫu để học lại (nút "Học lại màu sàn").
   Hạn chế: vật cùng màu sàn thì không thấy; vạch kẻ màu khác sàn bị coi là vật cản trừ khi lúc học có vạch trong dải mồi.

2. **Thị sai khi xe chạy (bắt vật cùng màu sàn).** Mỗi điểm ảnh nhìn xuống sàn ứng với một điểm sàn (nhờ nội tham +
   ngoại tham). Biết xe đã đi bao xa giữa hai khung (tư thế từ `pose_provider`), ta tính điểm sàn đó nằm ở đâu trong
   khung TRƯỚC rồi lấy độ sáng ở đó. Mặt sàn và mọi thứ nằm phẳng trên sàn thì trùng; vật nhô lên thì lệch, vì phép
   chiếu chỉ đúng cho mặt sàn. Chênh lệch độ sáng lớn (sau khi trừ độ lệch phơi sáng chung) → không trống.
   Camera qua Pi (04/12/2026): tư thế lấy theo dấu giờ chụp của từng khung (`pose_at`, odometry LiDAR nội suy), không
   theo lúc chấm, vì ảnh tới qua Wi-Fi trễ và không đều.
   Mỗi khung được so với khung GẦN NHẤT mà xe đã đi ít nhất `min_motion_m` (hay quay `min_turn_deg`), chưa quá
   `max_motion_m`/`max_gap_s` (thị sai tỉ lệ với quãng đi, nên khung liền trước là quá gần). Xe đứng yên thì cách này
   không có bằng chứng (P = 0, không phải "trống").
   Hạn chế (đo trên ảnh tổng hợp 04/12/2026, camera ảo cao 12–15 cm):
   - Điểm ở độ cao h lệch m·h/(H−h) trên sàn khi xe đi m (H: độ cao camera). Vật thấp so với camera và vân mịn/mờ thì
     chênh độ sáng nhỏ: hộp 10 cm cùng màu, cùng vân 20 cm với sàn, xe đi 10 cm, chỉ 3–8 % điểm ảnh của hộp vượt
     ngưỡng. Cạnh sắc, chữ in, bóng đổ ở mặt đứng của vật thật làm tín hiệu mạnh hơn: phải đo trên sa bàn.
   - Camera nhìn thẳng theo hướng xe chạy (camera trước khi tiến, camera sau khi lùi) thấy vật ở giữa ảnh chỉ TO DẦN
     chứ không trượt ngang: thị sai ở đó nhỏ nhất. Camera hông và vật lệch sang bên thì thấy rõ hơn.
   - Phần vật thấy được bằng thị sai là phần NHÔ CAO; chân vật (h ≈ 0) không lệch. Chiếu xuống sàn, phần cao rơi XA
     hơn chân vật thật, nên vật cản từ riêng cách 2 có thể bị đặt lùi ra xa. Vì vậy cách 2 chỉ là lớp bắt thêm; LiDAR
     và cảm biến khoảng cách vẫn là nguồn chính.
   - Sai số tư thế làm sàn có vân bị báo nhầm (lọc 2/3 lô và ngưỡng chênh lệch giảm việc này).

Mọi ngưỡng là ĐỀ XUẤT – CHỜ CHỐT, chưa đo trên sa bàn. Mức bằng chứng: chỉ kiểm bằng ảnh tổng hợp dựng từ camera ảo
(tests/test_floor_free.py); CHƯA THỬ trên camera thật.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
import threading
import time
from typing import Callable

import cv2
import numpy as np

METHOD_NAME = "floor_free"
METHOD_LABEL = "màu sàn + thị sai (không huấn luyện)"
HISTORY_FRAMES = 60      # khung xám nhớ cho mỗi camera để chọn khung đem so (≈ 2 s ở 30 khung/s)
P_UNSURE = 0.35          # chưa có mẫu màu sàn: không trống cũng không chắc → ô UNKNOWN (không bao giờ thành FREE)


@dataclass(frozen=True)
class FloorParams:
    """Tham số (ĐỀ XUẤT – CHỜ CHỐT). Khoảng cách tính bằng mét, độ sáng theo thang 0–255."""
    work_width: int = 320              # xử lý ở bề rộng này (giữ tỉ lệ khung)
    max_range_m: float = 1.5           # chỉ xét điểm sàn trong tầm này tính từ camera (xa hơn một pixel phủ quá rộng)
    blur_px: int = 5                   # làm mờ trước khi xét màu, để vân nhỏ của sàn không thành "màu lạ"
    # ---- cách 1: màu sàn
    seed_near_m: float = 0.03          # dải mồi: cách hộp thân xe từ ...
    seed_far_m: float = 0.18           # ... tới
    min_seed_pixels: int = 150         # ít hơn thì không học/không cập nhật
    ab_bins: int = 32                  # số ô của biểu đồ sắc độ mỗi trục
    l_bins: int = 16                   # số ô của biểu đồ độ sáng
    smooth_bins: float = 1.0           # độ làm mịn biểu đồ (đơn vị: ô)
    score_lo: float = 0.02             # điểm khớp (so với ô đông nhất) ≤ thế → chắc chắn không trống
    score_hi: float = 0.08             # ≥ thế → chắc chắn là sàn
    learn_rate: float = 0.05           # tốc độ cập nhật mẫu sau lần học đầu
    min_seed_agree: float = 0.6        # tỉ lệ điểm mồi phải khớp mẫu thì mới cập nhật
    # ---- cách 2: thị sai
    min_motion_m: float = 0.06         # xe phải đi ít nhất chừng này giữa hai khung đem so ...
    min_turn_deg: float = 2.0          # ... hoặc quay chừng này
    max_motion_m: float = 0.30         # khung cách xa hơn thì vùng chồng quá ít: không dùng
    max_gap_s: float = 2.0             # khung cũ hơn thế bị bỏ (tư thế trôi, ánh sáng đổi)
    diff_lo: float = 10.0              # chênh độ sáng trung bình (cửa sổ `diff_window`) ≤ thế → khớp sàn
    diff_hi: float = 25.0              # ≥ thế → chắc chắn nhô lên
    diff_window: int = 7
    gray_blur_px: int = 5


@dataclass
class FloorTiming:
    """Cùng các trường với `perception.live.InferTiming` mà `rig.core.AIWorker` đọc."""
    batch: int
    pre_ms: float = 0.0
    model_ms: float = 0.0
    post_ms: float = 0.0
    total_ms: float = 0.0


# ---- hình học từng camera -------------------------------------------------------------------------------------------
@dataclass(frozen=True, eq=False)
class CameraGeometry:
    """Phần chỉ phụ thuộc hiệu chuẩn, cỡ ảnh làm việc và hộp thân xe: tính một lần cho mỗi camera."""
    work_size: tuple                   # (rộng, cao) ảnh làm việc
    scale: float                       # pixel làm việc / pixel đã hiệu chuẩn
    ground_xy: np.ndarray              # (H, W, 2) điểm sàn hệ xe của tâm từng pixel làm việc (NaN nếu không chạm sàn)
    ground_ok: np.ndarray              # (H, W) bool: chạm sàn trong tầm, trong ROI
    seed: np.ndarray                   # (H, W) bool: dải mồi sát thân xe


def _box_distance(x: np.ndarray, y: np.ndarray, ego) -> np.ndarray:
    dx = np.maximum(np.maximum(ego.x_min - x, x - ego.x_max), 0.0)
    dy = np.maximum(np.maximum(ego.y_min - y, y - ego.y_max), 0.0)
    return np.hypot(dx, dy)


def work_size_for(width: int, height: int, params: FloorParams) -> tuple[int, int]:
    w = min(int(params.work_width), int(width))
    return w, max(1, int(round(height * w / width)))


def camera_geometry(camera, ego, params: FloorParams) -> CameraGeometry:
    """`camera`: `bev.BevCamera` (hiệu chuẩn + ROI). `ego`: `bev.EgoBox` hệ xe hay None (không có dải mồi)."""
    calib = camera.calibration
    intr = calib.intrinsics
    w, h = work_size_for(intr.width, intr.height, params)
    scale = w / intr.width
    uu, vv = np.meshgrid((np.arange(w) + 0.5) / scale - 0.5, (np.arange(h) + 0.5) / scale - 0.5)
    xy, ok = calib.pixel_to_ground(uu.ravel(), vv.ravel(), max_range=params.max_range_m)
    xy = xy.reshape(h, w, 2)
    ok = ok.reshape(h, w) & np.isfinite(xy).all(axis=2)
    if camera.roi is not None:
        roi = cv2.resize((np.asarray(camera.roi) > 0).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
        ok &= roi
    xy = np.where(ok[..., None], xy, np.nan)
    seed = np.zeros((h, w), bool)
    if ego is not None:
        with np.errstate(invalid="ignore"):
            d = _box_distance(xy[..., 0], xy[..., 1], ego)
            seed = ok & (d >= params.seed_near_m) & (d <= params.seed_far_m)
    for a in (xy, ok, seed):
        a.flags.writeable = False
    return CameraGeometry((w, h), scale, xy, ok, seed)


# ---- cách 1: mẫu màu sàn ----------------------------------------------------------------------------------------------
class FloorColorModel:
    """Mẫu màu sàn của MỘT camera: biểu đồ sắc độ (a, b) và độ sáng L, chuẩn hóa theo ô đông nhất."""

    def __init__(self, params: FloorParams):
        self.p = params
        self.hist_ab: np.ndarray | None = None
        self.hist_l: np.ndarray | None = None
        self.samples = 0

    @property
    def learned(self) -> bool:
        return self.hist_ab is not None

    def _bins(self, lab: np.ndarray):
        a = (lab[..., 1].astype(np.int32) * self.p.ab_bins) >> 8
        b = (lab[..., 2].astype(np.int32) * self.p.ab_bins) >> 8
        l_ = (lab[..., 0].astype(np.int32) * self.p.l_bins) >> 8
        return a, b, l_

    def _histograms(self, lab_pixels: np.ndarray):
        a, b, l_ = self._bins(lab_pixels)
        nb, nl = self.p.ab_bins, self.p.l_bins
        hab = np.bincount(a * nb + b, minlength=nb * nb).astype(np.float32).reshape(nb, nb)
        hl = np.bincount(l_, minlength=nl).astype(np.float32)
        s = float(self.p.smooth_bins)
        if s > 0:
            hab = cv2.GaussianBlur(hab, (0, 0), s, borderType=cv2.BORDER_CONSTANT)
            hl = cv2.GaussianBlur(hl.reshape(1, -1), (0, 0), s, borderType=cv2.BORDER_CONSTANT).ravel()
        return hab / max(float(hab.max()), 1e-9), hl / max(float(hl.max()), 1e-9)

    def learn(self, lab_pixels: np.ndarray, rate: float | None = None) -> None:
        """`lab_pixels`: (N, 3) uint8 Lab. `rate` None = học mới (thay hẳn), không thì trộn với tỉ lệ đó."""
        hab, hl = self._histograms(lab_pixels)
        if rate is None or not self.learned:
            self.hist_ab, self.hist_l = hab, hl
        else:
            self.hist_ab = (1 - rate) * self.hist_ab + rate * hab
            self.hist_l = (1 - rate) * self.hist_l + rate * hl
            self.hist_ab /= max(float(self.hist_ab.max()), 1e-9)
            self.hist_l /= max(float(self.hist_l.max()), 1e-9)
        self.samples += len(lab_pixels)

    def score(self, lab: np.ndarray) -> np.ndarray:
        """Điểm khớp sàn 0..1 của từng điểm ảnh (min của khớp sắc độ và khớp độ sáng)."""
        a, b, l_ = self._bins(lab)
        return np.minimum(self.hist_ab[a, b], self.hist_l[l_]).astype(np.float32)

    def prob_blocked(self, lab: np.ndarray) -> np.ndarray:
        if not self.learned:
            return np.full(lab.shape[:2], P_UNSURE, np.float32)
        lo, hi = self.p.score_lo, self.p.score_hi
        return np.clip((hi - self.score(lab)) / (hi - lo), 0.0, 1.0).astype(np.float32)


# ---- cách 2: thị sai --------------------------------------------------------------------------------------------------
def warp_previous(prev: np.ndarray, geometry: CameraGeometry, calib, pose_prev, pose_now) -> tuple[np.ndarray, np.ndarray]:
    """Ảnh xám khung TRƯỚC kéo về khung hiện tại theo giả định "mọi thứ nằm trên mặt sàn". Trả (ảnh, mặt nạ hợp lệ).

    Điểm sàn của pixel hiện tại (hệ xe lúc này) → hệ bản đồ theo `pose_now` → hệ xe lúc trước theo `pose_prev` → pixel
    của khung trước (nội tham + ngoại tham) → lấy mẫu song tuyến."""
    h, w = geometry.ground_ok.shape
    xy = geometry.ground_xy.reshape(-1, 2)
    ok = geometry.ground_ok.ravel()
    c1, s1 = math.cos(pose_now.yaw), math.sin(pose_now.yaw)
    wx = pose_now.x + c1 * xy[:, 0] - s1 * xy[:, 1]
    wy = pose_now.y + s1 * xy[:, 0] + c1 * xy[:, 1]
    c0, s0 = math.cos(pose_prev.yaw), math.sin(pose_prev.yaw)
    dx, dy = wx - pose_prev.x, wy - pose_prev.y
    old = np.column_stack([c0 * dx + s0 * dy, -s0 * dx + c0 * dy])
    u = np.full(len(xy), -1.0)
    v = np.full(len(xy), -1.0)
    valid = np.zeros(len(xy), bool)
    if ok.any():
        pu, pv, pok = calib.ground_to_pixel(np.nan_to_num(old[ok]))
        u[ok] = (pu + 0.5) * geometry.scale - 0.5
        v[ok] = (pv + 0.5) * geometry.scale - 0.5
        valid[ok] = pok
        # pixel của khung trước cũng phải nhìn xuống sàn, trong ROI (không lấy mẫu trên thân xe hay ngoài vùng dùng được)
        ri = np.clip(np.rint(v), 0, h - 1).astype(np.int64)
        ci = np.clip(np.rint(u), 0, w - 1).astype(np.int64)
        valid &= (u >= 0) & (u <= w - 1) & (v >= 0) & (v <= h - 1) & geometry.ground_ok[ri, ci]
    map_x = u.reshape(h, w).astype(np.float32)
    map_y = v.reshape(h, w).astype(np.float32)
    warped = cv2.remap(prev, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return warped, valid.reshape(h, w)


def parallax_prob(gray_now: np.ndarray, warped: np.ndarray, valid: np.ndarray, params: FloorParams) -> np.ndarray:
    """P(nhô lên) từ chênh độ sáng giữa khung hiện tại và khung trước đã kéo về. Ngoài `valid` = 0 (không bằng chứng)."""
    out = np.zeros(gray_now.shape, np.float32)
    if valid.sum() < 50:
        return out
    diff = gray_now.astype(np.float32) - warped.astype(np.float32)
    diff -= float(np.median(diff[valid]))                     # bù chênh phơi sáng chung giữa hai khung
    diff = np.where(valid, np.abs(diff), 0.0).astype(np.float32)
    k = (int(params.diff_window), int(params.diff_window))
    num = cv2.blur(diff, k)
    den = cv2.blur(valid.astype(np.float32), k)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(den > 0.5, num / np.maximum(den, 1e-6), 0.0)
    lo, hi = params.diff_lo, params.diff_hi
    out[:] = np.clip((mean - lo) / (hi - lo), 0.0, 1.0)
    out[~valid] = 0.0
    return out


# ---- bộ tìm vùng trống cắm vào luồng AI của rig -----------------------------------------------------------------------
@dataclass
class _CameraState:
    geometry: CameraGeometry | None = None
    key: tuple = ()
    model: FloorColorModel | None = None
    history: deque = field(default_factory=lambda: deque(maxlen=HISTORY_FRAMES))   # (t, pose, ảnh xám, epoch) gần đây
    status: dict = field(default_factory=dict)


class FloorFreeSegmenter:
    """Thay `perception.live.LiveSegmenter` trong `rig.core.AIWorker`: cùng `infer(images, sizes)` (không biết cổng:
    chỉ dùng cho lô làm nóng, trả P_UNSURE) và thêm `infer_ports(ports, images, sizes)` mà AIWorker gọi khi có.

    `rig_provider()` → `fusion.camera_ai.CameraRig` (camera "p<cổng>" → `bev.BevCamera`) hay None.
    `pose_provider()` → `Pose` hệ bản đồ của xe lúc này hay None (None: không chạy cách 2).
    `pose_at(t)` (04/12/2026, camera qua Pi): tư thế xe ĐÚNG LÚC CHỤP khung có dấu giờ `t`, dạng `(Pose, epoch)` hay
    None. Khi có (và AIWorker đưa dấu giờ khung), nó thay `pose_provider` và dấu giờ khung thay đồng hồ lúc chấm; hai
    khung khác `epoch` (odometry khởi động lại: hệ tọa độ khác) không bao giờ được đem so.
    `ego_provider()` → `bev.EgoBox` thân xe hệ xe hay None (None: không có dải mồi, không học màu).
    Các hàm này được gọi từ luồng AI: chỉ được đọc tham chiếu, không đụng Qt."""

    name = METHOD_LABEL
    device = "cpu"
    amp = None

    def __init__(self, rig_provider: Callable[[], object], pose_provider: Callable[[], object] | None = None,
                 ego_provider: Callable[[], object] | None = None, params: FloorParams | None = None,
                 clock: Callable[[], float] = time.perf_counter, pose_at: Callable[[float], object] | None = None):
        self.rig_provider, self.pose_provider, self.ego_provider = rig_provider, pose_provider, ego_provider
        self.pose_at = pose_at
        self.p = params or FloorParams()
        self.clock = clock
        self._states: dict[str, _CameraState] = {}
        self._lock = threading.Lock()
        self._relearn = threading.Event()

    # ---- điều khiển từ giao diện
    def relearn(self) -> None:
        """Xóa mẫu màu sàn của mọi camera; lô kế tiếp học lại từ dải mồi (quanh xe phải đang trống)."""
        self._relearn.set()

    def status(self) -> dict:
        with self._lock:
            return {name: dict(st.status) for name, st in self._states.items()}

    # ---- giao diện AIWorker
    def infer(self, images, out_size=None):
        t0 = time.perf_counter()
        out = []
        for k, img in enumerate(images):
            w, h = _size_at(out_size, k, img)
            out.append(np.full((h, w), P_UNSURE, np.float32))
        total = 1000.0 * (time.perf_counter() - t0)
        return out, FloorTiming(len(images), model_ms=total, total_ms=total)

    def infer_ports(self, ports, images, out_size=None, stamps=None):
        """`stamps`: dấu giờ chụp của từng khung (đồng hồ bàn thử), AIWorker đưa vào; dùng với `pose_at`."""
        t0 = time.perf_counter()
        if self._relearn.is_set():
            self._relearn.clear()
            with self._lock:
                for st in self._states.values():
                    st.model = None
                    st.history.clear()
        rig = self.rig_provider() if self.rig_provider is not None else None
        cameras = getattr(rig, "cameras", {}) or {}
        ego = self.ego_provider() if self.ego_provider is not None else getattr(rig, "ego", None)
        per_frame = self.pose_at is not None and stamps is not None
        pose = None if per_frame else (self.pose_provider() if self.pose_provider is not None else None)
        now = self.clock()
        out = []
        for k, (port, img) in enumerate(zip(ports, images)):
            w, h = _size_at(out_size, k, img)
            camera = cameras.get(f"p{int(port)}")
            if camera is None or img is None or img.ndim != 3:
                out.append(np.full((h, w), P_UNSURE, np.float32))
                continue
            if per_frame:
                t_frame = float(stamps[k])
                pose, epoch = _pose_and_epoch(self.pose_at(t_frame))
                prob = self._one(f"p{int(port)}", camera, ego, pose, t_frame, img, epoch)
            else:
                prob = self._one(f"p{int(port)}", camera, ego, pose, now, img)
            out.append(cv2.resize(prob, (w, h), interpolation=cv2.INTER_LINEAR))
        total = 1000.0 * (time.perf_counter() - t0)
        return out, FloorTiming(len(images), model_ms=total, total_ms=total)

    # ---- một camera
    def _state(self, name: str, camera, ego) -> _CameraState:
        key = (id(camera.calibration), None if ego is None else (ego.x_min, ego.x_max, ego.y_min, ego.y_max))
        with self._lock:
            st = self._states.setdefault(name, _CameraState())
        if st.geometry is None or st.key != key:
            st.geometry, st.key = camera_geometry(camera, ego, self.p), key
            st.history.clear()
        if st.model is None:
            st.model = FloorColorModel(self.p)
        return st

    def _reference(self, st: _CameraState, pose, now: float):
        """Khung đem so: khung GẦN NHẤT mà xe đã đi ít nhất `min_motion_m` (hay quay `min_turn_deg`) so với nó, nhưng
        chưa quá `max_motion_m` và chưa cũ quá `max_gap_s`. Thị sai tỉ lệ với quãng xe đi, nên so với khung cách xa
        hơn khung liền trước. Trả (t, tư thế, ảnh, quãng đi) hay một câu nói vì sao chưa so được."""
        while st.history and now - st.history[0][0] > self.p.max_gap_s:
            st.history.popleft()
        if not st.history:
            return "chưa có khung mốc"
        best_moved = 0.0
        for t, ref_pose, gray, _epoch in reversed(st.history):
            moved = math.hypot(pose.x - ref_pose.x, pose.y - ref_pose.y)
            turned = abs(math.degrees(math.remainder(pose.yaw - ref_pose.yaw, 2 * math.pi)))
            if moved > self.p.max_motion_m:
                break
            best_moved = max(best_moved, moved)
            if moved >= self.p.min_motion_m or turned >= self.p.min_turn_deg:
                return t, ref_pose, gray, moved
        return f"xe mới đi {100 * best_moved:.1f} cm so với khung cũ nhất còn dùng được: chờ thêm"

    def _one(self, name: str, camera, ego, pose, now: float, img: np.ndarray, epoch=None) -> np.ndarray:
        st = self._state(name, camera, ego)
        geo = st.geometry
        intr = camera.calibration.intrinsics
        if (img.shape[1], img.shape[0]) != (intr.width, intr.height):
            # cỡ khung khác hiệu chuẩn: nguồn vật cản sẽ từ chối lô; ở đây chỉ không làm gì sai
            return np.full(geo.ground_ok.shape, P_UNSURE, np.float32)
        small = cv2.resize(img, geo.work_size, interpolation=cv2.INTER_AREA)
        b = int(self.p.blur_px) | 1
        lab = cv2.cvtColor(cv2.GaussianBlur(small, (b, b), 0), cv2.COLOR_BGR2Lab)
        status = {"learned": st.model.learned}

        # cách 1
        seed_lab = lab[geo.seed]
        if not st.model.learned:
            if len(seed_lab) >= self.p.min_seed_pixels:
                st.model.learn(seed_lab)
                status["note"] = f"học màu sàn từ {len(seed_lab)} điểm mồi"
            else:
                status["note"] = f"dải mồi chỉ có {len(seed_lab)} điểm (< {self.p.min_seed_pixels}): chưa học"
        p_color = st.model.prob_blocked(lab)
        if st.model.learned and len(seed_lab) >= self.p.min_seed_pixels:
            agree = p_color[geo.seed] < 0.5
            frac = float(agree.mean())
            status["seed_agree"] = round(frac, 3)
            if frac >= self.p.min_seed_agree:
                st.model.learn(seed_lab[agree], self.p.learn_rate)
            else:
                status["note"] = f"dải mồi chỉ khớp {frac:.0%}: có thể có vật sát xe, không cập nhật mẫu"
        status["learned"] = st.model.learned

        # cách 2
        g = int(self.p.gray_blur_px) | 1
        gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (g, g), 0)
        p_par = None
        if pose is None:
            status["parallax"] = "không có tư thế xe"
            st.history.clear()
        else:
            if st.history and (st.history[-1][3] != epoch or now < st.history[-1][0]):
                st.history.clear()              # odometry khởi động lại (hệ khác), hay dấu giờ đi lùi: bỏ khung mốc cũ
            ref = self._reference(st, pose, now)
            if isinstance(ref, str):
                status["parallax"] = ref
            else:
                _, ref_pose, ref_gray, moved = ref
                warped, valid = warp_previous(ref_gray, geo, camera.calibration, ref_pose, pose)
                p_par = parallax_prob(gray, warped, valid & geo.ground_ok, self.p)
                status["parallax"] = f"so với khung cách {100 * moved:.1f} cm"
            st.history.append((now, pose, gray, epoch))
        prob = p_color if p_par is None else np.maximum(p_color, p_par)
        prob = np.where(geo.ground_ok, prob, P_UNSURE).astype(np.float32)
        with self._lock:
            st.status = status
        return prob


def _pose_and_epoch(value):
    """Kết quả của `pose_at`: (Pose, epoch), Pose (epoch None) hay None."""
    if value is None:
        return None, None
    if isinstance(value, tuple) and len(value) == 2 and not isinstance(value[0], (int, float)):
        return value[0], value[1]
    return value, None


def _size_at(out_size, k: int, img) -> tuple[int, int]:
    if out_size is None:
        return int(img.shape[1]), int(img.shape[0])
    size = out_size[k] if isinstance(out_size, list) else out_size
    return int(size[0]), int(size[1])
