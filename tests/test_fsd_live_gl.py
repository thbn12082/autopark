"""Kiểm dữ liệu OpenGL, thao tác trên FSD trực tiếp và đường dự phòng Qt."""
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from autopark.ui.fsd_beta_panel import Fsd3DPanel
from autopark.ui.lidar_live_gl import _triangles, _wall_vertices
from autopark.ui.lidar_schematic import LidarSchematicCanvas


def test_vehicle_triangles_keep_coordinates_and_corner_colors():
    q = np.arange(24, dtype=np.float32).reshape(2, 4, 3)
    colors = q/24
    mesh = _triangles(q, colors)
    assert mesh.dtype == np.float32 and mesh.flags.c_contiguous
    assert np.array_equal(mesh[:, :3], q[:, [0, 1, 2, 0, 2, 3]].reshape(-1, 3))
    assert np.allclose(mesh[:, 3:], mesh[:, :3]/24)


def test_live_walls_only_use_finite_edges_and_keep_metric_height():
    top = np.array([[[.30, .02, .16], [.32, .06, .16]], [[np.nan, 0, 0], [0, 0, .15]]])
    data, count = _wall_vertices(top)
    assert count == 6 and data.shape == (8, 6)
    assert np.isfinite(data).all()
    assert np.allclose(data[6:, :3], top[0])
    assert np.allclose(data[:2, 2], 0)
    assert np.min(data[:, 3:]) >= 0 and np.max(data[:, 3:]) <= 1
    assert _wall_vertices(np.empty((0,2,3)))[0].shape == (0, 6)


@pytest.mark.parametrize("off", [True, False])
def test_only_live_lidar_falls_back_to_qt(monkeypatch, off):
    app = QApplication.instance() or QApplication([])
    if off:
        monkeypatch.setenv("AUTOPARK_FSD_RENDERER", "cpu")
    else:
        monkeypatch.delenv("AUTOPARK_FSD_RENDERER", raising=False)
    monkeypatch.setattr("autopark.ui.surround_3d_gl.gl_available", lambda: off)
    panel = Fsd3DPanel(live_only=True)
    try:
        assert panel.canvas is None and not panel.places
        assert isinstance(panel.schematic, LidarSchematicCanvas)
    finally:
        panel.close()
        app.processEvents()
