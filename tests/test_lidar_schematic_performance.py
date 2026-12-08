"""Batch projection of the CPU LiDAR schematic preserves geometry and draw order."""
from __future__ import annotations

from dataclasses import replace
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY
from autopark.ui.lidar_schematic import LidarSchematicCanvas, SCHEMATIC_PRESETS


def _reference_faces(body, top_edges):
    """Original face geometry and per-face dtype, independent of the batch implementation."""
    corners = [(body.x_min, body.y_min), (body.x_max, body.y_min),
               (body.x_max, body.y_max), (body.x_min, body.y_max)]
    box = np.array([[x, y, z] for z in (0, s3.BODY_HEIGHT_M) for x, y in corners])
    faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
    quads = [box[list(face)] for face in faces]
    for a, b in top_edges:
        bottom_a, bottom_b = a.copy(), b.copy()
        bottom_a[2] = bottom_b[2] = 0
        quads.append(np.array([bottom_a, bottom_b, b, a]))
    return quads


def _reference_projection(view, quads):
    eye, _, _, forward = view.basis()
    order = sorted(range(len(quads)), key=lambda i: float((quads[i].mean(axis=0) - eye) @ forward),
                   reverse=True)
    visible, corners = [], []
    for i in order:
        points = quads[i]
        if view.elevation_deg == 90.0:
            # The metric overhead view deliberately removes illustrative heights.
            points = points.copy()
            points[:, 2] = 0
        u, v, ok = view.project(points)
        good = ok & np.isfinite(u) & np.isfinite(v) & (np.abs(u) < 1e5) & (np.abs(v) < 1e5)
        if good.all():
            visible.append(i)
            corners.append(np.column_stack((u, v)))
    return visible, np.asarray(corners).reshape(-1, 4, 2)


@pytest.mark.parametrize("key", tuple(SCHEMATIC_PRESETS))
def test_batched_geometry_projection_and_depth_match_original(key):
    rng = np.random.default_rng(401)
    xy = rng.uniform(-2.4, 2.4, (510, 2))
    walls = lo.obstacle_walls(xy, LIDAR_MOUNT_XY, body=BODY)
    reference = _reference_faces(BODY, walls.top_edges)
    quads, centers, body_count = LidarSchematicCanvas._quad_geometry(BODY, walls.top_edges)
    assert body_count == 5 and len(quads) == 5 + len(walls.top_edges)
    np.testing.assert_array_equal(quads, np.stack(reference))
    np.testing.assert_array_equal(centers, np.asarray([q.mean(axis=0) for q in reference]))
    view = replace(SCHEMATIC_PRESETS[key], width=1200, height=620)
    expected_order, expected_uv = _reference_projection(view, reference)
    actual_order, actual_uv = LidarSchematicCanvas._project_quads(view, quads, centers)
    np.testing.assert_array_equal(actual_order, expected_order)
    np.testing.assert_allclose(actual_uv, expected_uv, rtol=1e-12, atol=1e-9)


def test_projection_once_stable_ties_and_invalid_quads(monkeypatch):
    view = SCHEMATIC_PRESETS["bam_sau"]
    eye, right, down, forward = view.basis()
    square = np.array([eye + forward + .1 * (x * right + y * down)
                       for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
    invalid = square.copy()
    invalid[0, 0] = np.nan
    invisible = square - 2 * forward
    quads = np.stack((square, square + forward, square, invalid, invisible))
    centers = quads.mean(axis=1)
    calls = []
    original = s3.View.project

    def observe(self, points):
        calls.append(len(points))
        return original(self, points)

    monkeypatch.setattr(s3.View, "project", observe)
    order, projected = LidarSchematicCanvas._project_quads(view, quads, centers)
    np.testing.assert_array_equal(order, [1, 0, 2])  # farther first, equal depth preserves order
    assert calls == [20]  # one call for all faces, not a call per wall
    assert np.isfinite(projected).all()
    np.testing.assert_array_equal(projected[1], projected[2])


def test_cpu_paint_with_invalid_walls_and_unknown_sectors():
    app = QApplication.instance() or QApplication([])
    canvas = LidarSchematicCanvas()
    canvas.resize(900, 600)
    covered = np.zeros(lo.SCAN_SECTORS, bool)
    covered[4] = True
    evidence = lo.ScanEvidence(np.array([[1.1, .25], [1.2, .25]]), covered, "test", 2, 12)
    canvas.set_evidence(evidence)
    original = canvas.walls.top_edges.copy()
    # Deliberately inject one bad quad. It must not prevent good faces/points being drawn.
    invalid = np.array([[[np.nan, .4, .2], [1., .5, .2]]], dtype=np.float32)
    canvas.walls = lo.Walls(canvas.walls.triangles, np.concatenate((original, invalid)))
    try:
        canvas.show()
        app.processEvents()
        assert not canvas.grab().isNull()
        assert canvas.evidence is evidence and evidence.unknown_sectors == lo.SCAN_SECTORS - 1
        np.testing.assert_array_equal(canvas.walls.top_edges[:-1], original)
        canvas.set_evidence(None)
        assert canvas.walls is None and canvas.evidence is None
        assert not canvas.grab().isNull()
    finally:
        canvas.close()
