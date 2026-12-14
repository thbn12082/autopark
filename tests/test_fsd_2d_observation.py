"""Kiểm ảnh raster: vòng cự ly không tô sáng vùng chưa biết hoặc sau phản hồi."""
import os
from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from autopark.domain.sensors import LidarScan, SourceStamp
from autopark.domain.types import Obstacle
from autopark.perception.bev import EgoBox
from autopark.ui.fsd_2d_scene import FsdLiveScanView, FsdMapObstacleLayer, FsdUnknownBackdrop
from autopark.ui.items import MapObstacleLayer


@pytest.fixture
def scene():
    app = QApplication.instance() or QApplication([])
    view = FsdLiveScanView(body=EgoBox(-.07, .22, -.08, .08), wheelbase=.19,
                           mount_xy=(0, 0), mount_yaw=0)
    view.resize(600, 600)
    yield view
    view.close()
    app.processEvents()


def fan():
    return LidarScan(SourceStamp('pi_lidar', 10.), tuple(np.linspace(-.12, .12, 30)), (.7,) * 30)


def pixel(view, x, y):
    scale = (min(view.width(), view.height()) / 2 - 22) / view.max_range
    return round(view.width() / 2 + x * scale), round(view.height() / 2 - y * scale)


def test_return_and_rings_never_light_unknown_floor(scene):
    baseline = scene.grab().toImage()
    scene.set_scan(fan())
    observed = scene.grab().toImage()
    assert not scene._path.isEmpty()
    assert observed.pixelColor(*pixel(scene, .45, .025)) == QColor('#243b49')
    for point in [(1.25, .025), (-.4, .2), (.3, -.7)]:
        at = pixel(scene, *point)
        assert observed.pixelColor(*at) == baseline.pixelColor(*at)
    scene.set_scan(fan(), stale=True)
    stale = scene.grab().toImage()
    assert scene._path.isEmpty()
    assert stale.pixelColor(*pixel(scene, .45, .025)) == baseline.pixelColor(*pixel(scene, .45, .025))


def test_invalid_or_absent_scan_clears_all_evidence(scene):
    scene.set_scan(fan())
    assert scene.evidence is not None
    for scan in (replace(fan(), stamp=SourceStamp('pi_lidar', 10., valid=False)), None):
        scene.set_scan(scan)
        scene.grab()
        assert scene.evidence is None and scene._walls is None and scene._path.isEmpty()


def test_cached_redraw_does_not_rebuild_obstacles(scene, monkeypatch):
    from autopark.perception import live_obstacles as lo
    scene.set_scan(fan())
    build = Mock(side_effect=AssertionError('Không dựng lại hình học ở paintEvent'))
    monkeypatch.setattr(lo, 'obstacle_walls', build)
    monkeypatch.setattr(lo, 'observation_contours', build)
    for width in (600, 500, 600):
        scene.resize(width, 600)
        scene.grab()
    build.assert_not_called()


@pytest.mark.parametrize('scale', [100, 200])
def test_map_keeps_polygons_and_pixel_hatching_at_different_zooms(scene, scale):
    obstacles = [Obstacle('ban_do_unknown', .5, .5, 1., 1., 0, kind='unknown'),
                 Obstacle('ban_do_wall', 1.5, .5, .2, .8, 0, kind='box')]
    source = MapObstacleLayer(obstacles)
    layer = FsdMapObstacleLayer(source)
    assert layer.paths is source.paths and layer._batches is source._batches
    assert layer.boundingRect() == source.boundingRect()
    image = QImage(500, 350, QImage.Format.Format_ARGB32)
    image.fill(QColor('#ff00ff'))
    painter = QPainter(image)
    painter.scale(scale, scale)
    backdrop = FsdUnknownBackdrop(QRectF(-10, -10, 20, 20))
    backdrop.paint(painter, None)
    layer.paint(painter, None)
    painter.end()
    assert image.pixelColor(round(1.5 * scale), round(.5 * scale)) == QColor('#b1936f')
    colors = [image.pixelColor(x, 30).name() for x in range(15, 75)]
    assert set(colors) == {'#142330', '#223747'}
    hatch_pixels = [x for x in range(15, 75) if image.pixelColor(x, 30).name() == '#223747']
    assert all(b - a == 32 for a, b in zip(hatch_pixels, hatch_pixels[1:]))
    # Ngoài bản đồ vẫn có cùng ký hiệu chưa biết, không thêm polygon va chạm.
    assert image.pixelColor(450, 300).name() in {'#142330', '#223747'}
    assert len(obstacles) == 2 and layer.obstacle_count == 2
