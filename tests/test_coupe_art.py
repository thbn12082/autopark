"""Hình học và các hình chiếu xe được kiểm ngoại tuyến, không mở thiết bị."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from autopark.perception.bev import EgoBox
from autopark.perception.surround_view import BODY
from autopark.ui.car_2d_art import _top_view
from autopark.ui.fsd_vehicle_mesh import PEARL, build_vehicle_mesh
from autopark.ui.surround_view_panel import _make_renderer
from autopark.ui.vehicle_surface import shaded_vehicle


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("box,wb", [(BODY, .21), (EgoBox(-.06, .30, -.1, .1), .24)])
def test_coupe_fits_footprint_and_both_axles(compact, box, wb):
    m = build_vehicle_mesh(box, wb, compact=compact)
    assert not m.faces.flags.writeable and not m.normals.flags.writeable
    points = m.faces.reshape(-1, 3)
    assert np.isfinite(points).all()
    assert points.min(0) == pytest.approx((box.x_min, box.y_min, 0.))
    assert points.max(0)[:2] == pytest.approx((box.x_max, box.y_max))
    np.testing.assert_allclose(np.linalg.norm(m.normals, axis=1), 1., atol=1e-9)
    wheels = m.faces[np.asarray(m.materials) == "rubber"].reshape(-1, 3)
    for front, axle in [(False, 0.), (True, wb)]:
        for left in (False, True):
            part = wheels[((wheels[:, 0] > wb/2) == front) & ((wheels[:, 1] > 0) == left)]
            assert (part[:, 0].min() + part[:, 0].max())/2 == pytest.approx(axle)
    roof = points[points[:, 2].argmax()]
    assert 0 < roof[0] < wb/2


@pytest.mark.parametrize("color", ["#35d595", "#b6a0ef"])
def test_goal_and_simulation_change_only_paint(color):
    f, _, _, n, c = shaded_vehicle(BODY, .21, PEARL, False)
    tf, _, _, tn, tc = shaded_vehicle(BODY, .21, color, False)
    np.testing.assert_array_equal(f, tf)
    np.testing.assert_array_equal(n, tn)
    assert not np.array_equal(c, tc)


@pytest.mark.parametrize("compact", [False, True])
def test_coupe_tapers_and_switches_lights_without_moving_the_mesh(app, compact):
    model = build_vehicle_mesh(BODY, .21, compact=compact)
    material = np.asarray(model.materials)
    points = model.faces.reshape(-1, 3)
    front = points[points[:, 0] > .22, 1]
    assert np.ptp(front) < .85 * np.ptp(points[:, 1])
    for name in ("headlamp", "taillamp", "reverse"):
        lamps = model.faces[material == name].reshape(-1, 3)
        assert lamps[:, 1].min() < 0 < lamps[:, 1].max()
        assert lamps[:, 0].min() > .20 if name == "headlamp" else lamps[:, 0].max() < 0
    f, _, _, _, idle = shaded_vehicle(BODY, .21, PEARL, compact)
    for direction, lamp in ((1, "headlamp"), (-1, "reverse")):
        faces, _, _, _, active = shaded_vehicle(BODY, .21, PEARL, compact, direction)
        assert faces is f
        assert active[material == lamp].mean() > idle[material == lamp].mean() + 50
        np.testing.assert_array_equal(idle[material != lamp], active[material != lamp])


@pytest.mark.parametrize("compact", [False, True])
def test_swept_headlights_keep_a_thin_blade_inside_each_dark_pocket(compact):
    mesh = build_vehicle_mesh(BODY, .21, compact=compact)
    mat = np.asarray(mesh.materials)
    shell = np.isin(mat, ("rim", "reflector", "housing"))
    blade = mat == "headlamp"
    q = mesh.faces
    left = q[:, :, 1].mean(axis=1) > 0
    for mask in (shell, blade):
        side = q[mask & left]
        assert side[:, :, 1].min() > 0 and side[:, :, 0].min() > .21
        np.testing.assert_allclose(side * [1, -1, 1], q[mask & ~left, ::-1])
        assert np.all(mesh.normals[mask, 0] > 0)

    # Cả hai góc nhìn đều giữ đầu nhọn phía trong và một khoảng đen ngoài LED.
    pocket = q[shell & left].reshape(-1, 3)
    led = q[blade & left].reshape(-1, 3)
    assert pocket[:, 1].max() > led[:, 1].max()
    assert np.ptp(pocket[pocket[:, 1] < .023, 2]) < np.ptp(pocket[pocket[:, 1] > .041, 2])
    area = np.linalg.norm(np.cross(q[:, 2]-q[:, 0], q[:, 3]-q[:, 1]), axis=1) / 2
    assert 0 < area[blade].sum() < .2 * area[shell].sum()
    rgb = shaded_vehicle(BODY, .21, PEARL, compact, 1)[-1]
    assert rgb[shell].max() < 65 and rgb[blade].min() > 200


def test_coupe_light_change_refreshes_fsd_without_moving_or_editing_goal(app):
    from autopark.ui.lidar_schematic import LidarSchematicCanvas, PlanOverlay
    canvas = LidarSchematicCanvas()
    try:
        canvas.resize(920, 620)
        canvas.use_preset("tren")
        frames = []
        for direction in (0, 1, -1, 0):
            canvas.set_plan_overlay(PlanOverlay(lights=direction))
            frames.append(canvas.grab().toImage())
        assert frames[0] != frames[1] != frames[2]
        assert frames[2] != frames[3] and frames[0] == frames[3]
    finally:
        canvas.close()


def test_bev_uses_cached_coupe_without_holes_or_wireframe(app):
    args = (BODY.x_min, BODY.x_max, BODY.y_max, .21, PEARL)
    top = _top_view(*args)
    assert top is _top_view(*args)
    image = top.convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4)
    center = pixels[image.height()//4:3*image.height()//4, image.width()//8:7*image.width()//8]
    assert center[:, :, 3].min() == 255
    assert center[:, :, :3].min() > 130
    before = _top_view.cache_info().hits
    renderer = _make_renderer()
    try:
        assert _top_view.cache_info().hits > before
        frame = renderer.render({})
        assert renderer._car_mask.any()
        assert np.array_equal(frame[renderer._car_mask], renderer._background[renderer._car_mask])
        assert frame[frame.shape[0]//2, frame.shape[1]//2].mean() > 180
    finally:
        renderer.close()
