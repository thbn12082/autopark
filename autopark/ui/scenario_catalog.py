"""Danh mục tình huống cho trang Đỗ xe (thêm 07/12/2026): mọi tình huống mà đồ án dùng để đánh giá, chọn bằng một ô.

```
Tình huống ▾
├── Kịch bản minh họa (mục 4.4) ........ 4 tệp scenarios/*.json, xe MN300 đo thật
├── Bộ đánh giá đỗ xe (mục 4.4) ........ biến thể của parking_suite: xoay sa bàn 90°, dịch xuất phát, đầu bài sai
└── Bộ đánh giá thao tác (mục 4.7) ..... 26 tình huống cơ sở của maneuver_cases, xe MN300 đo thật (07/12/2026)
```

Mỗi mục dựng Scenario mới khi được chọn (không dùng chung đối tượng giữa hai lần chọn). Mục chỉ đặt hình học của tình
huống: xuất phát, đích, vật cản, giới hạn thao tác. Lỗi tiêm, nhiễu phản hồi và đích nối tiếp của bộ đánh giá không
được tái tạo ở đây; kết quả chấm chính thức vẫn là `python -m autopark.evaluation.parking_suite` và bộ đánh giá thao tác.
Các biến thể hạt giống (seed) của parking_suite chỉ đổi nhiễu bản đồ LiDAR mô phỏng nên không thành mục riêng; ép lùi
vào hay tiến vào ô làm bằng cách bấm lại ô trên sa bàn.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
from pathlib import Path
from typing import Callable

from autopark.domain.types import Pose, Scenario, VehicleConfig
from autopark.storage.scenario_store import load_scenario, load_vehicle_config

PROJECT = Path(__file__).resolve().parents[2]
SCENARIOS = PROJECT / "scenarios"
MEASURED_VEHICLE = PROJECT / "configs" / "vehicle_measured.json"

GROUP_DEMO = "Kịch bản minh họa (mục 4.4)"
GROUP_PARKING = "Bộ đánh giá đỗ xe (mục 4.4)"
GROUP_MANEUVER = "Bộ đánh giá thao tác (mục 4.7)"
GROUPS = (GROUP_DEMO, GROUP_PARKING, GROUP_MANEUVER)


@dataclass(frozen=True)
class Loaded:
    scenario: Scenario
    cfg: VehicleConfig
    vehicle_path: Path | None      # tệp xe (ghi vào kịch bản để Lưu trỏ đúng); None = xe dựng sẵn trong mã
    path: Path | None              # tệp kịch bản gốc; None = dựng trong mã (Lưu sẽ hỏi tên tệp)


@dataclass(frozen=True)
class Entry:
    key: str
    group: str
    title: str
    note: str                      # một dòng: xe dùng, kỳ vọng
    build: Callable[[], Loaded]


def _measured() -> tuple[VehicleConfig, Path]:
    return load_vehicle_config(MEASURED_VEHICLE), MEASURED_VEHICLE


def _json(name: str) -> Callable[[], Loaded]:
    def build() -> Loaded:
        path = SCENARIOS / name
        scenario = load_scenario(path)
        cfg, vpath = _measured()
        scenario.vehicle_config_path = vpath
        return Loaded(scenario, cfg, vpath, path)
    return build


def _variant(name: str, change: Callable[[Scenario], Scenario]) -> Callable[[], Loaded]:
    def build() -> Loaded:
        base = load_scenario(SCENARIOS / name)
        cfg, vpath = _measured()
        scenario = change(base)
        scenario.vehicle_config_path = vpath
        return Loaded(scenario, cfg, vpath, None)
    return build


def _rotated(scenario: Scenario) -> Scenario:
    from autopark.evaluation.parking_suite import rotate90
    return rotate90(scenario)


def _shifted(scenario: Scenario) -> Scenario:
    # như parking_suite.cases(): lùi 8 cm, sang trái 4 cm, xoay 3°
    s = scenario.start
    return replace(scenario, name=scenario.name + " xuất phát lệch",
                   start=Pose(s.x - 0.08, s.y + 0.04, s.yaw + math.radians(3)))


def _start_in_obstacle(scenario: Scenario) -> Scenario:
    obs = scenario.obstacles[0]
    return replace(scenario, name=scenario.name + " xuất phát đè vật cản", start=Pose(obs.cx, obs.cy, obs.yaw))


# Tên tiếng Việt cho 26 tình huống cơ sở của evaluation/maneuver_cases.py (mã mới chưa có tên thì dùng mô tả gốc).
MANEUVER_TITLES = {
    "turn_left_forward": "Cua trái 90° lối hẹp, tiến",
    "turn_right_forward": "Cua phải 90° lối hẹp, tiến",
    "turn_left_reverse": "Lùi ngược qua khúc cua trái",
    "turn_right_reverse": "Lùi ngược qua khúc cua phải",
    "turn_left_outer_clearance": "Cua trái, khoảng hở mũi xe rộng thêm 25 mm",
    "turn_right_inner_clearance": "Cua phải, tường trong dài thêm 10 mm",
    "door_forward_center": "Tiến qua cửa rộng 200 mm",
    "door_reverse_center": "Lùi qua cửa rộng 200 mm",
    "door_forward_offset_left": "Qua cửa, xe lệch trái 15 mm",
    "door_forward_offset_right": "Qua cửa, xe lệch phải 15 mm",
    "door_forward_yaw": "Qua cửa, lệch phải 15 mm và xoay 3°",
    "columns_left_s": "Lượn chữ S giữa các cột (trái rồi phải)",
    "columns_right_s": "Lượn chữ S giữa các cột (phải rồi trái)",
    "slot_reverse_center": "Lùi vào khe hẹp",
    "slot_forward_exit": "Tiến ra khỏi khe hẹp",
    "slot_reverse_offset": "Lùi vào khe, lệch trái 20 mm",
    "slot_reverse_yaw": "Lùi vào khe, lệch hướng 4°",
    "correction_left_two_cusps": "Chỉnh hướng sang trái, hai lần đổi chiều",
    "correction_right_two_cusps": "Chỉnh hướng sang phải, hai lần đổi chiều",
    "followup_forward_then_reverse": "Tiến một đoạn (bước đầu của thao tác nối tiếp)",
    "refuse_goal_overlap": "Phải từ chối: đích đè vật cản",
    "refuse_start_overlap": "Phải từ chối: xuất phát đè vật cản",
    "refuse_goal_body_outside": "Phải từ chối: mũi xe ở đích ra ngoài vùng",
    "refuse_start_body_outside": "Phải từ chối: đuôi xe lúc xuất phát ra ngoài vùng",
    "refuse_goal_distance": "Phải từ chối: đích quá xa",
    "refuse_goal_tail_overlap": "Phải từ chối: góc đuôi ở đích chạm vật nhỏ",
}

# Trang Đỗ xe nới giới hạn đích theo cỡ sa bàn (07/12/2026) nên ca kiểm mức 0,7 m không còn ý nghĩa trong giao
# diện; ca này vẫn chạy trong bộ đánh giá (giới hạn ghi trong tình huống).
APP_WIDE_LIMIT_CASES = frozenset({"refuse_goal_distance"})

_maneuver_cache: list | None = None


def _maneuver_cases() -> list:
    global _maneuver_cache
    if _maneuver_cache is None:
        from autopark.evaluation.maneuver_cases import build_cases
        _maneuver_cache = build_cases(0)
    return _maneuver_cache


def _maneuver(case_id: str) -> Callable[[], Loaded]:
    def build() -> Loaded:
        case = next(c for c in _maneuver_cases() if c.case_id == case_id)
        # bản sao nông: phiên có thể sửa xuất phát/vật cản, không được đổi đối tượng trong bộ nhớ đệm
        scenario = replace(case.scenario, obstacles=list(case.scenario.obstacles),
                           name=MANEUVER_TITLES.get(case_id, case.description))
        return Loaded(scenario, case.vehicle, None, None)
    return build


def entries() -> list[Entry]:
    measured = "Xe MN300 đo thật"
    out = [
        Entry("demo_cua_hep", GROUP_DEMO, "Cua 90° trong lối hẹp", f"{measured}; phải đỗ xong",
              _json("thao_tac_cua_hep.json")),
        Entry("demo_vuong_goc", GROUP_DEMO, "Tìm khe vuông góc, lùi vào ô", f"{measured}; bấm Tìm ô đỗ rồi chọn ô",
              _json("tim_khe_vuong_goc.json")),
        Entry("demo_song_song", GROUP_DEMO, "Tìm khe song song, đỗ dọc lề", f"{measured}; bấm Tìm ô đỗ rồi chọn ô",
              _json("tim_khe_song_song.json")),
        Entry("demo_lui_vao_khe", GROUP_DEMO, "Lùi vào khe", f"{measured}; phải đỗ xong",
              _json("thao_tac_lui_vao_khe.json")),
        Entry("park_perp_rotated", GROUP_PARKING, "Khe vuông góc, sa bàn xoay 90°", f"{measured}; phải đỗ xong",
              _variant("tim_khe_vuong_goc.json", _rotated)),
        Entry("park_perp_shifted", GROUP_PARKING, "Khe vuông góc, xuất phát lệch 8 cm và 3°",
              f"{measured}; phải đỗ xong", _variant("tim_khe_vuong_goc.json", _shifted)),
        Entry("park_parallel_rotated", GROUP_PARKING, "Khe song song, sa bàn xoay 90°", f"{measured}; phải đỗ xong",
              _variant("tim_khe_song_song.json", _rotated)),
        Entry("park_parallel_shifted", GROUP_PARKING, "Khe song song, xuất phát lệch 8 cm và 3°",
              f"{measured}; phải đỗ xong", _variant("tim_khe_song_song.json", _shifted)),
        Entry("park_invalid_start", GROUP_PARKING, "Phải từ chối: xuất phát đè vật cản",
              f"{measured}; bấm Tìm ô đỗ, chọn ô rồi tính đường: hệ thống phải từ chối",
              _variant("tim_khe_vuong_goc.json",
                                                                             _start_in_obstacle)),
    ]
    note = "Xe MN300 đo thật, tốc độ 0,10 m/s; chỉ hình học, không tiêm lỗi"
    for case_id, title in MANEUVER_TITLES.items():
        if case_id in APP_WIDE_LIMIT_CASES:
            continue
        expect = "phải từ chối" if case_id.startswith("refuse_") else "phải tới đích"
        out.append(Entry("maneuver_" + case_id, GROUP_MANEUVER, title, f"{note}; {expect}", _maneuver(case_id)))
    return out


def entry_for_path(path: Path | None, items: list[Entry] | None = None) -> Entry | None:
    """Mục ứng với tệp kịch bản đang mở (chỉ bốn kịch bản minh họa có tệp)."""
    if path is None:
        return None
    names = {"thao_tac_cua_hep.json": "demo_cua_hep", "tim_khe_vuong_goc.json": "demo_vuong_goc",
             "tim_khe_song_song.json": "demo_song_song", "thao_tac_lui_vao_khe.json": "demo_lui_vao_khe"}
    try:
        if Path(path).resolve().parent != SCENARIOS.resolve():
            return None
    except OSError:
        return None
    key = names.get(Path(path).name)
    return next((e for e in (items or entries()) if e.key == key), None)


__all__ = ["Entry", "Loaded", "GROUPS", "GROUP_DEMO", "GROUP_PARKING", "GROUP_MANEUVER", "MANEUVER_TITLES",
           "entries", "entry_for_path"]
