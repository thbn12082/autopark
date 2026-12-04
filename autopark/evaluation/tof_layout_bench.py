"""So sánh kiểu gá VL53L1X trong mô phỏng (thêm 04/12/2026): rải vật thấp quanh đường đỗ, đếm chặn kịp và dừng nhầm.

```
4 kịch bản (decision/bench.scenarios, xe đo thật) ──► bộ lập đường danh mục ──► quỹ đạo (chia mịn 5 mm)
mỗi kịch bản: rải vật thấp (hộp 3–8 cm, LiDAR không thấy) quanh vùng thân xe quét
mỗi kiểu gá × mỗi vật: xe đi đúng theo quỹ đạo với 0,1 m/s
    ├── mỗi 5 mm (≈ 20 lần/s): mỗi VL53L1X bắn 9 tia trong chùm 27°, lấy khoảng cách gần nhất (4 cm – 1,3 m)
    │   tới thành sa bàn, vật cản của kịch bản và vật thấp
    ├── chốt dừng safety/tof_guard.tof_danger (đúng mã chạy trên xe) → có dừng thì xe trôi thêm quãng phanh
    └── chấm: vật nằm trên đường thân xe quét → CHẶN KỊP (dừng trước khi chạm) / VA; vật ngoài đường → DỪNG NHẦM / ĐÚNG
lượt không có vật thấp: dừng nhầm vì thành ô, tường sa bàn
```

Ba kiểu gá (vị trí theo configs/vehicle_measured.json, hướng là thiết kế, chưa đo):

- `cu_4`: giữa mũi, giữa đuôi, giữa hai hông nhìn ngang (configs/tof_mounts_v0.json). Hai cảm biến hông không dùng để
  dừng (nhìn vuông góc hướng chạy).
- `goc_duoi_4`: giữa mũi, giữa đuôi, hai góc đuôi chéo 35° (configs/tof_mounts_v1.json, kiểu gá đang thử).
- `sau_6`: như `goc_duoi_4`, thêm hai góc đầu chéo 35° (cần mua thêm 2 cảm biến; giao thức hiện chỉ có 4).

Giả định: xe bám đúng quỹ đạo, tốc độ không đổi, cảm biến không nhiễu; vật thấp cao hơn mép dưới chùm tia (gá 4–5 cm, ngửa
13°) nhưng thấp hơn mặt quét LiDAR 16 cm nên bộ lập đường không tránh. Đây là so sánh tương đối giữa các kiểu gá, không
phải số đo trên xe.

    .venv\\Scripts\\python.exe -X utf8 -m autopark.evaluation.tof_layout_bench --boxes 150 --out runs\\tof_layout\\<tên>

Ghi results.json, summary.md và hình so sánh vào `--out`.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import time

import numpy as np
from shapely.geometry import Polygon

from autopark.domain.types import Obstacle, Pose, Scenario, VehicleConfig, wrap_angle
from autopark.geometry.footprint import body_polygon, obstacle_polygon
from autopark.lidar.synthetic import box_segments, raycast, scenario_segments
from autopark.safety.tof_guard import (Body, TofGuardConfig, TofLayout, TofMount, expected_ranges, stopping_distance,
                                       tof_danger)

ROOT = Path(__file__).resolve().parents[2]
FOV = math.radians(27.0)
MIN_R, MAX_R = 0.04, 1.3
RAYS = 9
STEP_M = 0.005
SPEED = 0.10


def layouts(cfg: VehicleConfig, fov: float = FOV) -> dict[str, TofLayout]:
    nose, tail, half = cfg.wheelbase + cfg.front_overhang, -cfg.rear_overhang, cfg.width / 2
    mid = cfg.wheelbase / 2

    def m(i, name, x, y, yaw_deg):
        return TofMount(i, name, x, y, math.radians(yaw_deg), fov, MIN_R, MAX_R)

    front, rear = m(0, "trước", nose, 0.0, 0.0), m(1, "sau", tail, 0.0, 180.0)
    rl, rr = m(2, "góc sau trái", tail, half, 145.0), m(3, "góc sau phải", tail, -half, -145.0)
    return {
        "cu_4": TofLayout((front, rear, m(2, "trái", mid, half, 90.0), m(3, "phải", mid, -half, -90.0))),
        "goc_duoi_4": TofLayout((front, rear, rl, rr)),
        "sau_6": TofLayout((front, rear, rl, rr, m(4, "góc trước trái", nose, half, 35.0),
                            m(5, "góc trước phải", nose, -half, -35.0))),
    }


# Cấu hình so sánh: kiểu gá + tham số chốt dừng. "Quy tắc cũ" = bản 30/11–03/12/2026 (cảm biến giữa coi như xe đi
# thẳng hết quãng còn lại). "Vùng quét" = điểm đo phải rơi vào vùng thân xe sắp quét theo góc lái. "Lọc bản đồ" = bỏ qua
# số đo khớp thành đã có trên bản đồ. ROI 15° = đặt vùng đo nhỏ trên VL53L1X.
CONFIGS = {
    "cu_4": ("cu_4", 27.0, dict(axial_swept=False), False),
    "goc_duoi_4_quy_tac_cu": ("goc_duoi_4", 27.0, dict(axial_swept=False), False),
    "goc_duoi_4_vung_quet": ("goc_duoi_4", 27.0, dict(), False),
    "goc_duoi_4_loc_ban_do": ("goc_duoi_4", 27.0, dict(), True),
    "goc_duoi_4_loc_roi15": ("goc_duoi_4", 15.0, dict(), True),
    "sau_6_loc_ban_do": ("sau_6", 27.0, dict(), True),
}
LAYOUT_LABEL = {"cu_4": "Gá cũ (trước, sau, 2 hông) · quy tắc cũ",
                "goc_duoi_4_quy_tac_cu": "Gá 2 góc đuôi · quy tắc cũ (bản 03/12)",
                "goc_duoi_4_vung_quet": "Gá 2 góc đuôi · vùng quét",
                "goc_duoi_4_loc_ban_do": "Gá 2 góc đuôi · vùng quét + lọc bản đồ",
                "goc_duoi_4_loc_roi15": "Gá 2 góc đuôi · vùng quét + lọc bản đồ, chùm 15°",
                "sau_6_loc_ban_do": "6 cảm biến · vùng quét + lọc bản đồ"}


@dataclass
class PathSample:
    pose: Pose
    s: float
    direction: int
    steer: float
    seg_end_s: float


def densify(traj, step: float = STEP_M) -> list[PathSample]:
    """Chia mịn quỹ đạo theo từng đoạn cùng chiều (nội suy thẳng vị trí, nội suy góc theo đường ngắn nhất)."""
    out: list[PathSample] = []
    for a, b in traj.segments:
        pts = traj.points[a:b + 1]
        end_s = pts[-1].s
        for p, q in zip(pts[:-1], pts[1:]):
            n = max(1, int(math.ceil((q.s - p.s) / step)))
            for k in range(n):
                t = k / n
                yaw = p.pose.yaw + t * wrap_angle(q.pose.yaw - p.pose.yaw)
                pose = Pose(p.pose.x + t * (q.pose.x - p.pose.x), p.pose.y + t * (q.pose.y - p.pose.y), yaw)
                out.append(PathSample(pose, p.s + t * (q.s - p.s), p.direction, p.steer, end_s))
        last = pts[-1]
        out.append(PathSample(last.pose, last.s, last.direction, last.steer, end_s))
    return out


def tof_readings(layout: TofLayout, pose: Pose, segments: np.ndarray) -> list[float | None]:
    n = max(m.index for m in layout.mounts) + 1
    out: list[float | None] = [None] * n
    for m in layout.mounts:
        x, y = pose.to_world(m.x, m.y)
        _, r = raycast((x, y, pose.yaw + m.yaw), segments, beams=RAYS, fov_rad=m.fov, max_range_m=m.max_range,
                       min_range_m=m.min_range)
        out[m.index] = float(np.nanmin(r)) if np.isfinite(r).any() else None
    return out


@dataclass
class Episode:
    scenario: str
    layout: str
    box: dict | None
    in_path: bool
    stopped: bool
    stop_s: float | None
    contact_s: float | None
    outcome: str            # chan_kip | va | thanh_chan_truoc | dung_nham | dung
    sensor: str | None
    zone: str | None        # phần thân xe chạm vật đầu tiên (nếu vật trên đường)
    clearance_m: float | None = None   # vật ngoài đường: khoảng cách gần nhất tới thân xe dọc đường


def contact_zone(cfg: VehicleConfig, pose: Pose, poly: Polygon) -> str:
    """Vùng thân xe chạm vật: góc trước/góc sau/mũi/đuôi/hông, theo tâm phần giao trong hệ xe."""
    inter = body_polygon(cfg, pose).intersection(poly)
    c = inter.centroid if not inter.is_empty else poly.centroid
    lx, ly = _to_local(pose, c.x, c.y)
    nose, tail, half = cfg.wheelbase + cfg.front_overhang, -cfg.rear_overhang, cfg.width / 2
    end = 0.06
    side = abs(ly) > half - 0.04
    if lx > nose - end:
        return "góc đầu" if side else "mũi"
    if lx < tail + end:
        return "góc đuôi" if side else "đuôi"
    return "hông"


def _to_local(pose: Pose, x: float, y: float) -> tuple[float, float]:
    dx, dy = x - pose.x, y - pose.y
    c, s = math.cos(pose.yaw), math.sin(pose.yaw)
    return c * dx + s * dy, -s * dx + c * dy


def first_contact(cfg: VehicleConfig, path: list[PathSample], poly: Polygon) -> int | None:
    for k, p in enumerate(path):
        if body_polygon(cfg, p.pose).intersects(poly):
            return k
    return None


def first_stop(layout: TofLayout, cfg: VehicleConfig, path: list[PathSample], segments: np.ndarray,
               guard: TofGuardConfig, upto: int | None = None, known: np.ndarray | None = None
               ) -> tuple[int | None, str | None]:
    """Chỉ số điểm đầu tiên chốt dừng báo nguy (và tên cảm biến), xét tới trước `upto`. `known`: đoạn của thành/vật
    trên bản đồ để tính khoảng cách mong đợi (lọc bản đồ); None = không lọc."""
    body = Body.from_vehicle(cfg)
    for k, p in enumerate(path[:upto]):
        tof = tof_readings(layout, p.pose, segments)
        expected = expected_ranges(layout, p.pose, known) if known is not None else None
        danger = tof_danger(tof, p.direction * SPEED, p.direction * SPEED, p.seg_end_s - p.s, guard,
                            layout=layout, body=body, steers=(p.steer, p.steer), expected=expected)
        if danger is not None:
            return k, danger.name
    return None, None


def run_episode(name: str, layout_name: str, layout: TofLayout, cfg: VehicleConfig, path: list[PathSample],
                base_segments: np.ndarray, box: Obstacle | None, guard: TofGuardConfig,
                baseline_k: int | None = None, map_filter: bool = False) -> Episode:
    """`baseline_k`: điểm xe dừng vì thành khi KHÔNG có vật thấp (None: không dừng). Có vật thì xe đi tới đó là bị thành
    chặn, không chấm được cảm biến có thấy vật hay không."""
    if box is None:
        k, sensor = first_stop(layout, cfg, path, base_segments, guard, known=base_segments if map_filter else None)
        stop_s = None if k is None else round(min(path[k].s + stopping_distance(SPEED, guard), path[k].seg_end_s), 4)
        return Episode(name, layout_name, None, False, k is not None, stop_s, None,
                       "dung_nham" if k is not None else "dung", sensor, None)
    segments = np.vstack([base_segments, box_segments(box.cx, box.cy, box.width, box.height, box.yaw)])
    poly = obstacle_polygon(box)
    contact = first_contact(cfg, path, poly)
    in_path = contact is not None
    upto = min(x for x in (contact, baseline_k, len(path)) if x is not None)
    k, sensor = first_stop(layout, cfg, path, segments, guard, upto, known=base_segments if map_filter else None)
    brake = stopping_distance(SPEED, guard)
    stop_s = None if k is None else min(path[k].s + brake, path[k].seg_end_s)
    contact_s = path[contact].s if in_path else None
    zone = contact_zone(cfg, path[contact].pose, poly) if in_path else None
    wall_first = k is None and baseline_k is not None and (contact is None or baseline_k < contact)
    clearance = None
    if in_path:
        outcome = ("chan_kip" if k is not None and stop_s < contact_s - 1e-9
                   else "thanh_chan_truoc" if wall_first else "va")
    else:
        outcome = "dung_nham" if k is not None else ("thanh_chan_truoc" if wall_first else "dung")
        clearance = round(min(body_polygon(cfg, q.pose).distance(poly) for q in path[::2]), 4)
    box_d = {"cx": round(box.cx, 4), "cy": round(box.cy, 4), "w": round(box.width, 3), "h": round(box.height, 3),
             "yaw_deg": round(math.degrees(box.yaw), 1)}
    return Episode(name, layout_name, box_d, in_path, k is not None, None if stop_s is None else round(stop_s, 4),
                   None if contact_s is None else round(contact_s, 4), outcome, sensor, zone, clearance)


def sample_boxes(sc: Scenario, cfg: VehicleConfig, path: list[PathSample], n: int, rng: np.random.Generator,
                 band_m: float = 0.15) -> list[Obstacle]:
    """Hộp vuông 3–8 cm quanh vùng thân xe quét (lệch tối đa `band_m` ra ngoài thân xe ở một điểm trên đường)."""
    nose, tail, half = cfg.wheelbase + cfg.front_overhang, -cfg.rear_overhang, cfg.width / 2
    start = body_polygon(cfg, path[0].pose, margin=0.01)
    obstacles = [obstacle_polygon(o) for o in sc.obstacles]
    b = sc.bounds
    out: list[Obstacle] = []
    tries = 0
    while len(out) < n and tries < n * 200:
        tries += 1
        p = path[int(rng.integers(len(path)))].pose
        lx = rng.uniform(tail - band_m, nose + band_m)
        ly = rng.uniform(-half - band_m, half + band_m)
        x, y = p.to_world(lx, ly)
        size = float(rng.uniform(0.03, 0.08))
        box = Obstacle(f"thap_{len(out)}", float(x), float(y), size, size, float(rng.uniform(-math.pi, math.pi)))
        poly = obstacle_polygon(box)
        minx, miny, maxx, maxy = poly.bounds
        if minx < b.xmin or miny < b.ymin or maxx > b.xmax or maxy > b.ymax:
            continue
        if poly.intersects(start) or any(poly.intersects(o) for o in obstacles):
            continue
        out.append(box)
    return out


def plan(sc: Scenario, cfg: VehicleConfig):
    from autopark.planning.maneuver_planner import plan_maneuver
    from autopark.planning.types import PlannerParams
    res = plan_maneuver(sc, cfg, PlannerParams(time_limit=8.0))
    if not res.ok or res.trajectory is None:
        raise RuntimeError(f"không lập được đường: {res.message}")
    return res.trajectory


FAR_M = 0.03     # vật ngoài đường cách thân xe từ ngần này trở lên: dừng vì nó là dừng nhầm


def summarize(episodes: list[Episode], layout_names) -> dict:
    out = {}
    for name in layout_names:
        eps = [e for e in episodes if e.layout == name]
        boxes = [e for e in eps if e.box is not None]
        hit = [e for e in boxes if e.in_path]
        judged = [e for e in hit if e.outcome != "thanh_chan_truoc"]
        far = [e for e in boxes if not e.in_path and e.clearance_m is not None and e.clearance_m >= FAR_M
               and e.outcome != "thanh_chan_truoc"]
        base = [e for e in eps if e.box is None]
        zones = {}
        for e in judged:
            z = zones.setdefault(e.zone, [0, 0])
            z[1] += 1
            z[0] += e.outcome == "chan_kip"
        out[name] = {
            "vat_tren_duong": len(hit), "thanh_chan_truoc": len(hit) - len(judged),
            "vat_cham_duoc": len(judged), "chan_kip": sum(e.outcome == "chan_kip" for e in judged),
            "vat_xa_duong": len(far), "dung_nham_vi_vat": sum(e.outcome == "dung_nham" for e in far),
            "luot_khong_vat": len(base), "dung_nham_vi_thanh": sum(e.stopped for e in base),
            "theo_vung_cham": {k: {"chan_kip": v[0], "tong": v[1]} for k, v in sorted(zones.items())},
        }
    return out


def pct(a: int, b: int) -> str:
    return "–" if b == 0 else f"{100 * a / b:.0f}%"


def write_summary(out: Path, summary: dict, per_scenario: dict, meta: dict) -> None:
    lines = ["# So sánh kiểu gá VL53L1X (mô phỏng)", "",
             f"{meta['boxes_per_scenario']} vật thấp mỗi kịch bản, tốc độ {SPEED} m/s, hạt giống {meta['seed']}. "
             "Xe bám đúng quỹ đạo; cảm biến không nhiễu.", "",
             "Chặn kịp: trong số vật trên đường mà xe tới được (không bị thành làm dừng trước). Dừng nhầm vì vật: vật "
             f"cách thân xe ≥ {FAR_M * 100:.0f} cm dọc đường mà xe vẫn dừng vì nó.", "",
             "| Cấu hình | Dừng nhầm vì thành (lượt không vật) | Vật trên đường bị thành chặn trước | Chặn kịp vật trên đường "
             "| Dừng nhầm vì vật ngoài đường |",
             "|---|---|---|---|---|"]
    for name, s in summary.items():
        lines.append(f"| {LAYOUT_LABEL[name]} | {s['dung_nham_vi_thanh']}/{s['luot_khong_vat']} | "
                     f"{s['thanh_chan_truoc']}/{s['vat_tren_duong']} | {s['chan_kip']}/{s['vat_cham_duoc']} "
                     f"({pct(s['chan_kip'], s['vat_cham_duoc'])}) | {s['dung_nham_vi_vat']}/{s['vat_xa_duong']} "
                     f"({pct(s['dung_nham_vi_vat'], s['vat_xa_duong'])}) |")
    zones = sorted({z for s in summary.values() for z in s["theo_vung_cham"]})
    lines += ["", "## Chặn kịp theo phần thân xe chạm vật", "",
              "| Kiểu gá | " + " | ".join(zones) + " |", "|---|" + "---|" * len(zones)]
    for name, s in summary.items():
        cells = []
        for z in zones:
            v = s["theo_vung_cham"].get(z, {"chan_kip": 0, "tong": 0})
            cells.append(f"{v['chan_kip']}/{v['tong']}")
        lines.append(f"| {LAYOUT_LABEL[name]} | " + " | ".join(cells) + " |")
    lines += ["", "## Theo kịch bản (chặn kịp / vật trên đường)", "",
              "| Kịch bản | " + " | ".join(LAYOUT_LABEL[n] for n in summary) + " |", "|---|" + "---|" * len(summary)]
    for sc_name, per in per_scenario.items():
        lines.append(f"| {sc_name} | " + " | ".join(
            f"{per[n]['chan_kip']}/{per[n]['vat_cham_duoc']}" for n in summary) + " |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def plot(out: Path, summary: dict) -> None:
    """Biểu đồ cột (chữ không dấu vì cv2.putText): chặn kịp, dừng nhầm vì vật ngoài đường, dừng nhầm vì thành."""
    import cv2
    from autopark.image_io import imwrite
    names = list(summary)
    bars = [("chan kip", "chan_kip", "vat_cham_duoc", (50, 125, 46)),
            ("dung nham (vat xa duong >= 3 cm)", "dung_nham_vi_vat", "vat_xa_duong", (192, 101, 21)),
            ("dung nham (thanh, luot khong vat)", "dung_nham_vi_thanh", "luot_khong_vat", (40, 40, 200))]
    group = 90 + 75 * len(bars)
    W, H = 60 + group * len(names), 470
    img = np.full((H, W, 3), 255, np.uint8)
    x0, y0, bh = 60, 380, 300
    for i, name in enumerate(names):
        s = summary[name]
        for j, (_, num, den, color) in enumerate(bars):
            v = s[num] / s[den] if s[den] else 0.0
            x = x0 + i * group + j * 75
            cv2.rectangle(img, (x, int(y0 - v * bh)), (x + 60, y0), color, -1)
            cv2.putText(img, f"{100 * v:.0f}%", (x + 4, int(y0 - v * bh) - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (40, 40, 40), 1, cv2.LINE_AA)
        cv2.putText(img, name, (x0 + i * group, y0 + 28), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 40, 40), 1, cv2.LINE_AA)
    for j, (label, _, _, color) in enumerate(bars):
        cv2.rectangle(img, (x0 + j * 300, H - 40), (x0 + j * 300 + 18, H - 22), color, -1)
        cv2.putText(img, label, (x0 + j * 300 + 26, H - 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 40, 40), 1,
                    cv2.LINE_AA)
    cv2.line(img, (40, y0), (W - 20, y0), (120, 120, 120), 1)
    imwrite(out / "so_sanh.png", img)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--boxes", type=int, default=150, help="số vật thấp rải mỗi kịch bản")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--scenarios", default="all")
    p.add_argument("--out", type=Path, default=ROOT / "runs" / "tof_layout" / time.strftime("%Y%m%d_%H%M%S"))
    a = p.parse_args(argv)
    from autopark.decision.bench import scenarios
    from autopark.storage.scenario_store import load_vehicle_config
    cfg = load_vehicle_config(ROOT / "configs" / "vehicle_measured.json")
    scs = scenarios(cfg)
    if a.scenarios != "all":
        keep = set(a.scenarios.split(","))
        scs = [(n, s) for n, s in scs if n in keep]
    lays = {name: layouts(cfg, math.radians(fov))[shape] for name, (shape, fov, _, _) in CONFIGS.items()}
    guards = {name: TofGuardConfig(**kw) for name, (_, _, kw, _) in CONFIGS.items()}
    filters = {name: flt for name, (_, _, _, flt) in CONFIGS.items()}
    rng = np.random.default_rng(a.seed)
    episodes: list[Episode] = []
    per_scenario = {}
    t0 = time.perf_counter()
    for name, sc in scs:
        path = densify(plan(sc, cfg))
        base = scenario_segments(sc, room_margin_m=0.0)
        boxes = sample_boxes(sc, cfg, path, a.boxes, rng)
        eps_sc = []
        for lname, lay in lays.items():
            flt = filters[lname]
            baseline = run_episode(name, lname, lay, cfg, path, base, None, guards[lname], map_filter=flt)
            eps_sc.append(baseline)
            baseline_k = (first_stop(lay, cfg, path, base, guards[lname], known=base if flt else None)[0]
                          if baseline.stopped else None)
            for box in boxes:
                eps_sc.append(run_episode(name, lname, lay, cfg, path, base, box, guards[lname], baseline_k, flt))
        episodes += eps_sc
        per_scenario[name] = summarize(eps_sc, lays)
        print(f"{name}: {len(boxes)} vật, {len(path)} điểm, {time.perf_counter() - t0:.0f} s", flush=True)
    summary = summarize(episodes, lays)
    a.out.mkdir(parents=True, exist_ok=True)
    meta = {"boxes_per_scenario": a.boxes, "seed": a.seed, "speed_mps": SPEED, "step_m": STEP_M,
            "guards": {n: asdict(g) for n, g in guards.items()}, "map_filter": filters, "vehicle": "configs/vehicle_measured.json",
            "layouts": {n: [asdict(m) for m in l.mounts] for n, l in lays.items()}}
    (a.out / "results.json").write_text(json.dumps({"meta": meta, "summary": summary, "per_scenario": per_scenario,
                                                    "episodes": [asdict(e) for e in episodes]},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    write_summary(a.out, summary, per_scenario, meta)
    plot(a.out, summary)
    print((a.out / "summary.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
