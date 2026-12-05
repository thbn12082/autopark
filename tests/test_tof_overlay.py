"""Display-only ToF arcs: correct current mounting, freshness and validity."""
import math
from dataclasses import FrozenInstanceError

import pytest

from autopark.application.sensor_monitor import Reading
from autopark.perception.tof_overlay import (
    TOF_ARC_POINTS, TOF_DISPLAY_Z_M, TOF_LAYOUT_PATH, TOF_MAX_AGE_S,
    TofOverlayFrame, build_tof_overlay, empty_tof_overlay,
)


def reading(value=200.0, *, valid=True, health=True, unit="mm", detail=""):
    return Reading(value, unit, valid, detail, health)


def test_v1_current_mounts_and_ranges_are_arcs_not_cartesian_points():
    frame = build_tof_overlay([reading(200)] * 4, source="ESP32", firmware="1.1")
    assert frame.fresh and frame.valid_count == 4
    assert "gá ước lượng" in frame.summary
    assert "không xác nhận khoảng trống" in frame.summary
    assert "FW 1.1" in frame.summary
    assert TOF_DISPLAY_Z_M == pytest.approx(.045)
    assert [r.sensor_id for r in frame.readings] == ["tof_front", "tof_rear", "tof_rear_left", "tof_rear_right"]
    assert [r.label for r in frame.readings] == ["Trước", "Giữa đuôi", "Góc đuôi trái", "Góc đuôi phải"]
    expected = ((.247, 0.0, 0), (-.047, 0.0, 180), (-.047, .08, 145), (-.047, -.08, -145))
    for item, (x, y, yaw) in zip(frame.readings, expected):
        assert item.origin_xy == pytest.approx((x, y))
        assert item.heading_rad == pytest.approx(math.radians(yaw))
        assert item.distance_mm == pytest.approx(200)
        assert item.fov_deg == pytest.approx(27)
        assert len(item.arc_xy) == TOF_ARC_POINTS
        # Every marked point is a potential return at the *same* distance.
        assert all(math.hypot(a-x, b-y) == pytest.approx(.2) for a, b in item.arc_xy)
        for index, delta in ((0, -13.5), (TOF_ARC_POINTS//2, 0), (TOF_ARC_POINTS-1, 13.5)):
            expected_point = (x + .2 * math.cos(math.radians(yaw + delta)),
                              y + .2 * math.sin(math.radians(yaw + delta)))
            assert item.arc_xy[index] == pytest.approx(expected_point)
        assert "200 mm" in item.readout
    # Four distinct arcs go out of the front/rear corners, not the old side mounts.
    midpoints = [r.arc_xy[TOF_ARC_POINTS//2] for r in frame.readings]
    assert midpoints[2][0] < -.047 and midpoints[2][1] > .08
    assert midpoints[3][0] < -.047 and midpoints[3][1] < -.08
    with pytest.raises(FrozenInstanceError):
        frame.fresh = False
    with pytest.raises(FrozenInstanceError):
        frame.readings[0].arc_xy = ()


def test_health_unknown_can_display_only_valid_values_and_is_marked():
    readings = [reading(180, health=None), reading(188, health=False),
                reading(25, valid=False, health=None), reading(None, valid=False, health=True)]
    frame = build_tof_overlay(readings, source="ESP32", firmware="1.0")
    old, unhealthy, short, unavailable = frame.readings
    assert frame.valid_count == 1
    assert old.health is None and old.valid and old.arc_xy
    assert "chưa rõ health" in old.readout.lower()
    assert "chưa rõ health" in frame.summary
    assert unhealthy.health is False and not unhealthy.valid and not unhealthy.arc_xy
    assert "lỗi" in unhealthy.status.lower()
    assert short.distance_mm == 25 and not short.arc_xy and not short.valid
    assert "Thô 25 mm" in short.readout
    assert "Ngoài vùng dùng" in short.status
    assert unavailable.distance_mm is None and unavailable.health is True and not unavailable.valid and not unavailable.arc_xy


@pytest.mark.parametrize("value, expected", [(40, True), (1299.9, True), (1300, False), (1500, False),
                                             (39.9, False), (0, False), (-10, False),
                                             (float("nan"), False), (float("inf"), False),
                                             (True, False), (10**1000, False), ("200", False)])
def test_range_boundary_and_malformed_values_fail_closed(value, expected):
    frame = build_tof_overlay([reading(value)], source="ESP32")
    item = frame.readings[0]
    assert item.valid is expected
    assert bool(item.arc_xy) is expected
    # Missing sensors still have their own legend rows, not invented geometry.
    assert len(frame.readings) == 4
    assert all(r.distance_mm is None and not r.valid and not r.arc_xy for r in frame.readings[1:])


@pytest.mark.parametrize("fresh, age", [(False, None), (False, 0.0), (True, TOF_MAX_AGE_S + .001),
                                        (True, -0.01), (True, float("nan")), (True, float("inf"))])
def test_stale_or_invalid_age_clears_distance_health_and_arcs(fresh, age):
    frame = build_tof_overlay([reading()] * 4, source="ESP32", fresh=fresh, age_s=age)
    assert not frame.fresh
    assert frame.status
    assert frame.valid_count == 0
    assert all(not r.arc_xy and r.distance_mm is None and r.health is None and not r.valid
               for r in frame.readings)


def test_heartbeat_age_is_available_but_does_not_change_legend_caption():
    a = build_tof_overlay([reading()] * 4, source="ESP32", age_s=.01)
    b = build_tof_overlay([reading()] * 4, source="ESP32", age_s=TOF_MAX_AGE_S)
    assert a.fresh and b.fresh
    assert a.age_s == pytest.approx(.01) and b.age_s == pytest.approx(.5)
    assert a.summary == b.summary and a.readings == b.readings
    assert build_tof_overlay([reading()] * 4, source="ESP32").age_s is None
    expired = build_tof_overlay([reading()] * 4, source="ESP32", status="Nối Pi", age_s=.51)
    assert not expired.fresh and "chưa có dữ liệu mới" in expired.summary


def test_empty_layout_failure_and_old_flank_layout_never_draw_fake_obstacle(tmp_path):
    empty = empty_tof_overlay("Chưa kết nối")
    assert isinstance(empty, TofOverlayFrame) and not empty.fresh
    assert empty.status == "Chưa kết nối" and len(empty.readings) == 4
    assert not any(r.arc_xy for r in empty.readings)
    bad = tmp_path / "bad.json"
    bad.write_text("not JSON", encoding="utf-8")
    for path in (bad, tmp_path / "missing.json", TOF_LAYOUT_PATH.with_name("tof_mounts_v0.json")):
        frame = build_tof_overlay([reading()] * 4, source="ESP32", layout=path)
        assert not frame.fresh and frame.valid_count == 0
        assert not frame.readings and "Cấu hình ToF không dùng được" in frame.status


def test_units_flag_health_and_frame_shape_are_conservative():
    frame = build_tof_overlay([reading(unit="m"), reading(valid=False),
                               reading(health="unknown"), None], source="ESP32")
    assert frame.fresh and frame.valid_count == 0
    assert not any(r.arc_xy for r in frame.readings)
    assert "đơn vị" in frame.readings[0].status
    assert "health không hợp lệ" in frame.readings[2].status
    assert not build_tof_overlay(42, source="ESP32").fresh
