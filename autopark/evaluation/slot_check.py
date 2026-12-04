"""So ô đỗ phần mềm tìm được với số đo bằng thước trên sa bàn thật (thêm 04/12/2026, chuẩn bị buổi đo tại nhà).

```
khe.csv (đo bằng thước) ─┐
bản đồ LiDAR (map_builder) ─► planning.slot_finder.find_slots (xe configs/vehicle_measured.json)
                          └─► ghép mỗi khe đo với ô cùng kiểu gần nhất (≤ 15 cm) → bảng so sánh
```

Mỗi khe trong khe.csv: tên, kiểu (`vuong_goc` hoặc `song_song`), tâm khe x, y (m, hệ sa bàn của bản đồ, tức hệ có mốc
neo `--anchor` lúc dựng bản đồ) và bề rộng đo bằng thước (`rong_m`: vuông góc là khoảng giữa hai thành bên; song song là
khoảng giữa hai vật chặn đầu và cuối). Khe "vừa xe" khi rộng ít nhất bằng ô cần có (xe + lề hai bên của slot_finder).

Chấm mỗi khe:

- `dung_tim_thay`: khe vừa xe và phần mềm tìm thấy; ghi sai lệch bề rộng (phần mềm − thước).
- `bo_sot`: khe vừa xe mà phần mềm không tìm thấy.
- `dung_loai`: khe không vừa xe và phần mềm không đề xuất ô nào ở đó.
- `nhan_nham`: khe không vừa xe mà phần mềm vẫn đề xuất ô (nguy hiểm nhất).

Ô phần mềm đề xuất mà không ứng với khe nào trong khe.csv được liệt kê riêng để người đo xem lại tại chỗ.

    .venv\\Scripts\\python.exe -X utf8 -m autopark.evaluation.slot_check --mau khe.csv
    .venv\\Scripts\\python.exe -X utf8 -m autopark.evaluation.slot_check --map runs\\lidar_maps\\<tên> --khe khe.csv --out <thư mục>
    .venv\\Scripts\\python.exe -X utf8 -m autopark.evaluation.slot_check --scenario scenarios\\tim_khe_vuong_goc.json --khe khe.csv --out <thư mục>

`--scenario` dựng bản đồ bằng LiDAR MÔ PHỎNG, để tập dượt quy trình trước buổi đo. Ghi ket_qua.md, ket_qua.json, o_do.png.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path

from autopark.domain.types import Pose, VehicleConfig
from autopark.planning.slot_finder import (DEFAULT_VEHICLE, PARALLEL, PERPENDICULAR, SlotCandidate, SlotParams,
                                           find_slots)

KINDS = {"vuong_goc": PERPENDICULAR, "song_song": PARALLEL}
KIND_NAME = {PERPENDICULAR: "vuong_goc", PARALLEL: "song_song"}
MATCH_M = 0.15
COLUMNS = ("ten", "kieu", "x", "y", "rong_m", "ghi_chu")
TEMPLATE = """ten,kieu,x,y,rong_m,ghi_chu
khe_1,vuong_goc,0.60,1.30,0.26,giữa hộp A và hộp B
khe_2,vuong_goc,1.00,1.30,0.18,cố ý hẹp hơn xe
khe_3,song_song,1.70,0.20,0.52,dọc mép dưới
"""


@dataclass(frozen=True)
class Gap:
    name: str
    kind: str
    x: float
    y: float
    width_m: float
    note: str = ""


@dataclass
class GapResult:
    name: str
    kind: str
    ruler_m: float
    needed_m: float
    fits: bool
    found: bool
    software_m: float | None
    error_cm: float | None
    offset_cm: float | None
    outcome: str


def read_gaps(path: Path) -> list[Gap]:
    rows = list(csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines()))
    gaps = []
    for k, row in enumerate(rows, 2):
        missing = [c for c in ("ten", "kieu", "x", "y", "rong_m") if not (row.get(c) or "").strip()]
        if missing:
            raise ValueError(f"{path} dòng {k}: thiếu {', '.join(missing)}")
        kind = row["kieu"].strip()
        if kind not in KINDS:
            raise ValueError(f"{path} dòng {k}: kieu phải là vuong_goc hoặc song_song, nhận {kind!r}")
        try:
            x, y, w = (float(row[c].strip().replace(",", ".")) for c in ("x", "y", "rong_m"))
        except ValueError as exc:
            raise ValueError(f"{path} dòng {k}: x, y, rong_m phải là số (m)") from exc
        if not (math.isfinite(x) and math.isfinite(y) and w > 0):
            raise ValueError(f"{path} dòng {k}: số không hợp lệ")
        gaps.append(Gap(row["ten"].strip(), KINDS[kind], x, y, w, (row.get("ghi_chu") or "").strip()))
    if not gaps:
        raise ValueError(f"{path}: không có khe nào")
    return gaps


def needed_width(kind: str, cfg: VehicleConfig, params: SlotParams) -> float:
    """Bề rộng khe tối thiểu: vuông góc là bề rộng ô (xe + lề hai bên), song song là chiều dài ô."""
    if kind == PERPENDICULAR:
        return cfg.width + 2 * params.margin_side_m
    return cfg.length + 2 * params.margin_end_m


def software_width(cand: SlotCandidate) -> float:
    if cand.kind == PERPENDICULAR:
        return cand.slot.width + cand.slack_width_m
    return cand.slot.length + cand.slack_length_m


def compare(gaps: list[Gap], cands: list[SlotCandidate], cfg: VehicleConfig,
            params: SlotParams | None = None) -> tuple[list[GapResult], list[SlotCandidate]]:
    params = params or SlotParams()
    used: set[int] = set()
    results = []
    for gap in gaps:
        best, best_d = None, MATCH_M
        for i, c in enumerate(cands):
            if c.kind != gap.kind or i in used:
                continue
            d = math.hypot(c.slot.cx - gap.x, c.slot.cy - gap.y)
            if d <= best_d:
                best, best_d = i, d
        need = needed_width(gap.kind, cfg, params)
        fits = gap.width_m >= need
        found = best is not None
        sw = software_width(cands[best]) if found else None
        if found:
            used.add(best)
        outcome = ("dung_tim_thay" if fits and found else "bo_sot" if fits
                   else "nhan_nham" if found else "dung_loai")
        results.append(GapResult(gap.name, KIND_NAME[gap.kind], gap.width_m, round(need, 4), fits, found,
                                 None if sw is None else round(sw, 4),
                                 None if sw is None else round((sw - gap.width_m) * 100, 1),
                                 None if not found else round(best_d * 100, 1), outcome))
    extra = [c for i, c in enumerate(cands) if i not in used]
    return results, extra


OUTCOME_TEXT = {"dung_tim_thay": "đúng, tìm thấy", "bo_sot": "BỎ SÓT", "dung_loai": "đúng, loại",
                "nhan_nham": "NHẬN NHẦM (khe hẹp mà vẫn đề xuất)"}


def report(results: list[GapResult], extra: list[SlotCandidate], source: str) -> str:
    lines = ["# So ô đỗ phần mềm tìm được với số đo thước", "", f"Nguồn bản đồ: {source}", "",
             "| Khe | Kiểu | Thước (cm) | Cần (cm) | Phần mềm (cm) | Sai lệch (cm) | Lệch tâm (cm) | Kết luận |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        sw = "–" if r.software_m is None else f"{r.software_m * 100:.1f}"
        err = "–" if r.error_cm is None else f"{r.error_cm:+.1f}"
        off = "–" if r.offset_cm is None else f"{r.offset_cm:.1f}"
        lines.append(f"| {r.name} | {r.kind} | {r.ruler_m * 100:.1f} | {r.needed_m * 100:.1f} | {sw} | {err} | {off} | "
                     f"{OUTCOME_TEXT[r.outcome]} |")
    counts = {k: sum(r.outcome == k for r in results) for k in OUTCOME_TEXT}
    errs = [abs(r.error_cm) for r in results if r.error_cm is not None and r.fits]
    lines += ["", f"Tổng: {len(results)} khe · đúng tìm thấy {counts['dung_tim_thay']} · bỏ sót {counts['bo_sot']} · "
                  f"đúng loại {counts['dung_loai']} · nhận nhầm {counts['nhan_nham']}."]
    if errs:
        lines.append(f"Sai lệch bề rộng (khe vừa xe): trung bình {sum(errs) / len(errs):.1f} cm, lớn nhất {max(errs):.1f} cm.")
    if extra:
        lines += ["", "## Ô phần mềm đề xuất thêm (không có trong khe.csv, cần xem lại tại chỗ)", ""]
        for c in extra:
            lines.append(f"- {KIND_NAME[c.kind]} tâm ({c.slot.cx:.3f}, {c.slot.cy:.3f}), hướng "
                         f"{math.degrees(c.slot.yaw):.0f}°, rộng {software_width(c) * 100:.1f} cm"
                         + (", thành chưa thấy rõ" if c.boundary_unknown else ""))
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--map", type=Path, help="thư mục bản đồ của lidar.map_builder (có costmap.json)")
    src.add_argument("--scenario", type=Path, help="sa bàn JSON: bản đồ LiDAR MÔ PHỎNG để tập dượt")
    ap.add_argument("--khe", type=Path, help="khe.csv đo bằng thước")
    ap.add_argument("--mau", type=Path, help="ghi khe.csv mẫu vào đường dẫn này rồi thoát")
    ap.add_argument("--start", type=float, nargs=3, metavar=("X", "Y", "YAW_DEG"), help="tư thế xe (để ghi khoảng cách)")
    ap.add_argument("--vehicle", type=Path, default=DEFAULT_VEHICLE)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    if a.mau:
        if a.mau.exists():
            ap.error(f"{a.mau} đã có, không ghi đè")
        a.mau.write_text(TEMPLATE, encoding="utf-8")
        print(f"Đã ghi mẫu {a.mau}. Sửa theo số đo thước rồi chạy với --map/--scenario và --khe.")
        return 0
    if not (a.khe and a.out and (a.map or a.scenario)):
        ap.error("cần --khe, --out và một trong --map/--scenario (hoặc --mau)")
    from autopark.image_io import imwrite
    from autopark.planning.slot_finder import _load_map, render_slots, sim_map
    from autopark.storage.scenario_store import load_scenario
    cfg = VehicleConfig.from_dict(json.loads(Path(a.vehicle).read_text(encoding="utf-8")))
    start = Pose(a.start[0], a.start[1], math.radians(a.start[2])) if a.start else None
    if a.scenario:
        sc = load_scenario(a.scenario)
        states, grid = sim_map(sc, resolution=0.02)
        start = start or sc.start
        source = f"LiDAR mô phỏng từ {a.scenario}"
    else:
        states, grid = _load_map(a.map)
        source = f"bản đồ {a.map}"
    gaps = read_gaps(a.khe)
    cands = find_slots(states, grid, cfg, vehicle_pose=start)
    results, extra = compare(gaps, cands, cfg)
    a.out.mkdir(parents=True, exist_ok=True)
    text = report(results, extra, source)
    (a.out / "ket_qua.md").write_text(text, encoding="utf-8")
    (a.out / "ket_qua.json").write_text(json.dumps({
        "source": source, "vehicle": str(a.vehicle), "grid_resolution_m": grid.resolution,
        "params": asdict(SlotParams()), "results": [asdict(r) for r in results],
        "extra": [c.to_dict() for c in extra]}, ensure_ascii=False, indent=1), encoding="utf-8")
    imwrite(a.out / "o_do.png", render_slots(states, grid, cands, cfg, start))
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
