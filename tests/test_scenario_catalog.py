"""Ô chọn tình huống của trang Đỗ xe (07/12/2026): đủ các tình huống đánh giá của đồ án, nạp được, tính đường được."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from autopark.application.session import Session, SessionState  # noqa: E402
from autopark.ui import scenario_catalog as catalog  # noqa: E402


def test_catalog_has_every_thesis_case_once():
    items = catalog.entries()
    keys = [e.key for e in items]
    assert len(keys) == len(set(keys))
    by_group = {g: [e for e in items if e.group == g] for g in catalog.GROUPS}
    assert len(by_group[catalog.GROUP_DEMO]) == 4
    assert len(by_group[catalog.GROUP_PARKING]) == 5
    assert len(by_group[catalog.GROUP_MANEUVER]) == 26 - len(catalog.APP_WIDE_LIMIT_CASES)
    from autopark.evaluation.maneuver_cases import build_cases
    assert {c.case_id for c in build_cases(0)} == set(catalog.MANEUVER_TITLES)


def test_every_case_builds_fresh_and_loads_into_a_session():
    items = catalog.entries()
    first = items[0].build()
    session = Session(first.scenario, first.cfg)
    for entry in items:
        a, b = entry.build(), entry.build()
        assert a.scenario is not b.scenario and a.scenario.obstacles is not b.scenario.obstacles
        session.replace_scenario(a.scenario, a.cfg)
        assert session.state == SessionState.EDITING


def test_demo_and_parking_cases_use_the_measured_vehicle_and_maneuver_cases_their_own():
    measured = catalog.load_vehicle_config(catalog.MEASURED_VEHICLE)
    for entry in catalog.entries():
        loaded = entry.build()
        if entry.group == catalog.GROUP_MANEUVER:
            # 07/12/2026: bộ đánh giá thao tác cũng dùng kích thước MN300 đo thật (dựng sẵn trong mã)
            assert loaded.vehicle_path is None
            for key in ("wheelbase", "width", "front_overhang", "rear_overhang", "max_steer"):
                assert getattr(loaded.cfg, key) == pytest.approx(getattr(measured, key)), key
        else:
            assert loaded.cfg == measured and loaded.vehicle_path == catalog.MEASURED_VEHICLE
            assert loaded.scenario.vehicle_config_path == catalog.MEASURED_VEHICLE


def test_entry_for_path_matches_only_the_project_demo_files(tmp_path):
    assert catalog.entry_for_path(catalog.SCENARIOS / "tim_khe_song_song.json").key == "demo_song_song"
    other = tmp_path / "tim_khe_song_song.json"
    other.write_text("{}", encoding="utf-8")
    assert catalog.entry_for_path(other) is None
    assert catalog.entry_for_path(None) is None


@pytest.fixture(scope="module")
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_simulation_menu_keeps_all_scenarios_and_uses_distinct_names(qapp):
    from autopark.ui.simulation_parking import build_window

    window = build_window(catalog.SCENARIOS / "thao_tac_cua_hep.json")
    try:
        combo = window.combo_case
        keys = [combo.itemData(i) for i in range(combo.count()) if combo.itemData(i)]
        originals = {entry.key: entry for entry in catalog.entries()}
        assert len(keys) == len(originals) and set(keys) == set(originals)
        titles = [combo.itemText(combo.findData(key)).strip() for key in keys]
        assert all(titles) and len(set(titles)) == len(titles)
        assert all("mục 4." not in combo.itemText(i) for i in range(combo.count()))
        assert combo.currentText() == "Rẽ trái 90° trong lối hẹp"
        for key in keys:
            index = combo.findData(key)
            combo.activated.emit(index)
            assert combo.currentData() == key
            assert combo.toolTip() == window._case_entries[key].note
            expected = originals[key].build().scenario
            actual = window.session.scenario
            assert (actual.start, actual.goal, actual.obstacles) == (
                expected.start, expected.goal, expected.obstacles)
    finally:
        window.close()


def test_parking_page_combo_lists_groups_and_loads_a_case_that_plans(qapp):
    from PySide6.QtCore import Qt
    from autopark.ui.app import build_window

    window = build_window(catalog.SCENARIOS / "thao_tac_cua_hep.json")
    combo = window.combo_case
    assert window.header.isAncestorOf(combo)                                    # luôn thấy, không nằm trong ngăn ẩn
    keys = [combo.itemData(i, Qt.ItemDataRole.UserRole) for i in range(combo.count())]
    assert sum(k is not None for k in keys) == len(catalog.entries())
    assert combo.currentData(Qt.ItemDataRole.UserRole) == "demo_cua_hep"      # tệp đang mở được chọn sẵn
    headers = [combo.itemText(i) for i, k in enumerate(keys) if k is None]
    assert any(catalog.GROUP_MANEUVER in h for h in headers)

    assert window.load_case("maneuver_door_forward_center")
    assert window.scenario_path is None
    assert combo.currentData(Qt.ItemDataRole.UserRole) == "maneuver_door_forward_center"
    assert window.session.scenario.name == catalog.MANEUVER_TITLES["door_forward_center"]
    result = window.plan(sync=True)
    assert result is not None and result.ok

    assert window.load_case("maneuver_refuse_start_overlap")
    result = window.plan(sync=True)
    assert result is None or not result.ok                                      # đầu bài sai: không có đường

    assert window.load_case("demo_lui_vao_khe")
    assert window.scenario_path == catalog.SCENARIOS / "thao_tac_lui_vao_khe.json"
    assert combo.currentData(Qt.ItemDataRole.UserRole) == "demo_lui_vao_khe"
    window.close()
