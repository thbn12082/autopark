"""Điều khiển phiên C1 của Quan sát xe từ tab FSD 3D.

```
FsdDriveBar / cảnh 2D–3D → ParkingBridge → ParkingService → ParkingWorkspacePort
                              │              │                   ↑
                      PlanOverlay/cache    Session       QtParkingWorkspace
                                                                  │
                                               Fsd2DPanel / MainWindow hiện có
```

"Tìm ô đỗ" lấy các vòng C1 xe vừa gửi lên (xe đứng yên, ~6 s), ghi thành
bản ghi trong runs/lidar_pi/fsd/, dựng bản đồ rồi tìm ô trên đó (`application/lidar_real_parking.py`). Nút/API
"Bản đồ LiDAR…" nạp file chỉ dành cho luồng tương thích/standalone. FSD2D/3D trong Quan sát xe có live_only,
ẩn/từ chối nạp file và chỉ nhận nguồn pi_lidar. Sa bàn mẫu của trang Đỗ xe (vật cản vẽ tay) KHÔNG vẽ lên tab này,
và Tính đường / Thực hiện chỉ
mở khi phiên đang dùng bản đồ thật. Fsd2DPanel cấp provider cho FSD 3D: hai tab dùng chung phiên C1 của Quan sát xe,
độc lập với Session của trang Đỗ xe mô phỏng. Bộ chuyển đổi gọi các thao tác kế thừa từ MainWindow/BenchWindow, giữ các
chốt kiểm START, chạy thử, readiness, định vị, lệnh có hạn và kiểm vật cản C1. Ô đỗ và đường đổi sang hệ xe tại tư thế hiện tại;
khi xem trước hoặc chạy SIM trên bản đồ C1, khung cảm biến vẫn bám xe thật đứng yên. Cảnh 3DGS chưa vẽ lớp đường này.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from autopark.application.parking_ports import ParkingCommand, ParkingEditToken
from autopark.application.parking_service import ParkingService
from autopark.domain.types import ParkingMode, wrap_angle
from autopark.ui.parking_workspace import QtParkingWorkspace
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
    goal: tuple | None = None     # Đích đã được chọn trong hệ bản đồ, không lấy đích mặc định.
    goal_source: str | None = None
    can_edit: bool = False
    can_preview: bool = False
    can_prepare: bool = False
    run_label: str = "Bắt đầu"
    drive_note: str = ""
    simulated_vehicle: tuple | None = None
    lights: int = 0

    def key(self, *, include_motion=True):
        # Hình học được ParkingBridge lưu đệm, tránh duyệt toàn bộ đường ở mỗi nhịp giao diện.
        return (self.state, self.label, id(self.slots), self.chosen, id(self.path), id(self.obstacles), self.pose,
                self.can_find, self.can_plan, self.can_run, self.can_stop, self.mode, self.modes, self.goal,
                self.goal_source, self.can_edit, self.can_preview, self.can_prepare, self.run_label, self.drive_note,
                (self.simulated_vehicle, self.lights) if include_motion else None)


def to_vehicle_frame(points, pose) -> np.ndarray:
    """Điểm hệ bản đồ (N, 2) → hệ xe tại `pose` (x, y, yaw)."""
    xy = np.asarray(points, np.float64).reshape(-1, 2)
    c, s = math.cos(pose[2]), math.sin(pose[2])
    d = xy - np.array(pose[:2], np.float64)
    return np.column_stack((c * d[:, 0] + s * d[:, 1], -s * d[:, 0] + c * d[:, 1]))


def save_live_recording(scans, root=None, *, survey=None):
    from autopark.storage.live_capture import save_live_recording as save
    return save(scans, root, survey=survey)


class ParkingBridge:
    """Mặt tiền tương thích FSD: dịch vụ quyết định thao tác, UI giữ lớp phủ và bộ nhớ đệm."""

    def __init__(self, window):
        self.window = window
        self.workspace = QtParkingWorkspace(window, lambda scans, root: save_live_recording(scans, root))
        self.service = ParkingService(window.session, self.workspace)
        self._slots_key = None
        self._slots = ()
        self._path_key = None
        self._path = ()
        self._overlay_key = None
        self._overlay = None
        self._geometry_key = None
        self._geometry = ((), (), ())
        self._draft_key = self._draft_pose = None

    def snapshot(self) -> DriveSnapshot:
        """Ghép quyền từ ứng dụng với nhãn và hình học hiển thị đã lưu đệm."""
        from autopark.application.session import EDITABLE_STATES, SessionState
        session, picker = self.window.session, self.window.slot_picker
        status = self.service.status()
        st = status.state
        real = status.workspace.context
        selection, permissions = status.selection, status.permissions
        slots, path = (), ()
        if real is not None:
            slots_key = (real.map_id, tuple(c.slot for c in picker.candidates))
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
        chosen, source = selection.chosen, selection.source
        mode = selection.mode.value if selection.mode is not None else None
        modes = tuple(item.value for item in selection.modes)
        goal = ((selection.goal.x, selection.goal.y, selection.goal.yaw) if selection.goal is not None else None)
        pose = status.sensor_pose
        editable = st in EDITABLE_STATES
        after = st in (SessionState.COMPLETED, SessionState.STOPPED, SessionState.FAULT)
        if status.workspace.mapping:
            label = "Đang dựng bản đồ C1…"
        elif status.workspace.busy:
            label = "Đang tìm ô đỗ…"
        elif real is None and (editable or after):
            label = getattr(self.window, "c1_wait_status", "Chờ LiDAR C1")
        elif st == SessionState.EDITING and source == "manual":
            label = "Đã đặt đích gần"
        elif st == SessionState.EDITING and not picker.candidates:
            label = "Chưa đặt đích"
        elif st == SessionState.EDITING and chosen is None:
            label = f"{len(picker.candidates)} ô đỗ · Chưa chọn ô"
        elif st == SessionState.EDITING:
            label = f"Đã chọn ô {chosen + 1} · {MODE_LABELS[mode]}"
        elif st == SessionState.READY:
            traj = session.trajectory
            label = (f"Đường {traj.length:.2f} m · {traj.n_cusps} lần đổi chiều"
                     if traj is not None else "Sẵn sàng")
        else:
            label = st.label
        case = self.service.case_label
        if case and st == SessionState.EDITING:
            label = case
        result = session.plan_result
        if real is not None and editable and result is not None and not result.ok:
            label = f"Chưa có đường: {result.message}"
        from autopark.application.vehicle_link import DriveMode
        real_requested = getattr(self.window, "real_requested", lambda: False)()
        simulation = status.drive_mode == DriveMode.SIM and not real_requested
        observing = status.drive_mode == DriveMode.OBSERVE
        note = ("Xe thật · C1 định vị trên bản đồ đã chốt. Kiểm điều kiện trước START." if real_requested
                else "Bản đồ LiDAR tương đối: chỉ chạy xe ảo. Xe thật cần kiểm START riêng.") if real is not None else ""
        if real_requested and st == SessionState.READY:
            label = "Xe thật · " + label
            trajectory = session.trajectory
            if trajectory is not None and trajectory.points and hasattr(self.window, "real_run_hint"):
                first = "Tiến" if trajectory.points[0].direction > 0 else "Lùi"
                label = f"Xe thật · {first} trước · {trajectory.length:.2f} m · {trajectory.n_cusps} lần đổi chiều"
                note = self.window.real_run_hint(trajectory)
        if real_requested and st in (SessionState.STOPPED, SessionState.FAULT):
            label = session.stop_reason or label
        # Dùng cùng chiều chuyển động với xe đã vẽ ở FSD 2D, kể cả khi xem trước.
        lights = 0
        if st == SessionState.PREVIEW:
            lights = self.window.ghost_item.lights
        elif st in (SessionState.RUNNING, SessionState.STOPPING, SessionState.MANUAL):
            lights = self.window.sim_item.lights
        return DriveSnapshot(
            state=st.value, label=label, slots=slots, chosen=chosen, path=path,
            obstacles=(),                        # môi trường là điểm LiDAR thật của sơ đồ, không vẽ hộp vật cản
            pose=None if pose is None else (pose.x, pose.y, pose.yaw),
            can_find=permissions.can_find, can_plan=permissions.can_plan,
            can_run=permissions.can_run, can_stop=permissions.can_stop,
            mode=mode, modes=modes, goal=goal, goal_source=source, can_edit=permissions.can_edit,
            can_preview=permissions.can_preview, can_prepare=permissions.can_prepare,
            run_label="Chạy xe ảo" if simulation else "Quan sát" if observing else "Yêu cầu START",
            drive_note=note, lights=lights, simulated_vehicle=(status.simulated_vehicle.x, status.simulated_vehicle.y,
                                                status.simulated_vehicle.yaw) if status.simulated_vehicle else None)

    def _draft_on_map(self, real, scenario):
        """Tách xe nháp khỏi xe thật nhưng không tự đặt đích hoặc tạo lệnh chạy."""
        target = scenario.goal.pose
        if (target != scenario.start or not getattr(self.window, "live_only", False)
                or not hasattr(real, "states")):
            return target
        cfg = self.window.session.cfg
        key = (id(real), id(scenario), scenario.start, id(cfg))
        if key != self._draft_key:
            from autopark.geometry.footprint import check_pose
            from autopark.domain.types import Pose
            start = scenario.start
            self._draft_pose = start
            for dx, dy in ((.50, 0.), (-.50, 0.), (0., .38), (0., -.38)):
                pose = Pose(*start.to_world(dx, dy), start.yaw)
                if check_pose(cfg, pose, scenario.obstacles, scenario.bounds).ok:
                    self._draft_pose = pose
                    break
            self._draft_key = key
        return self._draft_pose

    def overlay(self, snap: DriveSnapshot | None = None) -> PlanOverlay | None:
        snap = snap or self.snapshot()
        if snap.pose is None:
            return None
        session, picker = self.window.session, self.window.slot_picker
        real = picker.active_real_map() if hasattr(picker, "active_real_map") else None
        draft, context = None, None
        if real is not None:
            scenario = session.scenario
            target = self._draft_on_map(real, scenario) if snap.goal is None else scenario.goal.pose
            target_pose = (target.x, target.y, target.yaw)
            # Ngữ cảnh giúp hủy kéo khi bản đồ, hệ tọa độ, cấu hình hoặc đích đổi.
            # Đích nháp chỉ để hiển thị, chưa tạo quyền tính đường.
            context = (self.service.edit_token(), snap.pose)
            if snap.goal is None:
                draft = target_pose
        key = (id(snap.slots), id(snap.path), id(snap.obstacles), snap.pose, snap.chosen, snap.goal,
               snap.simulated_vehicle, draft, context, snap.lights)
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
                                    goal_context=context, lights=snap.lights)
        return self._overlay

    def find_slots(self, scans, root=None) -> bool:
        return self.service.find_slots(scans, root)

    def load_recordings(self, paths) -> bool:
        return self.service.load_recordings(paths)

    def pick(self, index: int, mode: ParkingMode | str | None = None) -> bool:
        return self.service.pick(index, mode)

    def select_slot(self, index: int) -> bool:
        return self.service.select_slot(index)

    def set_goal(self, x_vehicle_m: float, y_vehicle_m: float, yaw_vehicle_rad: float,
                 *, expected: ParkingEditToken | None = None) -> bool:
        return self.service.set_goal(x_vehicle_m, y_vehicle_m, yaw_vehicle_rad, expected=expected)

    def plan(self) -> None:
        self.service.request(ParkingCommand.PLAN)

    def preview(self) -> None:
        self.service.request(ParkingCommand.PREVIEW)

    def prepare_real_parking(self) -> None:
        self.service.request(ParkingCommand.PREPARE)

    def run(self) -> None:
        self.service.request(ParkingCommand.RUN)

    def stop(self) -> None:
        self.service.request(ParkingCommand.STOP)

    def message(self) -> str:
        return self.workspace.message()


class FsdDriveBar(QFrame):
    """Thanh lái trên tab FSD. `provider()` trả trang Đỗ xe (hoặc None); `canvas` là sơ đồ CPU nhận lớp phủ."""

    def __init__(self, canvas, provider=None, parent=None, *, minimal=False):
        super().__init__(parent)
        self.minimal=bool(minimal)
        self.setObjectName("fsdDriveBar")
        self.setStyleSheet(f"QFrame#fsdDriveBar {{ background: {theme.SURFACE}; "
                          f"border: 1px solid {theme.BORDER_SOFT}; border-radius: 14px; }}"
                          "QFrame#fsdDriveBar QPushButton {padding:6px 9px;min-height:17px;font-size:12px;border-radius:9px;}"
                          "QFrame#fsdDriveBar QComboBox {padding:5px 9px;min-height:18px;font-size:12px;}")
        self.canvas = canvas
        self.provider = provider
        self.bridge: ParkingBridge | None = None
        self._motion_source = None
        self._displayed_route = self._displayed_overlay = None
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
        self.status.setStyleSheet("color:#d5e2f1;font-size:14px;padding:5px 0;")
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
        self.state_row=QWidget()
        state_layout=QHBoxLayout(self.state_row)
        state_layout.setContentsMargins(0,0,0,0)
        if self.minimal:
            state_layout.addWidget(self.mode_badge)
            state_layout.addStretch()
            self.btn_plan.setAccessibleDescription('Kéo xe xanh để đặt đích, kéo nút tròn để xoay.')
            self.state_row.hide()
            self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._layout.setContentsMargins(12, 9, 12, 5)
        else:
            self.state_row.hide()
        self._layout.addWidget(self.status)
        # Giữ thuộc tính và bộ xử lý cũ để tương thích với nơi gọi; không hiện bảng kiểm tra cũ.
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
        """Giữ dải nút ở đáy với mọi chiều rộng, thay cho bảng kiểm tra cũ."""
        if self.minimal:
            self._compact=True
            self.btn_plan.setText('Lập đường');self.btn_run.setText('Đi bám đường')
            for w in (self.btn_map,self.btn_find,self.btn_preview,self.btn_prepare,self.btn_goal,
                      self.combo_slot,self.combo_mode,self.slot_label,self.mode_label,
                      self.details_button,self.drive_note,self.map_note):
                w.hide()
            if getattr(self,'_compact_mode',None)!=('minimal',self.external_stop):
                self._compact_mode=('minimal',self.external_stop)
                while self.actions.count():self.actions.takeAt(0)
                for col in range(7):self.actions.setColumnStretch(col,0)
                for col,button in enumerate((self.btn_plan,self.btn_run)):
                    self.actions.addWidget(button,0,col);self.actions.setColumnStretch(col,1)
                    button.show();button.setMinimumHeight(42)
                if not self.external_stop:
                    self.actions.addWidget(self.btn_stop, 0, 2)
            return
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
                pass  # Cửa sổ sở hữu tín hiệu có thể đã bị hủy.
            self._motion_source = None

    def _refresh_motion(self) -> None:
        # Hai góc nhìn dùng chung nhịp mô phỏng/xem trước. Khi 3D bị ẩn,
        # chỉ bộ hẹn giờ chậm cập nhật nút, không chạy thêm hoạt ảnh.
        if self.canvas.isVisible():
            self.refresh()

    def _act(self, name: str) -> None:
        self._notice = None
        bridge = self._bridge()
        if bridge is not None:
            if name == "run" and (self._displayed_route is None
                                  or self._displayed_route != bridge.service.route_token()
                                  or self.canvas.plan_overlay is not self._displayed_overlay):
                self._notice = "Đường đã thay đổi, kiểm tra lại trước khi chạy"
                self.refresh(force=True)
                return
            if self.minimal and name == "plan" and hasattr(bridge.window, "_plan_from_fsd"):
                bridge.window._plan_from_fsd()
            else:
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
        if self.minimal and snap.chosen == index and len(snap.modes) < 2:
            return
        selected = bridge.pick(index) if self.minimal and snap.chosen == index else bridge.select_slot(index)
        if selected:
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
        # Bản đồ, cấu hình hoặc đích có thể đổi giữa nhịp giao diện và lúc thả chuột.
        same_context = (shown is not None and current is not None
                        and shown.goal_context == current.goal_context)
        if same_context and bridge.set_goal(x_vehicle_m, y_vehicle_m, yaw_vehicle_rad,
                                            expected=shown.goal_context[0] if shown.goal_context else None):
            self._notice = None
            self.btn_goal.setChecked(False)
        elif bridge is not None:
            self._notice = "Chưa đổi được đích, cần chọn lại"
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
            # Khôi phục giá trị của phiên cả khi chọn bị từ chối mà khóa trạng thái chưa đổi.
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
            if self.minimal:self.btn_stop.hide()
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
        stale = getattr(bridge.window, "_capture_context", None) is not None and not bridge.window._c1_fresh
        overlay = None if stale else bridge.overlay(snap)
        self.canvas.set_goal_editable(snap.can_edit and not stale)
        self.canvas.set_plan_overlay(overlay)
        self._displayed_overlay = self.canvas.plan_overlay
        self._displayed_route = (bridge.service.route_token()
                                 if snap.can_run and overlay is not None and overlay.path else None)
        status_override = getattr(bridge.window, "fsd_notice", None)
        notice = (status_override() if callable(status_override) else "") or self._notice
        key = (snap.key(include_motion=False), notice, overlay.goal_context if overlay else None)
        if not force and key == self._last_key:
            return
        self._last_key = key
        primary = self.btn_run if snap.can_run else self.btn_plan if snap.can_plan else self.btn_find if snap.can_find and not self.minimal else None
        for button in (self.btn_find, self.btn_plan, self.btn_preview, self.btn_run):
            theme.set_role(button, "primary" if button is primary else "secondary")
        self.btn_map.setEnabled(snap.can_find)
        self.btn_find.setEnabled(snap.can_find)
        again = self.minimal and snap.state in ("COMPLETED", "STOPPED", "FAULT") and snap.can_find
        self.btn_plan.setEnabled(snap.can_plan or again)
        self.btn_preview.setEnabled(snap.can_preview)
        self.btn_run.setEnabled(self._displayed_route is not None and not stale)
        self.btn_run.setText('Đi bám đường' if self.minimal else snap.run_label)
        self.btn_run.setToolTip(snap.run_label+' · '+snap.drive_note)
        self.set_compact(True)
        if again:
            self.btn_plan.setText("Đích mới")
        self.mode_badge.setText("MÔ PHỎNG" if snap.run_label == "Chạy xe ảo" else "QUAN SÁT" if snap.run_label == "Quan sát" else "XE THẬT")
        self.btn_stop.setToolTip("Hủy tính đường / kết thúc xem trước / dừng phiên đang chạy")
        self.btn_stop.setEnabled(snap.can_stop)
        if self.minimal:self.btn_stop.setVisible(snap.can_stop)
        self.btn_prepare.setVisible(not self.minimal and callable(getattr(bridge.window, "prepare_real_parking", None)))
        self.btn_prepare.setEnabled(snap.can_prepare)
        self.combo_slot.setEnabled(snap.can_edit and bool(snap.slots))
        self.combo_mode.setEnabled(snap.can_edit and bool(snap.modes))
        self.btn_goal.setEnabled(snap.can_edit)
        if not snap.can_edit:
            self.btn_goal.setChecked(False)
            self.canvas.set_goal_mode(False)
        self._sync_selectors(snap)
        message = notice or snap.label
        if self.minimal:
            message = message.replace("Tính đường", "Lập đường").replace("Tìm đường", "Lập đường")
        self.status.setText(message)
        hint = "Ctrl+F7 hiệu chuẩn xe · Nhấp phải để chọn bài · " if self.status.actions() else ""
        self.status.setToolTip(self.status.text() + "\n" + hint + "Ctrl+R để quét lại C1")
        self.drive_note.setText(snap.drive_note)
        self.map_note.setToolTip(snap.drive_note)

    def shutdown(self) -> None:
        self.timer.stop()
        self.disconnect_motion()
        self.canvas.set_goal_editable(False)
        self.canvas.set_goal_mode(False)


__all__ = ["DriveSnapshot", "FsdDriveBar", "ParkingBridge", "save_live_recording", "to_vehicle_frame"]
