"""Recorded-map UI integration, offline and without hardware connections."""
import math
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from autopark.application.session import Session
from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Bounds, Obstacle, ParkingGoal, Pose, Scenario
from autopark.geometry.footprint import check_pose
from autopark.ui.fsd_beta_panel import FsdBetaPanel
from autopark.ui.items import MapObstacleLayer, ObstacleItem
from autopark.ui.main_window import MainWindow
from autopark.ui.fsd_drive import ParkingBridge
from autopark.application.session import SessionState
from autopark.ui.lidar_schematic import LidarSchematicCanvas


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_map_batches_keep_unknown_collision_and_metric_corners(qapp, cfg):
    obstacles = [Obstacle(f"ban_do_{i:05d}", 2 + i * .02, 2, .02, .8, 0, "unknown")
                 for i in range(1201)]
    obstacles += [Obstacle("ban_do_99999", -.8, -.5, .3, .2, .4, "box"),
                  Obstacle("editable", -.8, .6, .2, .2)]
    sc = Scenario("map cells", Bounds(-2, -2, 28, 4), Pose(0, 0, 0), ParkingGoal(Pose(.4, 0, 0)), obstacles)
    before = tuple(sc.obstacles)
    window = MainWindow(Session(sc, cfg))
    window._timer.stop()
    try:
        assert isinstance(window._map_layer, MapObstacleLayer)
        assert window._map_layer.obstacle_count == 1202
        assert len([i for i in window.scene.items() if isinstance(i, ObstacleItem)]) == 1
        assert window.list_obstacles.count() == 1
        assert window.list_obstacles.item(0).text() == "editable"
        assert tuple(sc.obstacles) == before
        assert not check_pose(cfg, Pose(2, 2, 0), sc.obstacles, sc.bounds).ok
        assert window._map_layer.paths["unknown"].boundingRect().left() == pytest.approx(1.99)
        assert window._map_layer.paths["unknown"].boundingRect().width() == pytest.approx(24.02)
        window._refresh_all()
        assert tuple(sc.obstacles) == before
        assert "chưa quét" in window.phase_hint.text()
        assert not window.grab().isNull()
    finally:
        window.close()


def test_active_config_updates_upstream_scan_filter_too(qapp, cfg):
    sc = Scenario("dimensions", Bounds(-2, -2, 2, 2), Pose(0, 0, 0), ParkingGoal(Pose(.4, 0, 0)))
    window = MainWindow(Session(sc, cfg))
    window._timer.stop()
    panel = FsdBetaPanel(library=([], []), use_gl=False, clock=lambda: 1.)
    panel.set_parking_provider(lambda: window)
    try:
        scan = LidarScan(SourceStamp("offline", 1., frame_id="lidar"), (0., math.pi / 2), (.4, .4))
        panel.submit(scan)
        assert len(panel._evidence.points) == 2
        larger = replace(cfg, wheelbase=.7, front_overhang=.1, width=.2)
        window.session.cfg = larger
        panel._tick()
        assert panel.body == panel.schematic.body
        assert panel.body.x_max == pytest.approx(.8)
        assert len(panel._evidence.points) == 1
    finally:
        panel.shutdown()
        panel.close()
        window.close()


def test_parking_manual_goal_survives_late_bridge_and_preview_keeps_real_scan_origin(qapp, cfg):
    start = Pose(.5, -.3, math.pi / 2)
    sc = Scenario("recorded", Bounds(-2, -2, 2, 2), start, ParkingGoal(start))
    window = MainWindow(Session(sc, cfg))
    window._timer.stop()
    window.slot_picker.real_map = (object(), sc)
    try:
        goal = Pose(.4, .2, 0)
        window._edit(lambda: window.session.set_goal_pose(goal))
        bridge = ParkingBridge(window)
        assert bridge.snapshot().goal_source == "manual"
        simulated = Pose(.5, -.1, math.pi / 2)
        window.session.preview = SimpleNamespace(states=[SimpleNamespace(pose=start), SimpleNamespace(pose=simulated)])
        window.session.state = SessionState.PREVIEW
        window._preview_index = 1
        snap = bridge.snapshot()
        overlay = bridge.overlay(snap)
        assert snap.pose == (start.x, start.y, start.yaw)
        assert overlay.simulated_vehicle == pytest.approx((.2, 0, 0))
        window.session.state = SessionState.RUNNING
        window.session.world = SimpleNamespace(state=SimpleNamespace(pose=simulated))
        assert bridge.overlay().simulated_vehicle == pytest.approx((.2, 0, 0))
        assert bridge.snapshot().pose == snap.pose
    finally:
        window.session.preview = window.session.world = None
        window.session.state = SessionState.EDITING
        window.close()


def test_overhead_illustrative_heights_do_not_enlarge_vehicle_or_obstacles(qapp, cfg):
    canvas = LidarSchematicCanvas()
    try:
        canvas.set_vehicle_config(cfg)
        canvas.use_preset("tren")
        view = canvas._current_view()
        ground = np.array([[0., 0., 0.], [cfg.length, 0., 0.]])
        expected, _ = canvas._project(view, ground)
        for height in (.004, .11, .16, .2):
            raised = ground + [0., 0., height]
            projected, _ = canvas._project(view, raised)
            np.testing.assert_allclose(projected, expected)
        canvas.use_preset("bam_sau")
        ground_uv, _ = canvas._project(canvas._current_view(), ground)
        height_uv, _ = canvas._project(canvas._current_view(), ground + [0, 0, .2])
        assert not np.allclose(ground_uv, height_uv)
    finally:
        canvas.close()
