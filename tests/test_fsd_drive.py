"""Lái từ tab FSD (07/12/2026): thanh lái điều khiển phiên của trang Đỗ xe, chọn ô bằng cách bấm trên sơ đồ.

Tab chỉ dùng dữ liệu thật của xe: vòng C1 được đẩy vào bằng `panel.submit` như trang Quan sát xe làm. Vòng ở đây sinh
bằng LiDAR ảo quét sa bàn xe đỗ cỡ MN300 (máy test không có C1), xe đứng đối diện dãy khe."""
from dataclasses import replace
import math
import os
from pathlib import Path
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from autopark.application.session import SessionState  # noqa: E402
from autopark.ui.fsd_drive import to_vehicle_frame  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


FACING = (0.6, 0.55, math.pi / 2)


def live_scans(n=45):
    from autopark.domain.sensors import LidarScan, SourceStamp
    from autopark.domain.types import Pose
    from autopark.lidar.pose_config import LidarMount, SimLidarParams
    from autopark.lidar.synthetic import SyntheticScanner
    from autopark.storage.scenario_store import load_scenario
    scanner = SyntheticScanner(load_scenario(PROJECT / "scenarios" / "tim_khe_vuong_goc.json"), SimLidarParams(),
                               LidarMount(), rng=np.random.default_rng(4))
    out = []
    for k in range(n):
        a, r = scanner.scan(Pose(*FACING))
        out.append(LidarScan(SourceStamp("pi_lidar", 10.0 + 0.1 * k, frame_id="lidar"), tuple(a), tuple(r)))
    return out


@pytest.fixture(scope="module")
def scans():
    return live_scans()


@pytest.fixture
def rig(qapp, tmp_path):
    from autopark.ui.fsd_beta_panel import FsdBetaPanel
    from autopark.ui.lidar_app import build_window
    window, _ = build_window(PROJECT / "scenarios" / "tim_khe_vuong_goc.json", port=None, recording=None)
    window._timer.stop()
    panel = FsdBetaPanel(library=([], []), use_gl=False)
    panel.set_parking_provider(lambda: window)
    panel.drive_bar.record_root = tmp_path
    panel.resize(1100, 700)
    panel.show()
    panel.schematic.use_preset("tren")
    qapp.processEvents()
    yield window, panel
    panel.shutdown()
    panel.close()
    window.close()


def wait_plan(window, qapp):
    for _ in range(500):
        window._on_tick()
        qapp.processEvents()
        if window.session.state != SessionState.PLANNING:
            return
        time.sleep(0.02)
    raise AssertionError("tính đường quá lâu")


def feed(panel, scans, qapp):
    for scan in scans:
        panel.submit(scan)
    qapp.processEvents()


def find_and_click_slot(window, panel, qapp, scans, index=0):
    bar, canvas = panel.drive_bar, panel.schematic
    feed(panel, scans, qapp)
    bar.btn_find.click()
    window.slot_picker.wait(120)
    window.slot_picker.refresh()
    bar.refresh(force=True)
    assert len(window.slot_picker.candidates) > index
    view = replace(canvas.view, width=canvas.width(), height=canvas.height())
    hit = next(h for h in canvas._slot_screen(view) if h[0] == index)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPointF(*hit[2]).toPoint())
    qapp.processEvents()


def test_vehicle_frame_transform():
    pts = to_vehicle_frame([[1.0, 2.0], [1.0, 3.0]], (1.0, 2.0, math.pi / 2))
    assert np.allclose(pts, [[0.0, 0.0], [1.0, 0.0]])          # 1 m theo +y bản đồ = 1 m trước mũi xe


def test_bar_hidden_without_parking_page(qapp):
    from autopark.ui.fsd_beta_panel import FsdBetaPanel
    panel = FsdBetaPanel(library=([], []), use_gl=False)
    panel.show()
    panel.drive_bar.refresh()
    assert not panel.drive_bar.isVisible()
    panel.shutdown()
    panel.close()


