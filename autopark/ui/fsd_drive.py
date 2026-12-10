"""Điều khiển phiên C1 của Quan sát xe từ tab FSD 3D.

```
Tab FSD 3D (trang Quan sát xe)                      Fsd2DPanel (phiên C1 riêng)
  FsdDriveBar: Bản đồ LiDAR… · Tìm ô đỗ · Tính đường · Thực hiện · DỪNG ──► ParkingBridge ──► find_slots / slot_picker.pick / plan /
  sơ đồ: ô + đường (hệ xe), bấm ô ──────────────────────┘                    run / stop  ──► Session ──► VehicleLink
```

"Tìm ô đỗ" lấy các vòng C1 xe vừa gửi lên (xe đứng yên, ~6 s), ghi thành
bản ghi trong runs/lidar_pi/fsd/, dựng bản đồ rồi tìm ô trên đó (`application/lidar_real_parking.py`). Nút/API
"Bản đồ LiDAR…" nạp file chỉ dành cho luồng tương thích/standalone. FSD2D/3D trong Quan sát xe có live_only,
ẩn/từ chối nạp file và chỉ nhận nguồn pi_lidar. Sa bàn mẫu của trang Đỗ xe (vật cản vẽ tay) KHÔNG vẽ lên tab này,
và Tính đường / Thực hiện chỉ
mở khi phiên đang dùng bản đồ thật. Fsd2DPanel cấp provider cho FSD 3D: hai tab dùng chung phiên C1 của Quan sát xe,
độc lập với Session của trang Đỗ xe mô phỏng. Cầu nối gọi các thao tác kế thừa từ MainWindow/BenchWindow, giữ các
chốt kiểm START, chạy thử, readiness, định vị, lệnh có hạn và ToF. Ô đỗ và đường đổi sang hệ xe tại tư thế hiện tại;
khi xem trước hoặc chạy SIM trên bản đồ C1, khung cảm biến vẫn bám xe thật đứng yên. Cảnh 3DGS chưa vẽ lớp đường này.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from autopark.domain.types import ParkingMode, Pose, wrap_angle
from autopark.ui.lidar_schematic import PlanOverlay
from autopark.ui import theme

REFRESH_MS = 200
MODE_LABELS = {"reverse_in": "Lùi vào", "head_in": "Tiến vào", "parallel": "Song song"}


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
    mode: str | None = None
    modes: tuple = ()
    goal: tuple | None = None     # Goal in map coordinates, never the map's unselected placeholder.
    goal_source: str | None = None
    can_edit: bool = False
    can_preview: bool = False
    can_prepare: bool = False
    run_label: str = "Bắt đầu"
    drive_note: str = ""
    simulated_vehicle: tuple | None = None

    def key(self, *, include_motion=True):
        # Geometry tuples are cached by ParkingBridge. Do not flatten/hash every path point each GUI tick.
        return (self.state, self.label, id(self.slots), self.chosen, id(self.path), id(self.obstacles), self.pose,
                self.can_find, self.can_plan, self.can_run, self.can_stop, self.mode, self.modes, self.goal,
                self.goal_source, self.can_edit, self.can_preview, self.can_prepare, self.run_label, self.drive_note,
                self.simulated_vehicle if include_motion else None)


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
    """Điều khiển phiên C1 từ FSD 3D; provider hiện tại là Fsd2DPanel kế thừa BenchWindow."""

    def __init__(self, window):
        self.window = window
        self._slots_key = None
        self._slots = ()
        self._path_key = None
        self._path = ()
        self._overlay_key = None
        self._overlay = None
        self._geometry_key = None
        self._geometry = ((), (), ())
        self._goal_context = None
        self._observed_goal = None

    def _selection(self, real):
        """Track deliberate goal edits, including edits made in the FSD 2D workspace.

        `_fsd_manual_goal` is a window-level marker (real map, scenario, pose), so a rebuilt FSD bar keeps it.
        A new map's default goal is never treated as an explicit request to plan.
        """
        session, picker = self.window.session, self.window.slot_picker
        goal = session.scenario.goal.pose
        context = (id(real), id(session.scenario))
        index = picker.chosen if real is not None else None
        mode, modes = None, ()
        if index is not None and 0 <= index < len(picker.candidates):
            candidate = picker.candidates[index]
            modes = tuple(ParkingMode(m).value for m in candidate.modes)
            if modes:
                mode = modes[picker.mode_index % len(modes)]
                expected = candidate.goal_pose(session.cfg, ParkingMode(mode), session.scenario.start.yaw)
                if goal != expected:
                    index, mode, modes = None, None, ()
            else:
                index = None
        else:
            index = None
        if real is not None and context == self._goal_context and goal != self._observed_goal and index is None:
            self.window._fsd_manual_goal = (real, session.scenario, goal)
        self._goal_context, self._observed_goal = context, goal
        marker = getattr(self.window, "_fsd_manual_goal", None)
        manual = (real is not None and marker is not None and marker[0] is real
                  and marker[1] is session.scenario and marker[2] == goal)
        if index is not None:
            self.window._fsd_manual_goal = None
        source = "slot" if index is not None else "manual" if manual else None
        return index, mode, modes, source, (goal.x, goal.y, goal.yaw) if source else None

    # ---- trạng thái ---------------------------------------------------------------------------------------------
    def _pose(self, session) -> Pose | None:
        from autopark.application.session import SessionState
        from autopark.application.vehicle_link import DriveMode
        # Scans still describe the real stationary car while a virtual car moves.
        if session.drive_mode == DriveMode.SIM or session.state == SessionState.PREVIEW:
            return session.scenario.start
        world = getattr(session, "world", None)
        if session.state in (SessionState.RUNNING, SessionState.STOPPING, SessionState.STOPPED,
                             SessionState.COMPLETED, SessionState.FAULT) and world is not None:
            return world.state.pose
        return session.scenario.start

    def _simulated_vehicle(self, session):
        from autopark.application.session import SessionState
        from autopark.application.vehicle_link import DriveMode
        preview = session.preview
        if session.state == SessionState.PREVIEW and preview is not None and preview.states:
            index = min(self.window._preview_index, len(preview.states) - 1)
            pose = preview.states[index].pose
        elif (session.drive_mode == DriveMode.SIM and session.world is not None
              and session.state in (SessionState.RUNNING, SessionState.STOPPING, SessionState.STOPPED,
                                    SessionState.COMPLETED, SessionState.FAULT)):
            pose = session.world.state.pose
        else:
            return None
        return pose.x, pose.y, pose.yaw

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
            slots_key = (id(real), tuple(c.slot for c in picker.candidates))
            if slots_key != self._slots_key:
                self._slots_key = slots_key
                self._slots = tuple((i, np.asarray(c.slot.corners(), np.float64))
                                    for i, c in enumerate(picker.candidates))
            slots = self._slots
            traj = session.trajectory if st != SessionState.EDITING else None
            path_key = (id(traj), session.plan_version, getattr(traj, "valid", True))
            if path_key != self._path_key:
                self._path_key, self._path = path_key, ()
                if traj is not None and getattr(traj, "valid", True) and traj.points:
                    for a, b in traj.segments:
                        pts = traj.points[a:b + 1]
                        if len(pts) >= 2:
                            self._path += ((np.array([[p.pose.x, p.pose.y] for p in pts], np.float64), pts[0].direction),)
            path = self._path
        chosen, mode, modes, source, goal = self._selection(real)
        pose = self._pose(session)
        editable = st in EDITABLE_STATES
        can_edit = editable and not picker.busy and real is not None
        after = st in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT)
        if getattr(picker, "_map_future", None) is not None:
            label = "Đang dựng bản đồ từ LiDAR của xe…"
        elif picker.busy:
            label = "Đang tìm ô đỗ…"
        elif real is None and (editable or after):
            label = "Giữ xe đứng yên, rồi tìm ô đỗ từ LiDAR."
        elif st == SessionState.EDITING and source == "manual":
            label = "Đã đặt đích gần · bấm Tính đường"
        elif st == SessionState.EDITING and not picker.candidates:
            label = "Kéo xe đích để đặt vị trí · kéo tay nắm để xoay"
        elif st == SessionState.EDITING and chosen is None:
            label = f"Tìm được {len(picker.candidates)} ô · chọn ô hoặc kéo / xoay xe đích"
        elif st == SessionState.EDITING:
            label = f"Đã chọn ô {chosen + 1} · {MODE_LABELS[mode]} · bấm Tính đường"
        elif st == SessionState.READY:
            traj = session.trajectory
            label = (f"Đường {traj.length:.2f} m · {traj.n_cusps} lần đổi chiều"
                     if traj is not None else "Sẵn sàng")
        else:
            label = st.label
        result = session.plan_result
        if real is not None and editable and result is not None and not result.ok:
            label = f"Chưa có đường: {result.message}"
        from autopark.application.vehicle_link import DriveMode
        simulation = session.drive_mode == DriveMode.SIM
        observing = session.drive_mode == DriveMode.OBSERVE
        note = ("Bản đồ LiDAR tương đối: tính đường / xem trước bằng xe ảo. "
                "Chạy xe thật vẫn cần bản đồ định vị đủ điều kiện, readiness và kiểm START.") if real is not None else ""
        return DriveSnapshot(
            state=st.value, label=label, slots=slots, chosen=chosen, path=path,
            obstacles=(),                        # môi trường là điểm LiDAR thật của sơ đồ, không vẽ hộp vật cản
            pose=None if pose is None else (pose.x, pose.y, pose.yaw),
            can_find=(editable or after) and not picker.busy,
            can_plan=can_edit and source is not None,
            can_run=st == SessionState.READY and not picker.busy and real is not None,
            can_stop=st in (SessionState.PLANNING, SessionState.PREPARING_PREVIEW, SessionState.PREVIEW,
                            SessionState.RUNNING, SessionState.STOPPING, SessionState.MANUAL),
            mode=mode, modes=modes, goal=goal, goal_source=source, can_edit=can_edit,
            can_preview=st == SessionState.READY and not picker.busy and real is not None,
            can_prepare=can_edit and callable(getattr(w, "prepare_real_parking", None)),
            run_label="Chạy xe ảo" if simulation else "Quan sát" if observing else "Yêu cầu START",
            drive_note=note, simulated_vehicle=self._simulated_vehicle(session) if real is not None else None)

    def overlay(self, snap: DriveSnapshot | None = None) -> PlanOverlay | None:
        snap = snap or self.snapshot()
        if snap.pose is None:
            return None
        session, picker = self.window.session, self.window.slot_picker
        real = picker.active_real_map() if hasattr(picker, "active_real_map") else None
        draft, context = None, None
        if real is not None:
            scenario = session.scenario
            target = getattr(scenario.goal, "pose", None) or scenario.start
            target_pose = (target.x, target.y, target.yaw)
            # This identity also lets the canvas cancel a drag when its map, frame,
            # configuration or authoritative target changes. A draft is display only.
            source_context = getattr(self.window, "goal_source_context", lambda: None)()
            context = (id(real), id(scenario), id(session.cfg), snap.pose, target_pose,
                       scenario.bounds, source_context)
            if snap.goal is None:
                draft = target_pose
        key = (id(snap.slots), id(snap.path), id(snap.obstacles), snap.pose, snap.chosen, snap.goal,
               snap.simulated_vehicle, draft, context)
        if key == self._overlay_key:
            return self._overlay
        geometry_key = (id(snap.slots), id(snap.path), id(snap.obstacles), snap.pose)
        if geometry_key != self._geometry_key:
            self._geometry_key = geometry_key
            self._geometry = (tuple((i, to_vehicle_frame(c, snap.pose)) for i, c in snap.slots),
                              tuple((to_vehicle_frame(p, snap.pose), d) for p, d in snap.path),
                              tuple(to_vehicle_frame(c, snap.pose) for c in snap.obstacles))
        slots, path, obstacles = self._geometry
        goal = None
        if snap.goal is not None:
            x, y = to_vehicle_frame([snap.goal[:2]], snap.pose)[0]
            goal = (float(x), float(y), wrap_angle(snap.goal[2] - snap.pose[2]))
        draft_goal = None
        if draft is not None:
            x, y = to_vehicle_frame([draft[:2]], snap.pose)[0]
            draft_goal = (float(x), float(y), wrap_angle(draft[2] - snap.pose[2]))
        simulated_vehicle = None
        if snap.simulated_vehicle is not None:
            x, y = to_vehicle_frame([snap.simulated_vehicle[:2]], snap.pose)[0]
            simulated_vehicle = (float(x), float(y), wrap_angle(snap.simulated_vehicle[2] - snap.pose[2]))
        self._overlay_key = key
        self._overlay = PlanOverlay(slots=slots, chosen=snap.chosen, path=path, obstacles=obstacles, goal=goal,
                                    simulated_vehicle=simulated_vehicle, draft_goal=draft_goal,
                                    goal_context=context)
        return self._overlay

    # ---- thao tác -----------------------------------------------------------------------------------------------
    def find_slots(self, scans, root=None) -> bool:
        """Vòng C1 thật của xe (đứng yên) → tệp bản ghi trong runs/lidar_pi/fsd/ → bản đồ → ô (luồng nền)."""
        if not self.snapshot().can_find or not scans:
            return False
        live_loader = getattr(self.window, "load_live_scans", None)
        if callable(live_loader):
            from autopark.application.session import SessionState
            if self.window.session.state in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT):
                self.window._return_to_editing()
            return live_loader(scans, root)
        return self.load_recordings([save_live_recording(scans, root)])

    def load_recordings(self, paths) -> bool:
        """Bản ghi LiDAR C1 thật → bản đồ → sa bàn của trang Đỗ xe, rồi tự tìm ô (luồng nền)."""
        from autopark.application.session import SessionState
        w = self.window
        if getattr(w, "live_only", False):
            return False
        if not self.snapshot().can_find or not paths:
            return False
        if w.session.state in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT):
            w._return_to_editing()
        return w.load_lidar_recordings(paths)

    def pick(self, index: int, mode: ParkingMode | str | None = None) -> bool:
        if not self.snapshot().can_edit:
            return False
        ok = self.window.slot_picker.pick(index, mode)
        if ok:
            self.window._fsd_manual_goal = None
        self.window.slot_picker.refresh()
        return ok

    def set_goal(self, x_vehicle_m: float, y_vehicle_m: float, yaw_vehicle_rad: float) -> bool:
        """Place a deliberate vehicle-frame goal through the existing Session edit path."""
        snap = self.snapshot()
        if not snap.can_edit or snap.pose is None:
            return False
        try:
            x, y, yaw = (float(v) for v in (x_vehicle_m, y_vehicle_m, yaw_vehicle_rad))
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(v) for v in (x, y, yaw)):
            return False
        c, s = math.cos(snap.pose[2]), math.sin(snap.pose[2])
        goal = Pose(snap.pose[0] + c * x - s * y, snap.pose[1] + s * x + c * y,
                    wrap_angle(snap.pose[2] + yaw))
        session, picker = self.window.session, self.window.slot_picker
        if not session.scenario.bounds.contains_point(goal.x, goal.y):
            return False
        applied = False

        def edit():
            nonlocal applied
            session.set_goal_pose(goal)
            picker.chosen = None
            picker.mode_index = 0
            for item in picker.items:
                item.set_chosen(False)
            self.window._fsd_manual_goal = (picker.active_real_map(), session.scenario, goal)
            applied = True

        self.window._edit(edit)
        return applied

    def plan(self) -> None:
        if self.snapshot().can_plan:
            self.window.plan()

    def preview(self) -> None:
        if self.snapshot().can_preview:
            self.window.preview()

    def prepare_real_parking(self) -> None:
        if self.snapshot().can_prepare:
            self.window.prepare_real_parking()

    def run(self) -> None:
        if self.snapshot().can_run:
            self.window.run()

    def stop(self) -> None:
        if self.snapshot().can_stop:
            self.window.stop()

    def message(self) -> str:
        bar = self.window.statusBar()
        return bar.currentMessage() if bar is not None else ""


class FsdDriveBar(QFrame):
    """Thanh lái trên tab FSD. `provider()` trả trang Đỗ xe (hoặc None); `canvas` là sơ đồ CPU nhận lớp phủ."""

    def __init__(self, canvas, provider=None, parent=None):
        super().__init__(parent)
        self.setObjectName("fsdDriveBar")
        self.setStyleSheet(f"QFrame#fsdDriveBar {{ background: {theme.SURFACE}; "
                          f"border: 1px solid {theme.BORDER_SOFT}; border-radius: 14px; }}"
                          "QFrame#fsdDriveBar QPushButton {padding:6px 9px;min-height:17px;font-size:12px;border-radius:9px;}"
                          "QFrame#fsdDriveBar QComboBox {padding:5px 9px;min-height:18px;font-size:12px;}")
        self.canvas = canvas
        self.provider = provider
        self.bridge: ParkingBridge | None = None
        self._motion_source = None
        self.scan_source = None                  # () -> (vòng C1 thật của xe, lý do không dùng được)
        self._notice: str | None = None
        self.record_root = None                  # None = runs/lidar_pi/fsd
        self._last_key = None
        self._controls_key = None
        self._vehicle_cfg = None
        self.external_stop = False
        self._compact = None
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(10, 7, 10, 7)
        self._layout.setSpacing(4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.heading = QWidget()
        heading = QHBoxLayout(self.heading); heading.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Đích đỗ"); title.setStyleSheet("font-size:17px;font-weight:600")
        self.mode_badge = QLabel("MÔ PHỎNG")
        self.mode_badge.setStyleSheet("color:#a7bad1;font-size:10px;padding:5px;background:#1c2c40;border-radius:5px")
        heading.addWidget(title); heading.addStretch(); heading.addWidget(self.mode_badge)
        self._layout.addWidget(self.heading)
        self.body = QWidget()
        self.body_grid = QGridLayout(self.body)
        self.body_grid.setContentsMargins(0, 0, 0, 0); self.body_grid.setSpacing(9)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        self.scroll.setStyleSheet("QScrollArea {border:0;background:transparent;} QScrollArea > QWidget > QWidget {background:transparent;}")
        self._layout.addWidget(self.scroll, 1)
        self.btn_map = QPushButton("Nạp bản ghi…")
        self.btn_map.setToolTip("Nạp bản ghi LiDAR C1 (.npz): dựng bản đồ và tìm ô")
        self.btn_find = QPushButton("Cập nhật bản đồ")
        self.btn_find.setToolTip("Dựng lại bản đồ và tìm ô từ các vòng C1 mới khi xe đứng yên")
        self.btn_plan = QPushButton("Tính đường")
        self.btn_preview = QPushButton("Xem trước")
        self.btn_run = QPushButton("Bắt đầu")
        self.btn_prepare = QPushButton("Chuẩn bị xe thật")
        self.btn_prepare.setToolTip("Mở bước chuẩn bị xe thật; giữ mọi điều kiện START của phiên")
        self.btn_stop = QPushButton("DỪNG")
        self.btn_stop.setObjectName("fsdStop"); self.btn_stop.setEnabled(False)
        self.btn_stop.setMinimumSize(104, 40)
        self.btn_stop.setStyleSheet("QPushButton#fsdStop {color:#fff0f1;background:#87313c;border:1px solid #b95762;font-weight:600;}"
                                    "QPushButton#fsdStop:disabled {color:#8f8590;background:#30252c;border:1px solid #45323d;}")
        self.status = QLabel("")
        self.status.setObjectName("fsdDriveStatus"); self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#d5e2f1;font-size:12px;padding:5px 0;")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.combo_slot = QComboBox(); self.combo_slot.setMinimumWidth(0)
        self.combo_slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_slot.setMinimumContentsLength(8)
        self.combo_slot.setToolTip("Chọn ô trên bản đồ; đồng bộ với trang Đỗ xe")
        self.combo_mode = QComboBox(); self.combo_mode.setMinimumWidth(0)
        self.combo_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo_mode.setMinimumContentsLength(8)
        self.combo_mode.setToolTip("Các kiểu đỗ phù hợp với ô đang chọn")
        self.slot_label, self.mode_label = QLabel("Ô muốn đỗ"), QLabel("Kiểu đỗ")
        for label in (self.slot_label, self.mode_label):label.setStyleSheet("color:#91a8c0;font-size:11px")
        self.btn_goal = QPushButton("Đặt đích trên cảnh")
        self.btn_goal.setCheckable(True)
        self.btn_goal.setToolTip("Bấm vị trí tâm trục sau, kéo theo hướng đầu xe")
        self.map_note = QLabel("Bản đồ tương đối · cần hiệu chuẩn")
        self.map_note.setWordWrap(True); self.map_note.setStyleSheet("color:#edbc7b;font-size:11px;")
        self.details_button = QPushButton("Thông tin bản đồ")
        self.details_button.setCheckable(True)
        self.details_button.setStyleSheet("border:0;text-align:left;padding:3px 0;color:#9db8d6;font-size:11px;")
        self.drive_note = QLabel(); self.drive_note.setWordWrap(True)
        self.drive_note.setStyleSheet("color:#92a9c2;font-size:11px;")
        self.drive_note.setVisible(False)
        self.details_button.toggled.connect(self.drive_note.setVisible)
        self.action_box = QWidget()
        self.btn_prepare.setParent(self.action_box)
        self.actions = QGridLayout(self.action_box)
        self.actions.setContentsMargins(0, 0, 0, 0); self.actions.setSpacing(7)
        self._layout.addWidget(self.action_box)
        self._layout.addWidget(self.status)
        # Retain the old attributes and handlers for callers, but no inspector is shown.
        for widget in (self.combo_slot, self.combo_mode, self.slot_label, self.mode_label,
                       self.btn_goal, self.map_note, self.details_button, self.drive_note):
            widget.setParent(self.body)
            widget.hide()
        self.heading.hide()
        self.scroll.hide()
        for button in (self.btn_map, self.btn_find, self.btn_plan, self.btn_preview, self.btn_run,
                       self.btn_prepare, self.btn_goal):
            button.setMinimumHeight(34)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.set_compact(False)
        self.btn_map.clicked.connect(self._choose_recordings)
        self.btn_find.clicked.connect(self.find_live)
        self.btn_plan.clicked.connect(lambda: self._act("plan"))
        self.btn_preview.clicked.connect(lambda: self._act("preview"))
        self.btn_run.clicked.connect(lambda: self._act("run"))
        self.btn_prepare.clicked.connect(lambda: self._act("prepare_real_parking"))
        self.btn_stop.clicked.connect(lambda: self._act("stop"))
        self.combo_slot.currentIndexChanged.connect(self._slot_selected)
        self.combo_mode.currentIndexChanged.connect(self._mode_selected)
        self.btn_goal.toggled.connect(self._goal_toggled)
        canvas.on_slot_clicked = self._slot_clicked
        canvas.on_goal_selected = self._goal_selected
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        self.setVisible(False)

    def move_stop_to(self, layout):
        self.actions.removeWidget(self.btn_stop)
        self.external_stop = True
        layout.addWidget(self.btn_stop)
        self.btn_stop.show()
        self.set_compact(True)

    def set_compact(self, compact: bool):
        """Keep a bottom action strip at every width; the old inspector mode is retired."""
        live_only = self.bridge is not None and getattr(self.bridge.window, "live_only", False)
        prepare = self.bridge is not None and callable(getattr(self.bridge.window, "prepare_real_parking", None))
        short_label = self.width() < 780
        self.btn_map.setText("Bản ghi…")
        self.btn_find.setText("Làm mới C1" if short_label else "Cập nhật bản đồ")
        buttons = ([] if live_only else [self.btn_map]) + [self.btn_find, self.btn_plan,
                                                        self.btn_preview, self.btn_run]
        if prepare:
            buttons.append(self.btn_prepare)
        if not self.external_stop:
            buttons.append(self.btn_stop)
        preferred = max(max(button.minimumWidth(), button.fontMetrics().horizontalAdvance(button.text()) + 24)
                        for button in buttons)
        fit = max(1, (self.width() - 20 + self.actions.spacing()) // (preferred + self.actions.spacing()))
        rows = math.ceil(len(buttons) / fit)
        columns = math.ceil(len(buttons) / rows)
        mode = (columns, short_label, live_only, prepare, self.external_stop)
        if getattr(self, "_compact_mode", None) == mode:
            return
        self._compact_mode, self._compact = mode, True
        self.btn_map.setVisible(not live_only)
        self.btn_prepare.setVisible(prepare)
        while self.actions.count(): self.actions.takeAt(0)
        for col in range(7):
            self.actions.setColumnStretch(col, 0)
        for i, button in enumerate(buttons):
            self.actions.addWidget(button, i // columns, i % columns)
            self.actions.setColumnStretch(i % columns, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._compact is not None:
            self.set_compact(self._compact)

    def _bridge(self) -> ParkingBridge | None:
        if self.bridge is None and self.provider is not None:
            window = self.provider()
            if window is not None and hasattr(window, "slot_picker") and hasattr(window, "session"):
                self.bridge = ParkingBridge(window)
                self.disconnect_motion()
                signal = getattr(window, "motion_updated", None)
                if signal is not None:
                    signal.connect(self._refresh_motion)
                    self._motion_source = window
        return self.bridge

    def disconnect_motion(self) -> None:
        if self._motion_source is not None:
            try:
                self._motion_source.motion_updated.disconnect(self._refresh_motion)
            except (RuntimeError, TypeError):
                pass  # The owning window may have already been destroyed.
            self._motion_source = None

    def _refresh_motion(self) -> None:
        # The same simulation/preview tick moves both views. Hidden 3D does no
        # animation work; the existing slow timer still keeps controls current.
        if self.canvas.isVisible():
            self.refresh()

    def _act(self, name: str) -> None:
        self._notice = None
        bridge = self._bridge()
        if bridge is not None:
            getattr(bridge, name)()
            self.refresh(force=True)

    def find_live(self) -> bool:
        """Nút Tìm ô đỗ: bản đồ từ các vòng C1 mà xe vừa gửi lên (xe đứng yên)."""
        bridge = self._bridge()
        if bridge is None or not bridge.snapshot().can_find:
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
        bridge = self._bridge()
        if bridge is None or getattr(bridge.window,"live_only",False) or not bridge.snapshot().can_find:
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
        if bridge is None:
            return
        snap = bridge.snapshot()
        if not snap.can_edit or not 0 <= index < len(bridge.window.slot_picker.candidates):
            return
        modes = bridge.window.slot_picker.candidates[index].modes
        # Scene and combo selection are deterministic. Cycling remains available to Parking tab callers of pick(i).
        mode = snap.mode if snap.mode is not None and ParkingMode(snap.mode) in modes else modes[0] if modes else None
        if mode is not None and bridge.pick(index, mode):
            self._notice = None
            self.btn_goal.setChecked(False)
        self.refresh(force=True)

    def _slot_selected(self, row: int) -> None:
        index = self.combo_slot.itemData(row)
        if index is not None:
            self._slot_clicked(index)
        else:
            self.refresh(force=True)

    def _mode_selected(self, row: int) -> None:
        bridge = self._bridge()
        if bridge is not None:
            snap = bridge.snapshot()
            mode = self.combo_mode.itemData(row)
            if snap.chosen is not None and mode in snap.modes:
                bridge.pick(snap.chosen, mode)
            self.refresh(force=True)

    def _goal_toggled(self, enabled: bool) -> None:
        bridge = self._bridge()
        allowed = bridge is not None and bridge.snapshot().can_edit
        self.canvas.set_goal_mode(bool(enabled and allowed))
        if enabled and not allowed:
            self.btn_goal.setChecked(False)

    def _goal_selected(self, x_vehicle_m: float, y_vehicle_m: float, yaw_vehicle_rad: float) -> None:
        bridge = self._bridge()
        shown = self.canvas.plan_overlay
        current = bridge.overlay() if bridge is not None else None
        # A map/config/target can change between the last GUI tick and mouse release.
        same_context = (shown is not None and current is not None
                        and shown.goal_context == current.goal_context)
        if same_context and bridge.set_goal(x_vehicle_m, y_vehicle_m, yaw_vehicle_rad):
            self._notice = None
            self.btn_goal.setChecked(False)
        self.refresh(force=True)

    def _sync_selectors(self, snap: DriveSnapshot) -> None:
        key = (tuple(i for i, _ in snap.slots), snap.chosen, snap.modes, snap.mode, snap.goal_source)
        self.combo_slot.blockSignals(True)
        self.combo_mode.blockSignals(True)
        try:
            if key != self._controls_key:
                self._controls_key = key
                self.combo_slot.clear()
                self.combo_slot.addItem("Đích gần" if snap.goal_source == "manual" else "Chọn ô…", None)
                self.combo_slot.model().item(0).setEnabled(False)
                for index, _ in snap.slots:
                    self.combo_slot.addItem(f"Ô {index + 1}", index)
                self.combo_mode.clear()
                for mode in snap.modes:
                    self.combo_mode.addItem(MODE_LABELS[mode], mode)
            # Restore authoritative values even after a rejected choice whose snapshot key did not change.
            self.combo_slot.setCurrentIndex(max(0, self.combo_slot.findData(snap.chosen)))
            self.combo_mode.setPlaceholderText("Theo hướng đã đặt" if snap.goal_source == "manual" else "Chọn ô trước")
            self.combo_mode.setCurrentIndex(self.combo_mode.findData(snap.mode))
        finally:
            self.combo_slot.blockSignals(False)
            self.combo_mode.blockSignals(False)

    def refresh(self, force: bool = False) -> None:
        bridge = self._bridge()
        if bridge is None:
            if self.isVisible():
                self.setVisible(False)
            self.btn_stop.setEnabled(False)
            self.canvas.set_goal_editable(False)
            self.canvas.set_goal_mode(False)
            self.canvas.set_plan_overlay(None)
            self._last_key = None
            return
        if not self.isVisible():
            self.setVisible(True)
        cfg = bridge.window.session.cfg
        if cfg is not self._vehicle_cfg:
            self._vehicle_cfg = cfg
            self.canvas.set_vehicle_config(cfg)
        snap = bridge.snapshot()
        overlay = bridge.overlay(snap)
        self.canvas.set_goal_editable(snap.can_edit)
        self.canvas.set_plan_overlay(overlay)
        key = (snap.key(include_motion=False), self._notice, overlay.goal_context if overlay else None)
        if not force and key == self._last_key:
            return
        self._last_key = key
        primary = self.btn_run if snap.can_run else self.btn_plan if snap.can_plan else self.btn_find if snap.can_find else None
        for button in (self.btn_find, self.btn_plan, self.btn_preview, self.btn_run):
            theme.set_role(button, "primary" if button is primary else "secondary")
        self.btn_map.setEnabled(snap.can_find)
        self.btn_find.setEnabled(snap.can_find)
        self.btn_plan.setEnabled(snap.can_plan)
        self.btn_preview.setEnabled(snap.can_preview)
        self.btn_run.setEnabled(snap.can_run)
        self.btn_run.setText(snap.run_label)
        self.set_compact(True)
        self.mode_badge.setText("MÔ PHỎNG" if snap.run_label == "Chạy xe ảo" else "QUAN SÁT" if snap.run_label == "Quan sát" else "XE THẬT")
        self.btn_stop.setToolTip("Hủy tính đường / kết thúc xem trước / dừng phiên đang chạy")
        self.btn_stop.setEnabled(snap.can_stop)
        self.btn_prepare.setVisible(callable(getattr(bridge.window, "prepare_real_parking", None)))
        self.btn_prepare.setEnabled(snap.can_prepare)
        self.combo_slot.setEnabled(snap.can_edit and bool(snap.slots))
        self.combo_mode.setEnabled(snap.can_edit and bool(snap.modes))
        self.btn_goal.setEnabled(snap.can_edit)
        if not snap.can_edit:
            self.btn_goal.setChecked(False)
            self.canvas.set_goal_mode(False)
        self._sync_selectors(snap)
        self.status.setText(self._notice or snap.label)
        self.status.setToolTip(self._notice or snap.label)
        self.drive_note.setText(snap.drive_note)
        self.map_note.setToolTip(snap.drive_note)

    def shutdown(self) -> None:
        self.timer.stop()
        self.disconnect_motion()
        self.canvas.set_goal_editable(False)
        self.canvas.set_goal_mode(False)


__all__ = ["DriveSnapshot", "FsdDriveBar", "ParkingBridge", "save_live_recording", "to_vehicle_frame"]
