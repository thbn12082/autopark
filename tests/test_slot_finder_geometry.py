"""Geometry regressions of occupancy-based parking proposals (no device)."""
from dataclasses import replace
import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from autopark.domain.types import ParkingSlot
from autopark.perception.costmap import FREE, OCCUPIED, UNKNOWN, GridSpec
from autopark.planning import slot_finder as sf
from autopark.storage.scenario_store import load_vehicle_config


def angular_gap(a, b, period=2 * math.pi):
    return abs((a - b + period / 2) % period - period / 2)


def test_c1_oblique_bay_despite_dominant_room_walls(monkeypatch):
    from autopark.domain.types import Pose
    cfg = load_vehicle_config(sf.DEFAULT_VEHICLE)
    grid = GridSpec(-1., 1., -1., 1., .02)
    x, y = grid.centers()
    u, v = (x + y) / math.sqrt(2), (y - x) / math.sqrt(2)
    states = np.full(grid.shape, FREE, np.int8)
    states[(abs(u) < .21) & (abs(v) > .15) & (abs(v) < .30)] = OCCUPIED
    states[(u >= .20) & (u < .25) & (abs(v) < .30)] = OCCUPIED
    monkeypatch.setattr(sf, "edge_yaw_families", lambda *args: [0.])
    start = Pose(-.45, -.45, 0.)
    candidates = sf.include_diagonal_bays(states, grid, cfg, start, [])
    assert any(math.hypot(s.slot.cx, s.slot.cy) < .06 and
               angular_gap(s.slot.yaw, math.pi / 4) < .01 for s in candidates)
    states[abs(u) < .04] = UNKNOWN
    blocked = sf.include_diagonal_bays(states, grid, cfg, start, [])
    assert all(math.hypot(s.slot.cx, s.slot.cy) > .06 for s in blocked)


def test_mixed_perpendicular_and_parallel_rows_with_measured_vehicle():
    """A straight bay and rotated parallel row must not be blended into one global yaw."""
    cfg = load_vehicle_config(sf.DEFAULT_VEHICLE)
    grid = GridSpec(0., 2.6, 0., 1.66, .02)
    gx, gy = grid.centers()
    states = np.full(grid.shape, FREE, dtype=np.int8)
    # Include long axis-aligned room walls; they must not overwhelm the rotated row.
    states[(gx < .02) | (gx > 2.58) | (gy < .02) | (gy > 1.64)] = OCCUPIED

    def add(cx, cy, yaw, boxes):
        c, s = math.cos(yaw), math.sin(yaw)
        u, v = c * (gx - cx) + s * (gy - cy), -s * (gx - cx) + c * (gy - cy)
        for x, y, length, width in boxes:
            states[(abs(u - x) <= length / 2) & (abs(v - y) <= width / 2)] = OCCUPIED

    add(.55, .48, 0, [(.20, 0, .04, .60), (0, .225, .39, .16), (0, -.225, .39, .16)])
    yaw = math.radians(35)
    add(1.8, 1.05, yaw, [(0, -.15, 1.1, .04), (-.40, -.055, .29, .15), (.40, -.055, .29, .15)])
    cands = sf.find_slots(states, grid, cfg)
    perpendicular = [k for k in cands if k.kind == sf.PERPENDICULAR and .45 < k.slot.cx < .65
                     and .38 < k.slot.cy < .58 and angular_gap(k.slot.yaw, 0) < math.radians(5)]
    parallel = [k for k in cands if k.kind == sf.PARALLEL and 1.7 < k.slot.cx < 1.9
                and .9 < k.slot.cy < 1.2 and angular_gap(k.slot.yaw, yaw, math.pi) < math.radians(5)]
    assert len(perpendicular) == len(parallel) == 1, [k.to_dict() for k in cands]
    assert not any(k.boundary_unknown for k in perpendicular + parallel)
    # The known bay is not just a rotated rectangle leaning diagonally on a straight room wall.
    assert all(not (k.kind == sf.PARALLEL and k.slot.cx > 2.2 and k.slot.cy < .3) for k in cands)


@pytest.mark.parametrize("blocked", [OCCUPIED, UNKNOWN])
def test_exact_rectangle_checks_cell_clipping_at_corner(blocked):
    """A cell clips a tiny positive-area corner which the prior half-cell samples miss."""
    from shapely.geometry import Polygon, box

    grid = GridSpec(0., 1., 0., 1., .02)
    states = np.full(grid.shape, FREE, np.int8)
    cx, cy, yaw, length, width = .582186814566789, .48166353192561573, 1.3486824587905384, .354, .22
    rect = ParkingSlot(cx, cy, yaw, length, width)
    # A cell [r=15,c=24] intersects by ~3.4 mm², not just roundoff contact.
    assert Polygon(rect.corners()).intersection(box(.48, .30, .50, .32)).area > 1e-6
    assert sf._Grid(states, grid).rect_free(cx, cy, yaw, length, width)
    states[15, 24] = blocked
    g = sf._Grid(states, grid)
    step = grid.resolution / 2
    u = np.linspace(-length / 2, length / 2, int(math.ceil(length / step)) + 1)
    v = np.linspace(-width / 2, width / 2, int(math.ceil(width / step)) + 1)
    uu, vv = np.meshgrid(u, v)
    c, s = math.cos(yaw), math.sin(yaw)
    assert not g.is_blocked(cx + c * uu - s * vv, cy + s * uu + c * vv).any()
    assert not g.rect_free(cx, cy, yaw, length, width)


def test_merge_prefers_known_boundaries_over_unknown_slack():
    slot = ParkingSlot(.5, .5, 0, .354, .22)
    known = sf.SlotCandidate(sf.PERPENDICULAR, slot, sf.KIND_MODES[sf.PERPENDICULAR], .02, 0, False)
    unknown = replace(known, boundary_unknown=True, slack_width_m=.08)
    assert sf._merge([unknown, known], .08) == [known]