def test_sandbox_obstacles_are_never_drawn_and_planning_needs_a_real_map(rig, qapp):
    window, panel = rig
    bar, canvas = panel.drive_bar, panel.schematic
    bar.refresh(force=True)
    assert bar.isVisible() and bar.btn_find.isEnabled()
    def drawn(o):
        return o is not None and bool(o.obstacles or o.slots or o.path)
    assert not drawn(canvas.plan_overlay)                         # sa bàn mẫu không vẽ lên tab xe thật
    window.find_slots()                                           # tìm trên sa bàn mẫu ở trang Đỗ xe …
    window.slot_picker.wait(60)
    window.slot_picker.pick(0)
    bar.refresh(force=True)
    assert not drawn(canvas.plan_overlay) and not bar.btn_plan.isEnabled()      # … không hiện, không lập đường ở FSD
    bar.btn_find.click()                                          # chưa có vòng C1 từ xe
    assert "LiDAR" in bar.status.text() and not window.slot_picker.busy


def test_moving_car_is_refused(rig, qapp, scans):
    window, panel = rig
    from autopark.ui import fsd_beta_panel as fb
    for k, scan in enumerate(scans):
        panel.submit(scan, lidar_pose=(0.01 * k, 0.0, 0.0), pose_epoch=1)
    assert not panel.drive_bar.find_live() and "Xe đang chạy" in panel.drive_bar.status.text()
    assert fb.LIVE_STILL_M < 0.1


def test_live_c1_scans_pick_plan_and_park_in_simulation(rig, qapp, scans, tmp_path):
    window, panel = rig
    bar, canvas = panel.drive_bar, panel.schematic
    find_and_click_slot(window, panel, qapp, scans, index=0)
    assert list(tmp_path.glob("c1_dung_yen_*.npz"))               # vòng của xe được ghi lại thành bản ghi
    assert window.slot_picker.active_real_map() is not None
    assert window.slot_picker.chosen == 0 and "ô 1" in bar.status.text()
    overlay = canvas.plan_overlay
    assert overlay.chosen == 0 and len(overlay.slots) == len(window.slot_picker.candidates)
    assert not overlay.obstacles                                  # môi trường = điểm LiDAR thật, không hộp vật cản

    bar.btn_plan.click()
    wait_plan(window, qapp)
    bar.refresh(force=True)
    assert window.session.state == SessionState.READY and bar.btn_run.isEnabled()
    assert canvas.plan_overlay.path and {d for _, d in canvas.plan_overlay.path} <= {-1, 1}
    # Đường vẽ trong hệ xe: điểm đầu là chỗ xe đang đứng (gốc trục sau).
    assert np.allclose(canvas.plan_overlay.path[0][0][0], [0.0, 0.0], atol=1e-6)

    bar.btn_run.click()
    assert window.session.state == SessionState.RUNNING
    for _ in range(3000):
        window.advance_by(0.1)
        if window.session.state not in (SessionState.RUNNING, SessionState.STOPPING):
            break
    assert window.session.state == SessionState.COMPLETED
    assert window.session.report.position_error < 0.03



def test_stop_button_stops_a_running_car(rig, qapp, scans):
    window, panel = rig
    bar = panel.drive_bar
    find_and_click_slot(window, panel, qapp, scans, index=0)
    bar.btn_plan.click()
    wait_plan(window, qapp)
    bar.refresh()                                                # timer 200 ms của thanh lái bật nút Thực hiện
    bar.btn_run.click()
    window.advance_by(1.0)
    bar.refresh(force=True)
    assert window.session.state == SessionState.RUNNING and bar.btn_stop.isEnabled()
    bar.btn_stop.click()
    for _ in range(100):
        window.advance_by(0.1)
        if window.session.state not in (SessionState.RUNNING, SessionState.STOPPING):
            break
    assert window.session.state == SessionState.STOPPED
    bar.refresh(force=True)
    assert bar.btn_find.isEnabled() and not bar.btn_run.isEnabled()


def test_drag_rotates_without_picking_and_click_does_not_drop_the_preset(rig, qapp):
    window, panel = rig
    canvas = panel.schematic
    picked = []
    canvas.on_slot_clicked = picked.append
    manual = []
    canvas.on_manual_view = lambda: manual.append(1)
    start = QPointF(500, 300)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start.toPoint())
    QTest.mouseMove(canvas, (start + QPointF(60, 0)).toPoint())
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=(start + QPointF(60, 0)).toPoint())
    assert manual and not picked                                 # kéo: xoay, không chọn ô
    manual.clear()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=start.toPoint())
    assert not manual                                            # bấm: không bỏ góc nhìn đặt sẵn
