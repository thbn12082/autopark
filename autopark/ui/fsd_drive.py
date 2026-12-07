"""Lái từ tab FSD beta (thêm 07/12/2026): chọn ô đỗ ngay trên sơ đồ FSD, tính đường và cho xe chạy.

```
Tab FSD beta (trang Quan sát xe)                      Trang Đỗ xe (MainWindow / BenchWindow)
  FsdDriveBar: Bản đồ LiDAR… · Tìm ô đỗ · Tính đường · Thực hiện · DỪNG ──► ParkingBridge ──► find_slots / slot_picker.pick / plan /
  sơ đồ: ô + đường (hệ xe), bấm ô ──────────────────────┘                    run / stop  ──► Session ──► VehicleLink
```

Chỉ dữ liệu THẬT của xe (sửa 07/12/2026): "Tìm ô đỗ" lấy các vòng C1 xe vừa gửi lên (xe đứng yên, ~6 s), ghi thành
bản ghi trong runs/lidar_pi/fsd/, dựng bản đồ rồi tìm ô trên đó (`application/lidar_real_parking.py`); "Bản đồ LiDAR…"
nạp bản ghi C1 đã có. Sa bàn mẫu của trang Đỗ xe (vật cản vẽ tay) KHÔNG vẽ lên tab này, và Tính đường / Thực hiện chỉ
mở khi phiên đang dùng bản đồ thật. Không có phiên thứ hai: cầu nối gọi đúng các hàm của trang Đỗ xe, nên mọi chốt an toàn (kiểm START, chạy thử bằng xe
ảo, readiness, định vị, lệnh có hạn, ToF) giữ nguyên, và Đỗ xe với FSD luôn cùng một trạng thái. Trang Đỗ xe phải được
dựng (shell dựng nó khi FSD cần, không chuyển trang). Ô đỗ và đường được đổi sang hệ xe theo tư thế xe của phiên (đang chạy:
tư thế xe của thế giới chạy; còn lại: điểm xuất phát) rồi vẽ lên sơ đồ CPU; cảnh 3DGS chưa vẽ lớp này.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from autopark.domain.types import Pose
from autopark.ui.lidar_schematic import PlanOverlay

REFRESH_MS = 200


@dataclass(frozen=True)
class DriveSnapshot:
    state: str                     # SessionState.value
    label: str                     # chữ trạng thái ngắn cho người lái
    slots: tuple                   # ((chỉ số, góc (4, 2) hệ bản đồ), ...)
    chosen: int | None
    path: tuple                    # ((điểm (N, 2) hệ bản đồ, hướng), ...)
    obstacles: tuple               # (góc (4, 2) hệ bản đồ, ...)
    pose: tuple | None             # (x, y, yaw) hệ bản đồ của xe
    can_find: bool
    can_plan: bool
    can_run: bool
    can_stop: bool

    def key(self):
        def r(a):
            return tuple(np.round(np.asarray(a, float), 4).ravel())
        return (self.state, self.label, tuple((i, r(c)) for i, c in self.slots), self.chosen,
                tuple((r(p), d) for p, d in self.path), tuple(r(c) for c in self.obstacles),
                None if self.pose is None else r(self.pose),
                self.can_find, self.can_plan, self.can_run, self.can_stop)


def to_vehicle_frame(points, pose) -> np.ndarray:
    """Điểm hệ bản đồ (N, 2) → hệ xe tại `pose` (x, y, yaw)."""
    xy = np.asarray(points, np.float64).reshape(-1, 2)
    c, s = math.cos(pose[2]), math.sin(pose[2])
    d = xy - np.array(pose[:2], np.float64)
    return np.column_stack((c * d[:, 0] + s * d[:, 1], -s * d[:, 0] + c * d[:, 1]))


def save_live_recording(scans, root=None) -> "Path":
    """Ghi các vòng C1 nhận từ xe thành bản ghi .npz (cùng định dạng ghi ở trang Quan sát xe), để bản đồ đỗ xe
    dựng đúng một lối với bản ghi và để xem lại sau."""
    from datetime import datetime
    from pathlib import Path
    from autopark.application.lidar_mapping import RECORD_ROOT
    from autopark.lidar.recording import ScanRecorder, default_meta
    folder = Path(root) if root is not None else RECORD_ROOT / "fsd"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"c1_dung_yen_{datetime.now():%Y%m%d_%H%M%S_%f}.npz"
    rec = ScanRecorder(path, default_meta("pi_lidar", device="fsd_live", note="Tìm ô đỗ trên tab FSD"))
    for scan in scans:
        rec.add(scan)
    rec.close()
    return rec.path


class ParkingBridge:
    """Điều khiển phiên của trang Đỗ xe từ tab FSD. `window` là MainWindow (hay BenchWindow) đã dựng."""

    def __init__(self, window):
        self.window = window

    # ---- trạng thái ---------------------------------------------------------------------------------------------
    def _pose(self, session) -> Pose | None:
        from autopark.application.session import SessionState
        world = getattr(session, "world", None)
        if session.state in (SessionState.RUNNING, SessionState.STOPPING) and world is not None:
            return world.state.pose
        return session.scenario.start

    def snapshot(self) -> DriveSnapshot:
        """Chỉ dữ liệu THẬT của xe (07/12/2026, theo yêu cầu người dùng): ô, đường và nút lập/chạy chỉ có khi phiên Đỗ
        xe đang dùng bản đồ dựng từ vòng C1 của xe (hay bản ghi C1). Sa bàn mẫu của trang Đỗ xe không vẽ lên đây."""
        from autopark.application.session import EDITABLE_STATES, SessionState
        w = self.window
        session, picker = w.session, w.slot_picker
        st = session.state
        real = picker.active_real_map() if hasattr(picker, "active_real_map") else None
        slots, path = (), ()
        if real is not None:
            slots = tuple((i, np.asarray(c.slot.corners(), np.float64)) for i, c in enumerate(picker.candidates))
            traj = session.trajectory if st != SessionState.EDITING else None
            if traj is not None and getattr(traj, "valid", True) and traj.points:
                for a, b in traj.segments:
                    pts = traj.points[a:b + 1]
                    if len(pts) >= 2:
                        path += ((np.array([[p.pose.x, p.pose.y] for p in pts], np.float64), pts[0].direction),)
        pose = self._pose(session)
        editable = st in EDITABLE_STATES
        after = st in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT)
        if getattr(picker, "_map_future", None) is not None:
            label = "Đang dựng bản đồ từ LiDAR của xe…"
        elif picker.busy:
            label = "Đang tìm ô đỗ…"
        elif real is None and (editable or after):
            label = "Xe đứng yên, C1 đang quét → bấm Tìm ô đỗ"
        elif st == SessionState.EDITING and not picker.candidates:
            label = "Không thấy ô trống: đặt xe đối diện dãy khe rồi Tìm ô đỗ lại"
        elif st == SessionState.EDITING and picker.chosen is None:
            label = f"Tìm được {len(picker.candidates)} ô · bấm một ô trên sơ đồ"
        elif st == SessionState.EDITING:
            label = f"Đã chọn ô {picker.chosen + 1} · bấm Tính đường"
        elif st == SessionState.READY:
            traj = session.trajectory
            label = (f"Đường {traj.length:.2f} m · {traj.n_cusps} lần đổi chiều · bấm Thực hiện"
                     if traj is not None else "Sẵn sàng")
        else:
            label = st.label
        return DriveSnapshot(
            state=st.value, label=label, slots=slots, chosen=picker.chosen if real is not None else None, path=path,
            obstacles=(),                        # môi trường là điểm LiDAR thật của sơ đồ, không vẽ hộp vật cản
            pose=None if pose is None else (pose.x, pose.y, pose.yaw),
            can_find=(editable or after) and not picker.busy,
            can_plan=editable and not picker.busy and real is not None and picker.chosen is not None,
            can_run=st == SessionState.READY and real is not None,
            can_stop=st in (SessionState.PLANNING, SessionState.PREPARING_PREVIEW, SessionState.PREVIEW,
                            SessionState.RUNNING, SessionState.STOPPING, SessionState.MANUAL))

    def overlay(self, snap: DriveSnapshot | None = None) -> PlanOverlay | None:
        snap = snap or self.snapshot()
        if snap.pose is None:
            return None
        slots = tuple((i, to_vehicle_frame(c, snap.pose)) for i, c in snap.slots)
        path = tuple((to_vehicle_frame(p, snap.pose), d) for p, d in snap.path)
        obstacles = tuple(to_vehicle_frame(c, snap.pose) for c in snap.obstacles)
        return PlanOverlay(slots=slots, chosen=snap.chosen, path=path, obstacles=obstacles)

    # ---- thao tác -----------------------------------------------------------------------------------------------
    def find_slots(self, scans, root=None) -> bool:
        """Vòng C1 thật của xe (đứng yên) → tệp bản ghi trong runs/lidar_pi/fsd/ → bản đồ → ô (luồng nền)."""
        if not scans:
            return False
        return self.load_recordings([save_live_recording(scans, root)])

    def load_recordings(self, paths) -> bool:
        """Bản ghi LiDAR C1 thật → bản đồ → sa bàn của trang Đỗ xe, rồi tự tìm ô (luồng nền)."""
        from autopark.application.session import SessionState
        w = self.window
        if w.session.state in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT):
            w._return_to_editing()
        return w.load_lidar_recordings(paths)

    def pick(self, index: int) -> bool:
        ok = self.window.slot_picker.pick(index)
        self.window.slot_picker.refresh()
        return ok

    def _real(self) -> bool:
        picker = self.window.slot_picker
        return hasattr(picker, "active_real_map") and picker.active_real_map() is not None

    def plan(self) -> None:
        if self._real():                     # không lập/chạy trên sa bàn mẫu từ tab xem xe thật
            self.window.plan()

    def run(self) -> None:
        if self._real():
            self.window.run()

    def stop(self) -> None:
        self.window.stop()

    def message(self) -> str:
        bar = self.window.statusBar()
        return bar.currentMessage() if bar is not None else ""


class FsdDriveBar(QFrame):
    """Thanh lái trên tab FSD. `provider()` trả trang Đỗ xe (hoặc None); `canvas` là sơ đồ CPU nhận lớp phủ."""

    def __init__(self, canvas, provider=None, parent=None):
        super().__init__(parent)
        self.setObjectName("presetBar")
        self.canvas = canvas
        self.provider = provider
        self.bridge: ParkingBridge | None = None
        self.scan_source = None                  # () -> (vòng C1 thật của xe, lý do không dùng được)
        self._notice: str | None = None
        self.record_root = None                  # None = runs/lidar_pi/fsd
        self._last_key = None
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(6)
        self.btn_map = QPushButton("Bản đồ LiDAR…")
        self.btn_map.setToolTip("Nạp bản ghi LiDAR C1 thật (.npz, xe đứng yên): dựng bản đồ rồi tìm ô trên đó")
        self.btn_find = QPushButton("Tìm ô đỗ")
        self.btn_plan = QPushButton("Tính đường")
        self.btn_run = QPushButton("Thực hiện")
        self.btn_stop = QPushButton("DỪNG")
        self.btn_stop.setObjectName("fsdStop")
        self.btn_stop.setStyleSheet("QPushButton#fsdStop { color: #ffdede; background: #7a2a2f; font-weight: 600; }"
                                    "QPushButton#fsdStop:disabled { color: #9a8a8a; background: #3a2a2c; }")
        self.status = QLabel("")
        self.status.setObjectName("fsdDriveStatus")
        self.status.setStyleSheet("QLabel#fsdDriveStatus { color: #dfeaf2; padding: 0 6px; }")
        self.status.setMinimumWidth(330)
        for button in (self.btn_map, self.btn_find, self.btn_plan, self.btn_run, self.btn_stop):
            button.setCheckable(False)
            row.addWidget(button)
        row.addWidget(self.status, 1)
        self.btn_map.clicked.connect(self._choose_recordings)
        self.btn_find.clicked.connect(self.find_live)
        self.btn_plan.clicked.connect(lambda: self._act("plan"))
        self.btn_run.clicked.connect(lambda: self._act("run"))
        self.btn_stop.clicked.connect(lambda: self._act("stop"))
        canvas.on_slot_clicked = self._slot_clicked
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        self.setVisible(False)

    def _bridge(self) -> ParkingBridge | None:
        if self.bridge is None and self.provider is not None:
            window = self.provider()
            if window is not None and hasattr(window, "slot_picker") and hasattr(window, "session"):
                self.bridge = ParkingBridge(window)
        return self.bridge

    def _act(self, name: str) -> None:
        self._notice = None
        bridge = self._bridge()
        if bridge is not None:
            getattr(bridge, name)()
            self.refresh(force=True)

    def find_live(self) -> bool:
        """Nút Tìm ô đỗ: bản đồ từ các vòng C1 mà xe vừa gửi lên (xe đứng yên)."""
        bridge = self._bridge()
        if bridge is None:
            return False
        scans, problem = self.scan_source() if self.scan_source is not None else ([], "Chưa nối nguồn LiDAR của xe")
        ok = False
        if problem is None:
            try:
                ok = bridge.find_slots(scans, self.record_root)
            except Exception as exc:  # noqa: BLE001 - ghi tệp lỗi: báo rõ
                problem = f"Không ghi được vòng LiDAR: {exc}"
        self._notice = problem
        self.refresh(force=True)
        return ok

    def _choose_recordings(self) -> None:
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        if self._bridge() is None:
            return
        start = Path.cwd() / "runs"
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn bản ghi LiDAR (mỗi tệp một chỗ đặt xe)",
                                                str(start if start.is_dir() else Path.cwd()), "Bản ghi LiDAR (*.npz)")
        if paths:
            self.load_recordings(paths)

    def load_recordings(self, paths) -> bool:
        self._notice = None
        bridge = self._bridge()
        ok = bridge is not None and bridge.load_recordings(paths)
        self.refresh(force=True)
        return ok

    def _slot_clicked(self, index: int) -> None:
        bridge = self._bridge()
        if bridge is not None and bridge._real() and bridge.pick(index):
            self.refresh(force=True)

    def refresh(self, force: bool = False) -> None:
        bridge = self._bridge()
        if bridge is None:
            if self.isVisible():
                self.setVisible(False)
            return
        if not self.isVisible():
            self.setVisible(True)
        snap = bridge.snapshot()
        key = (snap.key(), self._notice)
        if not force and key == self._last_key:
            return
        self._last_key = key
        self.btn_map.setEnabled(snap.can_find)
        self.btn_find.setEnabled(snap.can_find)
        self.btn_plan.setEnabled(snap.can_plan)
        self.btn_run.setEnabled(snap.can_run)
        self.btn_stop.setEnabled(snap.can_stop)
        self.status.setText(self._notice or snap.label)
        self.canvas.set_plan_overlay(bridge.overlay(snap))

    def shutdown(self) -> None:
        self.timer.stop()


__all__ = ["DriveSnapshot", "FsdDriveBar", "ParkingBridge", "save_live_recording", "to_vehicle_frame"]
