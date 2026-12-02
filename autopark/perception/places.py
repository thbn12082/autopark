r"""Thư viện địa điểm cho tab FSD beta (thêm 30/11/2026): mỗi địa điểm = bản đồ LiDAR + cảnh 3DGS dựng sẵn.

```
runs/dia_diem/<tên>/
├── place.json ......... tên, tệp, phép khớp cảnh 3D → hệ bản đồ
├── costmap.json ....... bản đồ lưới LiDAR (lidar.map_builder hoặc lidar.occupancy)
└── scene.ply .......... cảnh 3D Gaussian Splatting (huấn luyện trên server, docs/FSD_BETA.md)
```

Nhận địa điểm: `PlaceTracker.step` thử định vị vòng quét hiện tại trên từng bản đồ (tìm toàn cục, `lidar.localize`).
Bản đồ nào cho kết quả OK thì khóa vào nó, rồi bám từng vòng trong cửa sổ nhỏ quanh tư thế đoán trước bằng odometry.
Mất khớp `lose_after` vòng liền thì quay lại tìm.

    .venv\Scripts\python.exe -X utf8 -m autopark.perception.places list
    .venv\Scripts\python.exe -X utf8 -m autopark.perception.places them --ten sa_ban --ban-do runs\lidar_maps\<ngay>_<ten> --canh scene.ply --cap-diem cap_diem.csv

`--cap-diem`: CSV có cột `x3d,y3d,z3d,x,y,z`: ít nhất 3 điểm không thẳng hàng, tọa độ trong cảnh 3D và trong hệ bản đồ
(m). Không có thì dùng `--khop-don-vi` (cảnh 3D đã ở sẵn hệ bản đồ, ví dụ huấn luyện bằng tư thế từ LiDAR).
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import shutil
import sys

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLACES_DIR = PROJECT_ROOT / "runs" / "dia_diem"
DEFAULT_MAX_SPLATS = 1_000_000
TRACK_WINDOW = (0.25, 0.25, math.radians(15.0))

SEARCHING, TRACKING = "searching", "tracking"


@dataclass(frozen=True)
class Place:
    name: str
    root: Path
    map_path: Path
    splat_path: Path
    scale: float = 1.0
    rotation: tuple = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    translation: tuple = (0.0, 0.0, 0.0)
    max_splats: int = DEFAULT_MAX_SPLATS

    def load_cloud(self):
        """Cảnh 3D đã đưa về hệ bản đồ và giới hạn số Gaussian (chạy ở luồng nền: đọc tệp lớn)."""
        from autopark.perception.gaussian_splat import load_ply
        cloud = load_ply(self.splat_path).limited(self.max_splats)
        return cloud.transformed(self.scale, self.rotation, self.translation)


def load_place(folder) -> Place:
    folder = Path(folder)
    data = json.loads((folder / "place.json").read_text(encoding="utf-8"))
    fit = data.get("khop", {})
    place = Place(name=str(data.get("ten", folder.name)), root=folder,
                  map_path=folder / data.get("ban_do", "costmap.json"), splat_path=folder / data.get("canh_3d", "scene.ply"),
                  scale=float(fit.get("ti_le", 1.0)),
                  rotation=tuple(tuple(float(v) for v in row) for row in fit.get("quay", np.eye(3).tolist())),
                  translation=tuple(float(v) for v in fit.get("dich", (0.0, 0.0, 0.0))),
                  max_splats=int(data.get("toi_da_gaussian", DEFAULT_MAX_SPLATS)))
    for path in (place.map_path, place.splat_path):
        if not path.exists():
            raise FileNotFoundError(f"địa điểm {place.name}: thiếu {path.name}")
    return place


def load_library(root=PLACES_DIR) -> tuple[list[Place], list[str]]:
    """(địa điểm đọc được, lỗi của các thư mục hỏng)."""
    root = Path(root)
    places, problems = [], []
    if not root.is_dir():
        return places, problems
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        if not (folder / "place.json").exists():
            continue
        try:
            places.append(load_place(folder))
        except Exception as exc:  # noqa: BLE001 - một địa điểm hỏng không làm mất các địa điểm khác
            problems.append(f"{folder.name}: {exc}")
    return places, problems


def similarity_from_pairs(source, target) -> tuple[float, np.ndarray, np.ndarray, float]:
    """Phép đồng dạng (tỉ lệ s, quay R, dịch t) đưa `source` (N, 3) về `target` (N, 3) theo bình phương nhỏ nhất
    (Umeyama 1991). Trả (s, R, t, sai số RMS m). Cần ≥ 3 điểm không thẳng hàng."""
    src = np.asarray(source, np.float64).reshape(-1, 3)
    dst = np.asarray(target, np.float64).reshape(-1, 3)
    if len(src) != len(dst) or len(src) < 3:
        raise ValueError("cần ít nhất 3 cặp điểm")
    mu_s, mu_d = src.mean(axis=0), dst.mean(axis=0)
    xs, xd = src - mu_s, dst - mu_d
    var_s = (xs ** 2).sum() / len(src)
    if var_s < 1e-12:
        raise ValueError("các điểm trong cảnh 3D trùng nhau")
    u, d, vt = np.linalg.svd(xd.T @ xs / len(src))
    if d[1] < 1e-9 * max(d[0], 1e-12):
        raise ValueError("các điểm gần như thẳng hàng: không xác định được phép quay")
    sign = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[2, 2] = -1.0
    rotation = u @ sign @ vt
    scale = float(np.trace(np.diag(d) @ sign) / var_s)
    translation = mu_d - scale * rotation @ mu_s
    residual = dst - (scale * src @ rotation.T + translation)
    return scale, rotation, translation, float(np.sqrt((residual ** 2).sum(axis=1).mean()))


def compose(a, b) -> np.ndarray:
    c, s = math.cos(a[2]), math.sin(a[2])
    return np.array([a[0] + c * b[0] - s * b[1], a[1] + s * b[0] + c * b[1], a[2] + b[2]])


def inverse(a) -> np.ndarray:
    c, s = math.cos(a[2]), math.sin(a[2])
    return np.array([-(c * a[0] + s * a[1]), -(-s * a[0] + c * a[1]), -a[2]])


@dataclass
class TrackState:
    status: str                              # SEARCHING hoặc TRACKING
    place: Place | None = None
    sensor_pose: np.ndarray | None = None    # tư thế tâm C1 trong hệ bản đồ của địa điểm
    fit: float = 0.0
    message: str = ""
    misses: int = 0
    tried: list[str] = field(default_factory=list)


class PlaceTracker:
    """Nhận địa điểm rồi bám tư thế. Gọi `step` ở luồng nền (tìm toàn cục có thể mất vài giây trên bản đồ lớn)."""

    def __init__(self, places: list[Place], *, config=None, lose_after: int = 5, map_loader=None):
        from autopark.lidar.localize import LocalizeConfig, load_map
        self.places = list(places)
        self.config = config or LocalizeConfig(levels=5)      # 5 mức: tìm toàn cục nhanh hơn
        self.lose_after = lose_after
        self._load = map_loader or (lambda place: load_map(place.map_path, self.config))
        self._maps: dict[str, object] = {}
        self._next = 0
        self.state = TrackState(SEARCHING, message="Đang nhận địa điểm")
        self._odom_at_fix = None                 # (tư thế odometry, epoch) lúc có tư thế bản đồ gần nhất

    def reset(self) -> None:
        """Bỏ khóa khi luồng LiDAR ngắt/đổi phiên. Giữ cache bản đồ; không giữ tư thế cũ."""
        self.state = TrackState(SEARCHING, message="Đang nhận địa điểm")
        self._odom_at_fix = None
        self._next = 0

    def map_for(self, place: Place):
        if place.name not in self._maps:
            self._maps[place.name] = self._load(place)
        return self._maps[place.name]

    def predicted_pose(self, odom_pose=None, epoch=None) -> np.ndarray | None:
        """Tư thế C1 trong hệ bản đồ, đoán tiếp bằng odometry từ lần khớp gần nhất (cùng epoch)."""
        state = self.state
        if state.sensor_pose is None:
            return None
        if odom_pose is None or self._odom_at_fix is None or self._odom_at_fix[1] != epoch:
            return state.sensor_pose
        delta = compose(inverse(self._odom_at_fix[0]), np.asarray(odom_pose, np.float64))
        return compose(state.sensor_pose, delta)

    def step(self, angles, ranges, odom_pose=None, epoch=None) -> TrackState:
        from autopark.lidar.localize import localize
        if not self.places:
            self.state = TrackState(SEARCHING, message="Chưa có địa điểm nào trong thư viện")
            return self.state
        if self.state.status == TRACKING:
            place = self.state.place
            guess = self.predicted_pose(odom_pose, epoch)
            result = localize(self.map_for(place), angles, ranges, tuple(guess), window=TRACK_WINDOW)
            if result.ok:
                self._fix(place, result, odom_pose, epoch)
                return self.state
            misses = self.state.misses + 1
            if misses >= self.lose_after:
                self.state = TrackState(SEARCHING, message=f"Mất khớp {place.name}: đang tìm lại")
                self._odom_at_fix = None
                return self.state
            # giữ tư thế đoán bằng odometry, chờ vòng sau
            self._odom_at_fix = (np.asarray(odom_pose, np.float64), epoch) if odom_pose is not None else None
            self.state = TrackState(TRACKING, place, guess, self.state.fit,
                                    f"{place.name}: vòng này không khớp ({misses}/{self.lose_after})", misses)
            return self.state
        place = self.places[self._next % len(self.places)]
        self._next += 1
        tried = (self.state.tried + [place.name])[-len(self.places):]
        try:
            result = localize(self.map_for(place), angles, ranges, global_search=True)
        except Exception as exc:  # noqa: BLE001 - bản đồ hỏng: báo và thử địa điểm khác
            self.state = TrackState(SEARCHING, message=f"{place.name}: lỗi bản đồ ({exc})", tried=tried)
            return self.state
        if result.ok:
            self._fix(place, result, odom_pose, epoch)
        else:
            self.state = TrackState(SEARCHING, message=f"Chưa khớp địa điểm nào (vừa thử {place.name})", tried=tried)
        return self.state

    def _fix(self, place: Place, result, odom_pose, epoch) -> None:
        self.state = TrackState(TRACKING, place, np.array([result.x, result.y, result.theta]), float(result.fit),
                                f"Đã khớp {place.name}")
        self._odom_at_fix = (np.asarray(odom_pose, np.float64), epoch) if odom_pose is not None else None


# ---------------------------------------------------------------------------------------------------------------- CLI
def read_pairs(path) -> tuple[np.ndarray, np.ndarray]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    src = np.array([[float(r["x3d"]), float(r["y3d"]), float(r["z3d"])] for r in rows])
    dst = np.array([[float(r["x"]), float(r["y"]), float(r["z"])] for r in rows])
    return src, dst


def add_place(name: str, map_dir, splat, *, pairs=None, identity: bool = False, root=PLACES_DIR,
              max_splats: int = DEFAULT_MAX_SPLATS, overwrite: bool = False) -> Path:
    if not pairs and not identity:
        raise ValueError("cần --cap-diem (khớp cảnh 3D với bản đồ) hoặc --khop-don-vi")
    map_path = Path(map_dir)
    if map_path.is_dir():
        map_path = map_path / "costmap.json"
    from autopark.lidar.localize import load_map
    load_map(map_path)                                   # kiểm bản đồ đọc và định vị được
    from autopark.perception.gaussian_splat import load_ply
    cloud = load_ply(splat)
    folder = Path(root) / name
    if folder.exists() and not overwrite:
        raise FileExistsError(f"{folder} đã có: thêm --ghi-de để thay")
    folder.mkdir(parents=True, exist_ok=True)
    fit = {"ti_le": 1.0, "quay": np.eye(3).tolist(), "dich": [0.0, 0.0, 0.0], "rms_m": 0.0, "cach": "don_vi"}
    if pairs:
        src, dst = read_pairs(pairs)
        s, r, t, rms = similarity_from_pairs(src, dst)
        fit = {"ti_le": s, "quay": r.tolist(), "dich": t.tolist(), "rms_m": rms, "cach": f"cap_diem ({len(src)} cặp)"}
    shutil.copyfile(map_path, folder / "costmap.json")
    if Path(splat).resolve() != (folder / "scene.ply").resolve():
        shutil.copyfile(splat, folder / "scene.ply")
    data = {"ten": name, "ban_do": "costmap.json", "canh_3d": "scene.ply", "khop": fit,
            "toi_da_gaussian": int(max_splats), "so_gaussian_goc": len(cloud)}
    (folder / "place.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return folder


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Thư viện địa điểm cho tab FSD beta")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="liệt kê địa điểm")
    add = sub.add_parser("them", help="thêm địa điểm")
    add.add_argument("--ten", required=True)
    add.add_argument("--ban-do", required=True, help="thư mục hoặc costmap.json")
    add.add_argument("--canh", required=True, help="tệp .ply 3DGS")
    add.add_argument("--cap-diem", help="CSV x3d,y3d,z3d,x,y,z")
    add.add_argument("--khop-don-vi", action="store_true", help="cảnh 3D đã ở hệ bản đồ")
    add.add_argument("--toi-da", type=int, default=DEFAULT_MAX_SPLATS, help="số Gaussian tối đa khi hiển thị")
    add.add_argument("--ghi-de", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "list":
        places, problems = load_library()
        print(f"Thư mục: {PLACES_DIR}")
        for place in places:
            print(f"  {place.name}: tỉ lệ {place.scale:.4f}, tối đa {place.max_splats:,} Gaussian")
        for problem in problems:
            print(f"  HỎNG {problem}")
        if not places and not problems:
            print("  (chưa có địa điểm nào)")
        return 0
    try:
        folder = add_place(args.ten, args.ban_do, args.canh, pairs=args.cap_diem, identity=args.khop_don_vi,
                           max_splats=args.toi_da, overwrite=args.ghi_de)
    except (ValueError, FileExistsError, FileNotFoundError, KeyError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        return 2
    fit = json.loads((folder / "place.json").read_text(encoding="utf-8"))["khop"]
    print(f"Đã thêm {folder} · khớp {fit['cach']} · sai số {fit['rms_m'] * 100:.1f} cm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
