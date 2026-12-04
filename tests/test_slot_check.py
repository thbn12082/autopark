"""So ô đỗ với số đo thước (autopark/evaluation/slot_check.py, 04/12/2026), tập dượt trên LiDAR mô phỏng."""
from __future__ import annotations

import pytest

from autopark.evaluation import slot_check as sc
from autopark.planning.slot_finder import PERPENDICULAR, SlotParams, find_slots, sim_map
from autopark.storage.scenario_store import load_scenario

from autopark.domain.types import VehicleConfig
import json

ROOT = sc.Path(__file__).resolve().parents[1]
CFG = VehicleConfig.from_dict(json.loads((ROOT / "configs" / "vehicle_measured.json").read_text(encoding="utf-8")))


def test_template_parses_and_bad_rows_are_rejected(tmp_path):
    path = tmp_path / "khe.csv"
    assert sc.main(["--mau", str(path)]) == 0
    gaps = sc.read_gaps(path)
    assert [g.kind for g in gaps] == [PERPENDICULAR, PERPENDICULAR, sc.PARALLEL] and gaps[0].width_m == 0.26
    bad = tmp_path / "xau.csv"
    bad.write_text("ten,kieu,x,y,rong_m\nk,cheo,0,0,0.2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="vuong_goc hoặc song_song"):
        sc.read_gaps(bad)
    bad.write_text("ten,kieu,x,y,rong_m\nk,vuong_goc,0,,0.2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="thiếu y"):
        sc.read_gaps(bad)


def test_simulated_perpendicular_sandbox_finds_wide_gaps_and_rejects_the_narrow_one():
    scenario = load_scenario(ROOT / "scenarios" / "tim_khe_vuong_goc.json")
    states, grid = sim_map(scenario, resolution=0.02)
    cands = find_slots(states, grid, CFG, vehicle_pose=scenario.start)
    gaps = [sc.Gap("k1", PERPENDICULAR, 0.60, 1.315, 0.26), sc.Gap("k2", PERPENDICULAR, 1.00, 1.315, 0.26),
            sc.Gap("k3", PERPENDICULAR, 1.325, 1.315, 0.11)]
    results, extra = sc.compare(gaps, cands, CFG)
    assert [r.outcome for r in results] == ["dung_tim_thay", "dung_tim_thay", "dung_loai"]
    assert all(abs(r.error_cm) <= 3.0 for r in results[:2])        # lưới 2 cm: phần mềm đo hẹp hơn ≈ 2 cm
    assert results[0].needed_m == pytest.approx(CFG.width + 2 * SlotParams().margin_side_m)
    assert len(extra) == len(cands) - 2
    text = sc.report(results, extra, "thử")
    assert "đúng, tìm thấy" in text and "nhận nhầm 0" in text


def test_a_found_slot_in_a_narrow_gap_is_flagged_as_a_false_accept():
    scenario = load_scenario(ROOT / "scenarios" / "tim_khe_vuong_goc.json")
    states, grid = sim_map(scenario, resolution=0.02)
    cands = find_slots(states, grid, CFG, vehicle_pose=scenario.start)
    results, _ = sc.compare([sc.Gap("sai", PERPENDICULAR, 1.00, 1.315, 0.18)], cands, CFG)   # thước nói khe hẹp
    assert results[0].outcome == "nhan_nham"
