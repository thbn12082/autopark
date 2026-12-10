"""Khóa ranh giới kiến trúc bằng ca cố tình vi phạm, không nhập thiết bị."""
from dataclasses import asdict
from pathlib import Path

import pytest

from tools.check_architecture import check_tree, dependency_problem

ROOT = Path(__file__).resolve().parents[1]


def test_repository_respects_declared_dependencies():
    assert check_tree(ROOT) == []


@pytest.mark.parametrize('module, source', [
    ('application/service.py', 'from autopark.ui.shell import ShellWindow'),
    ('application/service.py', 'from ..ui.shell import ShellWindow'),
    ('application/service.py', 'from autopark import ui'),
    ('application/service.py', 'def open_window():\n    from PySide6.QtWidgets import QWidget'),
    ('domain/model.py', 'from autopark.planning.types import PlannerParams'),
    ('geometry/shape.py', 'from autopark.application.session import Session'),
    ('planning/algorithm.py', 'from autopark.transport.vehicle_io import SerialVehicleIO'),
    ('control/tracker.py', 'import importlib as modules\nmodules.import_module("autopark.ui.shell")'),
    ('transport/wire.py', 'from importlib import import_module as load\nload("autopark.application.session")'),
    ('application/service.py', '__import__("autopark.ui.shell")'),
    ('application/service.py', '__import__(name)'),
    ('rig/new_reader.py', 'from autopark.ui.sync_flash import SyncFlash'),
])
def test_forbidden_edges_fail_including_lazy_relative_and_dynamic_imports(tmp_path, module, source):
    path = tmp_path/'autopark'/module
    path.parent.mkdir(parents=True)
    path.write_text(source, encoding='utf-8')
    assert check_tree(tmp_path), 'Công cụ phải bắt import vi phạm, không chỉ đếm tệp.'


def test_composition_and_exact_legacy_entrypoints_are_explicit():
    assert dependency_problem('autopark.bootstrap.desktop', 'autopark.ui.shell') is None
    assert dependency_problem('autopark.lidar.live_view', 'autopark.ui.scan_view') is None
    assert dependency_problem('autopark.lidar.live_view', 'autopark.ui.manual_drive') is not None
    assert dependency_problem('autopark.rig.camera_reader', 'PySide6.QtWidgets') is not None


def test_reading_contract_preserves_the_public_api():
    from autopark.domain.readings import Reading
    from autopark.application.sensor_monitor import Reading as LegacyReading
    from autopark.perception.tof_overlay import build_tof_overlay

    assert LegacyReading is Reading
    reading = Reading(200, 'mm', True, 'Có số đo', True)
    assert Reading(**asdict(reading)) == reading
    frame = build_tof_overlay([reading]*4, source='giả', firmware='1.5', age_s=0.)
    assert frame.fresh and frame.valid_count == 4


def test_shared_geometry_keeps_boundary_and_obstacle_clearance(scenario):
    from autopark.geometry.spatial_query import point_has_clearance
    from autopark.application.lidar_pose_source import _free_spot

    assert _free_spot is point_has_clearance
    assert point_has_clearance(scenario, .5, .5, .1)
    assert not point_has_clearance(scenario, .05, .5, .1)
    assert not point_has_clearance(scenario, 1.2, 1., .05)
    assert point_has_clearance(scenario, .1, .1, .1)
