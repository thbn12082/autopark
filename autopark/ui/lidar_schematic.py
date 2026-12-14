"""Cảnh 3D từ LiDAR C1, vẽ bằng CPU/Qt.

Chấm vàng là điểm đo ở mặt quét 16 cm. Tấm cam là hình học suy ra ở chiều
cao giả định 20 cm, không phải đo độ cao/vật thể. Vạch xám chỉ các dải góc
không có điểm dùng được. Không tô vùng chưa biết thành sàn có thể lái.

Hình học dùng mét, gốc tâm trục sau, x trước/y trái. Chiếu phối cảnh không có một
tỷ lệ pixel/mét chung; nhìn thẳng từ trên chỉ có tỷ lệ đều trên cùng mặt phẳng.
Gá LiDAR mặc định có vị trí đo nhưng yaw vật lý chưa đo (hiện giả định 0°), nên
đúng đơn vị không bảo đảm căn hướng với bản đồ thực. Chọn đích chỉ phát callback.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from collections import OrderedDict
from functools import lru_cache
import math

import numpy as np
from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPainterPathStroker, QPen, QPicture, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from autopark.domain.types import VehicleConfig
from autopark.perception.bev import EgoBox
from autopark.perception import live_obstacles as lo
from autopark.perception import surround_3d as s3
from autopark.ui import theme


SCHEMATIC_PRESETS = {
    "bam_sau": s3.View(azimuth_deg=145.0, elevation_deg=34.0, distance_m=2.6, fov_deg=70.0),
    "bam_cao": s3.View(azimuth_deg=180.0, elevation_deg=60.0, distance_m=3.4, fov_deg=70.0),
    "nhin_lui": s3.View(azimuth_deg=0.0, elevation_deg=38.0, distance_m=2.8, fov_deg=70.0),
    "tren": s3.View(azimuth_deg=180.0, elevation_deg=90.0, distance_m=3.4, fov_deg=70.0),
}


CLICK_PX = 4.0                 # nhấn–thả dịch ít hơn chừng này là bấm (chọn ô), nhiều hơn là kéo xoay
SLOT_PICK_PX = 28.0            # bấm ngoài đa giác ô nhưng gần tâm ô hơn chừng này vẫn chọn ô đó
OVERLAY_Z_M = 0.004            # lớp phủ nằm sát mặt sàn, trên lưới
GRID_SPACING_M = 0.4
GOAL_HANDLE_RADIUS_PX = 7.0
GOAL_HANDLE_PICK_PX = 14.0
LINE_CACHE_BYTES = 4 * 1024 * 1024
GOAL_BODY_PICK_PX = 10.0       # screen-space affordance only; never enlarge the metric mesh


@lru_cache(maxsize=1)
def _unknown_brush():
    """Vân thưa cho vùng chưa quan sát, không cạnh tranh với điểm đo và đường."""
    texture=QPixmap(24,24);texture.fill(Qt.GlobalColor.transparent)
    painter=QPainter(texture)
    painter.setPen(QPen(QColor(101,125,146,55),1))
    painter.drawLine(0,24,24,0)
    painter.end()
    return QBrush(texture)


@lru_cache(maxsize=32)
def _view_basis(view):
    """Tái dùng cơ sở chiếu của góc nhìn bất biến; mảng chỉ đọc và cache có giới hạn."""
    basis = view.basis()
    for vector in basis:
        vector.flags.writeable = False
    return basis


@lru_cache(maxsize=16)
def _vehicle_faces(body, wheelbase, paint="#e1e9f2"):
    """Cache geometry, outward culling normals and opaque studio shading."""
    from autopark.ui.fsd_vehicle_mesh import build_vehicle_mesh

    mesh = build_vehicle_mesh(body, wheelbase, paint=paint)
    faces = np.array(mesh.faces, dtype=np.float64, copy=True)
    normals = np.array(mesh.normals, dtype=np.float64, copy=True)
    base = np.array(mesh.rgb, dtype=np.float64, copy=True)
    materials = np.asarray(mesh.materials)
    count = len(faces)
    if (faces.shape != (count, 4, 3)
            or normals.shape != (count, 3)
            or base.shape != (count, 3)
            or materials.shape != (count,)
            or not all(np.isfinite(a).all() for a in (faces, normals, base))):
        raise ValueError("Invalid FSD vehicle mesh arrays")

    # Newell normals also support triangles with a repeated fourth vertex.
    geometric = np.cross(faces, np.roll(faces, -1, axis=1)).sum(axis=1)
    area = np.linalg.norm(geometric, axis=1)
    lengths = np.linalg.norm(normals, axis=1)
    if np.any(area < 1e-12) or np.any(lengths < 1e-12):
        raise ValueError("Degenerate FSD vehicle face or normal")
    geometric /= area[:, None]
    normals /= lengths[:, None]
    alignment = np.einsum("ij,ij->i", geometric, normals)
    if np.any(np.abs(alignment) < 1e-6):
        raise ValueError("FSD vehicle normal is tangent to its face")
    # The mesh supplies outward normals. Reconcile winding once; never infer
    # outward from a common center (incorrect for wheel arches and hubs).
    reversed_faces = alignment < 0
    faces[reversed_faces] = faces[reversed_faces][:, [0, 3, 2, 1]]
    geometric[reversed_faces] *= -1

    key_light = np.array([-.45, .55, .76])
    key_light /= np.linalg.norm(key_light)
    fill_light = np.array([.65, -.45, .62])
    fill_light /= np.linalg.norm(fill_light)
    key = np.maximum(0., normals @ key_light)
    fill = np.maximum(0., normals @ fill_light)
    sky = np.maximum(0., normals[:, 2])
    paint_mask = materials == "paint"

    # Light paint in linear space: white stays pearlescent instead of grey.
    illumination = .55 + .30 * key + .08 * fill + .12 * sky
    linear = np.clip(base, 0., 1.) ** 2.2
    linear *= illumination[:, None]
    linear += (.025 * sky ** 10 * paint_mask)[:, None]
    rgb = np.clip(linear, 0., 1.) ** (1. / 2.2)

    mask = materials == "glass"
    reflection = (.65 * sky + .35 * key)[mask, None]
    rgb[mask] = ([.045, .065, .090]
                 + reflection * np.array([.055, .070, .090]))
    mask = materials == "rubber"
    rgb[mask] = np.array([.047, .054, .064]) * (.8 + .3 * key[mask, None])
    mask = materials == "metal"
    rgb[mask] = np.array([.75, .81, .87]) * (
        .40 + .40 * key[mask, None] + .16 * sky[mask, None])
    mask = materials == "trim"
    rgb[mask] = np.array([.075, .090, .110]) * (.75 + .25 * key[mask, None])
    rgb[materials == "headlamp"] = [.92, .97, 1.]
    rgb[materials == "taillamp"] = [.94, .055, .085]

    channels = np.rint(np.clip(rgb, 0., 1.) * 255).astype(np.uint8)
    colors = tuple(QColor(int(r), int(g), int(b)) for r, g, b in channels)
    centers = faces.mean(axis=1)
    for array in (faces, centers, geometric):
        array.flags.writeable = False
    return faces, centers, colors, geometric


@lru_cache(maxsize=16)
def _vehicle_shadow(body):
    """Nested translucent ground patches; illustrative contact shading only."""
    angle = np.linspace(0., 2. * np.pi, 48, endpoint=False)
    rounded = np.column_stack((np.cos(angle), np.sin(angle)))
    rounded = np.sign(rounded) * np.abs(rounded) ** .8
    rounded *= [.49 * (body.x_max - body.x_min),
                .46 * (body.y_max - body.y_min)]
    scales = np.array([1.04, .97, .88, .77, .63])
    polygons = np.zeros((len(scales), len(angle), 3))
    polygons[:, :, :2] = scales[:, None, None] * rounded[None, :, :]
    polygons[:, :, 0] += (body.x_min + body.x_max) / 2
    polygons[:, :, 1] += (body.y_min + body.y_max) / 2
    polygons.flags.writeable = False
    colors = tuple(QColor(0, 0, 0, alpha) for alpha in (5, 7, 10, 13, 15))
    return polygons, colors


@dataclass(frozen=True)
class PlanOverlay:
    """Ô đỗ và đường đi trong HỆ XE (gốc tâm trục sau, x trước, y trái), để vẽ lên sơ đồ (thêm 07/12/2026)."""

    slots: tuple = ()            # ((số thứ tự 0.., góc (4, 2)), ...)
    chosen: int | None = None
    path: tuple = ()             # ((điểm (N, 2), hướng +1 tiến / -1 lùi), ...)
    obstacles: tuple = ()        # (góc (4, 2), ...): vật cản của phiên đỗ (sa bàn + vật LiDAR đã chèn)
    goal: tuple[float, float, float] | None = None  # (x m, y m, yaw rad), tâm trục sau trong hệ xe
    simulated_vehicle: tuple[float, float, float] | None = None
    draft_goal: tuple[float, float, float] | None = None  # display only; never an accepted selection
    goal_context: tuple | None = None  # caller-owned map/session/coordinate-frame identity

    @property
    def empty(self) -> bool:
        return (not self.slots and not self.path and not self.obstacles
                and self.goal is None and self.draft_goal is None and self.simulated_vehicle is None)


@dataclass(frozen=True)
class _TargetDrag:
    kind: str
    goal: tuple[float, float, float]
    ground: tuple[float, float]
    view: s3.View


@dataclass
class _LineCommands:
    """Một hình học đường chiếu; chỉ giữ một bộ lệnh Qt theo kiểu bút đang dùng."""
    lines: list[QLineF]
    picture: QPicture | None = None
    style: tuple | None = None


class LidarSchematicCanvas(QWidget):
    """Sơ đồ phối cảnh nhẹ, hỗ trợ kéo xoay và zoom không cần dựng lại texture."""

    def __init__(self, parent=None, *, body=None, lidar_xy=None):
        super().__init__(parent)
        from autopark.perception.surround_view import BODY, LIDAR_MOUNT_XY

        self.body = body or BODY
        self.wheelbase = min(.21, self.body.x_max - .02)
        self.lidar_xy = LIDAR_MOUNT_XY if lidar_xy is None else lidar_xy
        self.view = SCHEMATIC_PRESETS["bam_sau"]
        self.evidence: lo.ScanEvidence | None = None
        self.walls: lo.Walls | None = None
        self.on_manual_view = None
        self.on_slot_clicked = None              # callback(chỉ số ô) khi bấm vào một ô trên lớp phủ
        self.on_goal_selected = None             # callback(x_m, y_m, yaw_rad); không phát lệnh lái
        self.goal_mode = False
        self.goal_editable = False
        self._goal_drag = None
        self._target_drag: _TargetDrag | None = None
        self._goal_preview = None
        self._vehicle_config = None
        self.plan_overlay: PlanOverlay | None = None
        self._plan_key = None
        self._plan_edit_key = None
        self._drag = None
        self._dragging = False
        self.setMinimumSize(420, 280)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._frame_cache = None
        self._frame_key = None
        self._frame_refs = ()
        self._motion_static_key = None
        self._motion_pose = None
        self._motion_clip = None
        self._static_faces_key = None
        self._static_faces_refs = ()
        self._static_face_commands = ()
        self._static_face_blocks = ()
        self._line_cache_view = None
        self._line_cache = {}
        self._line_cache_bytes = 0
        self._shadow_cache_key = None
        self._shadow_cache = OrderedDict()
        self._point_cache_key = None
        self._point_cache = None
        self._coverage_key = None
        self._coverage_path = QPainterPath()
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Hệ xe: gốc tâm trục sau; x trước, y trái; đơn vị mét. "
                        "Yaw gá LiDAR vật lý chưa đo, hiện giả định 0°. "
                        "Lưới và chọn đích không xác nhận vùng trống hay cho phép xe chạy.")

    def set_vehicle_config(self, cfg: VehicleConfig) -> None:
        """Dùng đúng dấu chân xe của phiên; không thêm lề hay phóng riêng biểu tượng xe."""
        if self._vehicle_config == cfg:
            return
        self._vehicle_config = cfg
        had_gesture = self._target_drag is not None or self._goal_drag is not None
        self._reset_drag()
        body = EgoBox(-cfg.rear_overhang, cfg.wheelbase + cfg.front_overhang,
                      -cfg.width / 2, cfg.width / 2)
        if body == self.body and self.wheelbase == cfg.wheelbase:
            if had_gesture:
                self.update()
            return
        self.body = body
        self.wheelbase = cfg.wheelbase
        # Chỉ dựng lại phần hiển thị; không sửa điểm đo/mức phủ/hiệu chuẩn của nguồn.
        self.set_evidence(self.evidence)

    def _current_view(self):
        return replace(self.view, width=max(1, self.width()), height=max(1, self.height()))

    def ground_point_at(self, x_px: float, y_px: float) -> tuple[float, float] | None:
        """Pixel trong canvas → giao tia nhìn với z=0, theo đúng orbit/zoom hiện tại.

        Không trả điểm cho tia trên chân trời, sau camera hoặc ngoài canvas.
        Kết quả là tọa độ hệ xe, không phải map và không chứng minh vùng đó trống.
        """
        if (not math.isfinite(x_px) or not math.isfinite(y_px)
                or not 0 <= x_px < self.width() or not 0 <= y_px < self.height()):
            return None
        view = self._current_view()
        eye, right, down, forward = _view_basis(view)
        ray = (forward + (x_px - (view.width / 2 - .5)) / view.focal_px * right
               + (y_px - (view.height / 2 - .5)) / view.focal_px * down)
        if not np.isfinite(ray).all() or abs(ray[2]) < 1e-9:
            return None
        depth = -eye[2] / ray[2]
        if not math.isfinite(depth) or depth <= 1e-3:
            return None
        point = eye + depth * ray
        return (float(point[0]), float(point[1])) if np.isfinite(point).all() else None

    def _reset_drag(self) -> None:
        self._drag = self._goal_drag = self._target_drag = self._goal_preview = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.CrossCursor if self.goal_mode else Qt.CursorShape.OpenHandCursor)

    def set_goal_mode(self, enabled: bool) -> None:
        """Bấm đặt tâm trục sau; kéo trên sàn đặt hướng. Tắt để chọn ô/kéo xoay như trước."""
        enabled = bool(enabled)
        if enabled == self.goal_mode:
            return
        self.goal_mode = enabled
        self._reset_drag()
        self.update()

    def set_goal_editable(self, enabled: bool) -> None:
        """Kéo thân/xoay nút xe đích; độc lập với chế độ bấm đặt đích cũ.

        Caller must recheck its live session/bridge gates in on_goal_selected.
        Neither a draft nor an unfinished gesture mutates the accepted goal.
        """
        enabled = bool(enabled)
        if enabled == self.goal_editable:
            return
        self.goal_editable = enabled
        self._reset_drag()
        self.update()

    def _display_goal(self):
        if self._target_drag is not None or self._goal_drag is not None:
            return self._goal_preview
        overlay = self.plan_overlay
        return (None if overlay is None else
                overlay.goal if overlay.goal is not None else overlay.draft_goal)

    def _target_at_position(self, position):
        drag = self._target_drag
        if drag is None or not self.goal_editable or not self.isEnabled():
            return None
        # Also guard direct view assignments and resize between press/release.
        if drag.view != self._current_view():
            self._reset_drag()
            return None
        end = self.ground_point_at(position.x(), position.y())
        if end is None:
            return None
        x, y, yaw = drag.goal
        if drag.kind == "translate":
            return (x + end[0] - drag.ground[0], y + end[1] - drag.ground[1], yaw)
        dx, dy = end[0] - x, end[1] - y
        if math.hypot(dx, dy) < 1e-9:
            return None
        initial = math.atan2(drag.ground[1] - y, drag.ground[0] - x)
        angle = yaw + math.atan2(dy, dx) - initial
        return (x, y, math.atan2(math.sin(angle), math.cos(angle)))

    def _goal_at_position(self, position):
        if self._goal_drag is None:
            return None
        press, start, yaw = self._goal_drag
        end = self.ground_point_at(position.x(), position.y())
        if end is None:
            return None
        delta = position - press
        dx, dy = end[0] - start[0], end[1] - start[1]
        if math.hypot(delta.x(), delta.y()) >= CLICK_PX and math.hypot(dx, dy) > 1e-9:
            yaw = math.atan2(dy, dx)
        return (*start, yaw)

    def set_evidence(self, evidence: lo.ScanEvidence | None) -> None:
        self._point_cache_key = self._point_cache = None
        self.evidence = evidence
        self.walls = (None if evidence is None else lo.obstacle_walls(evidence.points, self.lidar_xy,
                                                                      body=self.body))
        self.update()

    def set_plan_overlay(self, overlay: PlanOverlay | None) -> None:
        """Ô đỗ và đường đi (hệ xe). Chỉ vẽ lại khi khác lần trước."""
        if overlay is not None and overlay.empty and overlay.goal_context is None:
            overlay = None
        key, edit_key = _overlay_key(overlay), _overlay_edit_key(overlay)
        if edit_key != self._plan_edit_key:
            self._reset_drag()
        if key != self._plan_key or edit_key != self._plan_edit_key:
            self.plan_overlay = overlay
            self._plan_key, self._plan_edit_key = key, edit_key
            # A caller may reuse its overlay after changing an array in place.
            self._frame_key = None
            self.update()

    def _slot_screen(self, view):
        """[(chỉ số, đa giác màn hình (4, 2) hay None, tâm màn hình hay None)] của các ô trên lớp phủ."""
        out = []
        overlay = self.plan_overlay
        if overlay is None:
            return out
        for index, corners in overlay.slots:
            xy = np.asarray(corners, np.float64)
            xyz = np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M)))
            uv, ok = self._project(view, xyz)
            centre_uv, centre_ok = self._project(view, np.array([[*xy.mean(axis=0), OVERLAY_Z_M]]))
            out.append((index, uv if ok.all() else None, centre_uv[0] if centre_ok[0] else None))
        return out

    def _draw_plan_overlay(self, painter, view) -> None:
        overlay = self.plan_overlay
        if overlay is None:
            self._draw_goal(painter, view, self._display_goal())
            return
        painter.setPen(QPen(QColor("#7d8a95"), 1))
        painter.setBrush(QColor(125, 138, 149, 60))
        for corners in overlay.obstacles:
            xy = np.asarray(corners, np.float64)
            uv, ok = self._project(view, np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M))))
            if ok.all():
                self._poly(painter, uv)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for points, direction in overlay.path:
            xy = np.asarray(points, np.float64)
            if len(xy) < 2:
                continue
            xyz = np.column_stack((xy, np.full(len(xy), OVERLAY_Z_M)))
            colour = QColor("#3ad1b0") if direction >= 0 else QColor("#ffa24c")
            painter.setPen(QPen(colour, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            self._lines(painter, view, np.stack((xyz[:-1], xyz[1:]), axis=1))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        for index, uv, centre in self._slot_screen(view):
            chosen = index == overlay.chosen
            painter.setPen(QPen(QColor("#5be3a6") if chosen else QColor("#9fc3d6"), 3 if chosen else 2))
            painter.setBrush(QColor(91, 227, 166, 70) if chosen else QColor(159, 195, 214, 28))
            if uv is not None:
                self._poly(painter, uv)
            if centre is not None:
                painter.setPen(QColor("#f2fbff"))
                painter.drawText(QPointF(centre[0] - 4, centre[1] + 5), str(index + 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        self._draw_goal(painter, view, self._display_goal())

    @staticmethod
    def _heading_geometry(body, z):
        """Mũi tên nằm trong thân, kích thước theo mét của cùng cấu hình xe."""
        length, width = body.x_max - body.x_min, body.y_max - body.y_min
        cy = (body.y_min + body.y_max) / 2
        tail, tip = body.x_min + .18 * length, body.x_max - .12 * length
        return np.array([[(tail, cy, z), (tip, cy, z)],
                         [(tip - .20 * length, cy - .22 * width, z), (tip, cy, z)],
                         [(tip - .20 * length, cy + .22 * width, z), (tip, cy, z)]])

    def _goal_geometry(self, goal):
        """Dấu chân ở z=0, quay quanh tâm trục sau; cùng kích thước với xe hiện tại."""
        x, y, yaw = goal
        c, s = math.cos(yaw), math.sin(yaw)
        rotation = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        b = self.body
        corners = np.array([(b.x_min, b.y_min, 0), (b.x_max, b.y_min, 0),
                            (b.x_max, b.y_max, 0), (b.x_min, b.y_max, 0)])
        translation = np.array([x, y, 0])
        return (corners @ rotation.T + translation,
                self._heading_geometry(b, 0) @ rotation.T + translation)

    def _goal_control_screen(self, view, goal):
        """Ground-plane rear axle, front bumper and a comfortably separated handle.

        The handle is a pixel affordance, not part of the physical footprint.
        Rotation still uses the inverse ground projection, including grab offset.
        """
        if goal is None or not np.isfinite(goal).all():
            return None
        x, y, yaw = goal
        front = (x + self.body.x_max * math.cos(yaw),
                 y + self.body.x_max * math.sin(yaw), 0)
        uv, valid = self._project(view, np.array([(x, y, 0), front]))
        direction = uv[1] - uv[0]
        length = np.linalg.norm(direction)
        if not valid.all() or length < 1e-6:
            return None
        handle = uv[0] + direction / length * max(length + 20., 42.)
        return uv[0], uv[1], handle

    def _goal_body_screen(self, view, goal):
        """Projected body volume, expanded only for picking (never for drawing)."""
        corners, _ = self._goal_geometry(goal)
        model, _, _, _ = _vehicle_faces(self.body, self.wheelbase)
        roof = corners.copy()
        roof[:, 2] = model[:, :, 2].max()
        uv, valid = self._project(view, np.concatenate((corners, roof)))
        if not valid.all():
            return QPainterPath()
        # Convex hull of eight projected bounds covers roof and side panels too.
        points = sorted(set(map(tuple, uv)))
        def half(sequence):
            out = []
            for p in sequence:
                while len(out) >= 2:
                    a, b = out[-2:]
                    if (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0:
                        break
                    out.pop()
                out.append(p)
            return out
        hull = half(points)[:-1] + half(reversed(points))[:-1]
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(*p) for p in hull]))
        path.closeSubpath()
        stroke = QPainterPathStroker()
        stroke.setWidth(2 * GOAL_BODY_PICK_PX)
        stroke.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return path.united(stroke.createStroke(path))

    def goal_handle_at(self) -> QPointF | None:
        """Visible rotation handle in widget pixels; useful to accessibility/tests."""
        if not self.goal_editable:
            return None
        control = self._goal_control_screen(self._current_view(), self._display_goal())
        return QPointF(*control[2]) if control is not None else None

    def _goal_hit_at(self, position):
        if not self.goal_editable:
            return None
        goal = self._display_goal()
        if goal is None or not np.isfinite(goal).all():
            return None
        view = self._current_view()
        control = self._goal_control_screen(view, goal)
        if control is not None:
            handle = control[2]
            if math.hypot(position.x() - handle[0], position.y() - handle[1]) <= GOAL_HANDLE_PICK_PX:
                return "rotate"
        if self._goal_body_screen(view, goal).contains(position):
            return "translate"
        return None

    def _draw_goal_control(self, painter, view, goal):
        if goal is None or not np.isfinite(goal).all():
            return
        painter.save()
        color = QColor("#5be3a6")
        label, visible = self._project(view, np.array([[goal[0], goal[1], .14]]))
        if visible[0]:
            draft = self.plan_overlay is not None and self.plan_overlay.goal is None
            painter.setPen(color)
            painter.drawText(QPointF(label[0, 0] + 8, label[0, 1] - 10),
                             "Đích nháp" if draft else "Đích")
        control = self._goal_control_screen(view, goal) if self.goal_editable else None
        if control is not None:
            rear, front, handle = (QPointF(*p) for p in control)
            painter.setPen(QPen(color, 2))
            painter.drawLine(front, handle)
            painter.setBrush(QColor("#17382f"))
            painter.drawEllipse(rear, 3., 3.)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(91, 227, 166, 45))
            painter.drawEllipse(handle, 11., 11.)
            painter.setPen(QPen(QColor("#bcffdd"), 2))
            painter.setBrush(color)
            painter.drawEllipse(handle, GOAL_HANDLE_RADIUS_PX, GOAL_HANDLE_RADIUS_PX)
            painter.setPen(QPen(QColor("#14352b"), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(handle, 2.5, 2.5)
        painter.restore()

    def _draw_goal(self, painter, view, goal, *, simulated=False) -> None:
        if goal is None or not np.isfinite(goal).all():
            return
        corners, heading = self._goal_geometry(goal)
        uv, ok = self._project(view, corners)
        color = QColor("#c2a5ff" if simulated else "#5be3a6")
        painter.setPen(QPen(color, 2, Qt.PenStyle.SolidLine if simulated else Qt.PenStyle.DashLine))
        fill = QColor(color)
        fill.setAlpha(130 if simulated else 40)
        painter.setBrush(fill)
        if ok.all():
            self._poly(painter, uv)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 2))
        self._lines(painter, view, heading)

    def slot_at(self, x: float, y: float) -> int | None:
        """Chỉ số ô ở điểm màn hình (x, y): trong đa giác, không thì tâm gần nhất trong SLOT_PICK_PX."""
        from PySide6.QtCore import QPointF as _P
        view = self._current_view()
        best, best_d = None, SLOT_PICK_PX
        for index, uv, centre in self._slot_screen(view):
            if uv is not None and QPolygonF([_P(*p) for p in uv]).containsPoint(_P(x, y), Qt.FillRule.OddEvenFill):
                return index
            if centre is not None:
                d = math.hypot(centre[0] - x, centre[1] - y)
                if d < best_d:
                    best, best_d = index, d
        return best

    def use_preset(self, key: str) -> None:
        self._reset_drag()
        self.view = SCHEMATIC_PRESETS[key]
        self.update()

    def metric_reference(self) -> tuple[str, ...]:
        """Chú giải tỷ lệ mặt đất; chiều cao minh họa không phải số đo vật cản."""
        length, width = self.body.x_max - self.body.x_min, self.body.y_max - self.body.y_min
        planar = math.isclose(self.view.elevation_deg, 90.0, abs_tol=1e-8)
        lines = (f"Lưới {GRID_SPACING_M:.2f} m · Xe {length:.3f} × {width:.3f} m",
                 "Nhìn từ trên: tỷ lệ đều trên mặt đất" if planar else
                 "Phối cảnh: tỷ lệ pixel đổi theo độ sâu",
                 f"Xe 3D / tường cao {lo.WALL_HEIGHT_M:.2f} m: minh họa",
                 "Vùng chưa quét: chưa biết, không coi là trống")
        if self.goal_editable:
            lines += ("Kéo xe đích xanh · Nút tròn xoay đầu xe",)
        return lines + (("Đặt đích: bấm vị trí / kéo hướng đầu xe",) if self.goal_mode else ())

    def _draw_metric_reference(self, painter) -> None:
        painter.save()
        font = painter.font()
        font.setBold(False)
        font.setPointSize(9)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        detailed = self.metric_reference()
        lines = (detailed[0], "Gạch chéo: chưa biết · Chiều cao vật minh họa",
                 "Vùng sáng: trước tia đo, không xác nhận sàn trống")
        if self.goal_mode:
            lines += ("Bấm vị trí · Kéo hướng đầu xe",)
        line_height = metrics.height() + 2
        height = line_height * len(lines) + 12
        width = max(metrics.horizontalAdvance(line) for line in lines) + 16
        top = self.height() - height - 8
        painter.fillRect(8, top, width, height, QColor(16, 22, 29, 225))
        painter.setPen(QColor("#c7d5de"))
        for i, line in enumerate(lines):
            painter.drawText(QPointF(16, top + 6 + metrics.ascent() + i * line_height), line)
        painter.restore()

    @staticmethod
    def _project(view, points):
        if math.isclose(view.elevation_deg, 90.0, abs_tol=1e-8):
            # A metric plan view must not enlarge the body/points by their
            # illustrative heights; project every layer onto the ground.
            points = np.array(points, dtype=float, copy=True)
            points[..., 2] = 0.0
        if len(points) >= 1024:
            eye, right, down, forward = _view_basis(view)
            rel = np.asarray(points, np.float64).reshape(-1, 3) - eye
            # Tiny three-column dot products should not fan out into BLAS
            # worker threads as the detailed vehicle increases vertex count.
            depth = np.einsum("ij,j->i", rel, forward)
            ok = depth > 1e-3
            with np.errstate(divide="ignore", invalid="ignore"):
                u = view.width / 2 - .5 + view.focal_px * np.einsum("ij,j->i", rel, right) / depth
                v = view.height / 2 - .5 + view.focal_px * np.einsum("ij,j->i", rel, down) / depth
        else:
            u, v, ok = view.project(points)
        # Giới hạn toạ độ để không truyền số vô cực/cực lớn vào QPainter.
        good = ok & np.isfinite(u) & np.isfinite(v) & (np.abs(u) < 1e5) & (np.abs(v) < 1e5)
        return np.column_stack((u, v)), good

    def _lines(self, painter, view, segments):
        segments = np.asarray(segments, np.float64).reshape(-1, 2, 3)
        if self._line_cache_view != view:
            self._line_cache_view = view
            self._line_cache.clear()
            self._line_cache_bytes = 0
        # So đúng byte để nhận cả sửa tại chỗ; không làm tròn hay giản lược đường.
        key = segments.tobytes()
        entry = self._line_cache.get(key)
        if entry is None:
            projected, valid = self._project(view, segments.reshape(-1, 3))
            projected = projected.reshape(-1, 2, 2)
            entry = _LineCommands([QLineF(*a, *b) for (a, b), ok in zip(projected, valid.reshape(-1, 2)) if ok.all()])
            if len(key) <= LINE_CACHE_BYTES:
                while self._line_cache and (len(self._line_cache) >= 16 or
                                            self._line_cache_bytes + len(key) > LINE_CACHE_BYTES):
                    oldest = next(iter(self._line_cache))
                    self._line_cache_bytes -= len(oldest)
                    del self._line_cache[oldest]
                self._line_cache[key] = entry
                self._line_cache_bytes += len(key)
        if not entry.lines:
            return
        # QPicture làm tròn tọa độ: nét đứt hoặc không khử răng cưa cần vẽ trực tiếp
        # để giữ đúng pha nét và pixel biên, nhất là trên màn hình DPI phân số.
        if (self._dragging or self._goal_preview is not None or len(key) > LINE_CACHE_BYTES
                or not painter.testRenderHint(QPainter.RenderHint.Antialiasing)
                or painter.pen().style() != Qt.PenStyle.SolidLine):
            painter.drawLines(entry.lines)
            return
        style = (painter.pen(), painter.renderHints(), painter.opacity(), painter.compositionMode())
        if entry.picture is None or entry.style != style:
            # Biên dịch dãy QLineF một lần, tránh chuyển hàng nghìn wrapper Python sang Qt ở mỗi khung.
            picture = QPicture()
            record = QPainter(picture)
            try:
                record.setPen(style[0])
                record.setRenderHints(style[1])
                record.setOpacity(style[2])
                record.setCompositionMode(style[3])
                record.drawLines(entry.lines)
            finally:
                record.end()
            entry.picture, entry.style = picture, style
        painter.drawPicture(0, 0, entry.picture)

    @staticmethod
    def _poly(painter, xy):
        painter.drawPolygon(xy if isinstance(xy, QPolygonF) else QPolygonF([QPointF(*p) for p in xy]))

    @staticmethod
    def _quad_geometry(body, top_edges):
        """Từng mặt thân/tấm đứng như trước, gom thành mảng để chiếu một lượt."""
        corners = [(body.x_min, body.y_min), (body.x_max, body.y_min),
                   (body.x_max, body.y_max), (body.x_min, body.y_max)]
        box = np.array([[x, y, z] for z in (0, s3.BODY_HEIGHT_M) for x, y in corners])
        faces = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
        body_quads = box[np.asarray(faces)]
        body_centers = body_quads.mean(axis=1)
        body_count = len(body_quads)
        if top_edges is None or not len(top_edges):
            return body_quads, body_centers, body_count
        top_edges = np.asarray(top_edges)
        bottom_edges = top_edges.copy()
        bottom_edges[:, :, 2] = 0
        walls = np.stack((bottom_edges[:, 0], bottom_edges[:, 1], top_edges[:, 1], top_edges[:, 0]), axis=1)
        # Tính tâm tấm trước khi ghép hai dtype; giữ độ chính xác của phép sắp xếp cũ.
        centers = np.concatenate((body_centers, walls.mean(axis=1)), axis=0)
        return np.concatenate((body_quads, walls), axis=0), centers, body_count

    @classmethod
    def _project_quads(cls, view, quads, centers):
        """Chiếu toàn bộ đỉnh, bỏ mặt không hợp lệ, xếp xa trước (giữ thứ tự khi cùng độ sâu)."""
        uv, ok = cls._project(view, quads.reshape(-1, 3))
        visible = np.flatnonzero(ok.reshape(-1, 4).all(axis=1))
        eye, _, _, forward = _view_basis(view)
        # Chỉ sắp các mặt khả kiến. Không đưa giá trị NaN/inf vào sắp xếp hay QPainter.
        depth = (centers[visible] - eye) @ forward
        finite = np.isfinite(depth)
        order = visible[finite][np.argsort(-depth[finite], kind="stable")]
        return order, uv.reshape(-1, 4, 2)[order]

    def _draw_vehicle_shadow(self, painter, view):
        polygons, colors = _vehicle_shadow(self.body)
        key = (view, self.body)
        if key != self._shadow_cache_key:
            self._shadow_cache.clear()
            self._shadow_cache_key = key
        simulated = (self.plan_overlay.simulated_vehicle
                     if self.plan_overlay is not None else None)
        poses = (None,) + tuple(p for p in (simulated, self._display_goal()) if p is not None)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for pose in poses:
            if pose is not None and not np.isfinite(pose).all():
                continue
            pose_key = None if pose is None else tuple(pose)
            projected = self._shadow_cache.get(pose_key)
            if projected is None:
                geometry = polygons
                if pose is not None:
                    x, y, yaw = pose
                    c, s = math.cos(yaw), math.sin(yaw)
                    rotation = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
                    geometry = polygons @ rotation.T + [x, y, 0]
                uv, valid = self._project(view, geometry.reshape(-1, 3))
                uv = uv.reshape(polygons.shape[0], polygons.shape[1], 2)
                valid = valid.reshape(polygons.shape[:2]).all(axis=1)
                projected = tuple((QPolygonF([QPointF(*p) for p in polygon]), color)
                                  for polygon, visible, color in zip(uv, valid, colors) if visible)
                self._shadow_cache[pose_key] = projected
                # Hai xe đứng yên và các tư thế gần nhất; không tích lũy lịch sử chuyển động.
                while len(self._shadow_cache) > 4:
                    self._shadow_cache.popitem(last=False)
            self._shadow_cache.move_to_end(pose_key)
            for polygon, color in projected:
                painter.setBrush(color)
                self._poly(painter, polygon)
        painter.restore()

    @staticmethod
    def _paint_face(painter, command):
        polygon, fill, wall = command
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(polygon)
        if wall:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(QColor('#e9c49b'), 1.0))
            painter.drawLine(QLineF(polygon[2], polygon[3]))

    def _wall_color(self,index):
        """Ánh sáng minh họa theo hướng tấm, không tạo vân tại khe giữa hai tia."""
        if self.walls is None:return QColor('#96775e')
        edge=self.walls.top_edges[index]
        delta=edge[1,:2]-edge[0,:2]
        length=max(float(np.linalg.norm(delta)),1e-9)
        light=.78+.22*abs(float(delta[0]-delta[1]))/(length*math.sqrt(2))
        return QColor.fromRgbF(.68*light,.53*light,.39*light)

    def _paint_sorted_faces(self, painter, view, order, polygons, colors, body_count, moving, goal):
        """Nhớ nhóm mặt xe đứng yên, xen tường và xe động theo đúng thứ tự độ sâu.

        Vòng C1 mới chỉ đổi tường; không biên dịch lại hình xe đứng yên mỗi vòng.
        Nhóm QPicture vẫn tách ở từng mặt xen vào, giữ nguyên che khuất và vật liệu.
        """
        # Xem trước có xe ảo chuyển động: tường thường đứng yên nên giữ nhóm cả tường.
        # Quan sát trực tiếp: xe ở gốc cảnh, tường đổi theo C1 nên chỉ nhớ các mặt xe.
        has_moving_vehicle = bool(moving.any())
        key = (view, self.body, self.wheelbase, goal, has_moving_vehicle,
               id(self.walls) if has_moving_vehicle else None)
        block_size = 24
        dynamic = moving[order] if has_moving_vehicle else (order >= body_count)
        visible = None
        if self._motion_clip is not None:
            # Chỉ bỏ thao tác vẽ ngoài vùng đã xóa; danh sách độ sâu/cache vẫn giữ nguyên toàn cảnh.
            clip = self._motion_clip
            lo_uv, hi_uv = polygons.min(axis=1), polygons.max(axis=1)
            visible = ((hi_uv[:, 0] >= clip.left()-2) & (lo_uv[:, 0] <= clip.right()+2) &
                       (hi_uv[:, 1] >= clip.top()-2) & (lo_uv[:, 1] <= clip.bottom()+2))
        static_visible = None if visible is None else visible[~dynamic]

        def command(index, uv):
            wall = bool(index >= body_count)
            fill=colors[index] if not wall else self._wall_color(index-body_count)
            return (QPolygonF([QPointF(*point) for point in uv]),
                    fill, wall)

        if self._dragging or self._goal_preview is not None:
            # These projections change on every mouse move; building throwaway
            # blocks costs more than drawing the same full-detail faces once.
            for index, uv in zip(order, polygons):
                self._paint_face(painter, command(index, uv))
            return

        if key != self._static_faces_key:
            commands = tuple(command(index, uv) for index, uv, moving_face in zip(order, polygons, dynamic)
                             if not moving_face)
            blocks = []
            for start in range(0, len(commands), block_size):
                picture = QPicture()
                record = QPainter(picture)
                try:
                    for item in commands[start:start + block_size]:
                        self._paint_face(record, item)
                finally:
                    record.end()
                blocks.append(picture)
            self._static_face_commands = commands
            self._static_face_blocks = tuple(blocks)
            self._static_faces_key = key
            self._static_faces_refs = (self.walls,) if has_moving_vehicle else ()

        def static_run(start, end):
            while start < end:
                stop = min(start + block_size, len(self._static_face_commands))
                if start % block_size == 0 and stop <= end:
                    if static_visible is None or static_visible[start:stop].any():
                        painter.drawPicture(0, 0, self._static_face_blocks[start // block_size])
                    start = stop
                else:
                    if static_visible is None or static_visible[start]:
                        self._paint_face(painter, self._static_face_commands[start])
                    start += 1

        offset = 0
        vehicle_paint_ready = False
        for count, position in enumerate(np.flatnonzero(dynamic)):
            static_end = int(position) - count
            if offset < static_end:
                static_run(offset, static_end)
                vehicle_paint_ready = False
            if visible is None or visible[position]:
                if order[position] >= body_count:
                    self._paint_face(painter, command(order[position], polygons[position]))
                    vehicle_paint_ready = False
                else:
                    if not vehicle_paint_ready:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                        painter.setPen(Qt.PenStyle.NoPen)
                        vehicle_paint_ready = True
                    painter.setBrush(colors[order[position]])
                    self._poly(painter, polygons[position])
            offset = static_end
        static_run(offset, len(self._static_face_commands))

    def _motion_damage(self, view, old_pose, new_pose):
        """Bao cả thân, bóng và nhãn ở hai tư thế; chiếu không đủ chắc chắn thì vẽ lại toàn cảnh."""
        if old_pose is None or new_pose is None:
            return None
        body = self.body
        corners = np.array([[x, y, z]
                            for x in (body.x_min-.04, body.x_max+.04)
                            for y in (body.y_min-.04, body.y_max+.04) for z in (0., .17)])
        damage = QRectF()
        font = self.font()
        font.setBold(True)
        metrics = QFontMetricsF(font)
        for pose in (old_pose, new_pose):
            if not np.isfinite(pose).all():
                return None
            x, y, yaw = pose
            c, s = math.cos(yaw), math.sin(yaw)
            rotation = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            uv, valid = self._project(view, corners @ rotation.T + [x, y, 0])
            label, label_ok = self._project(view, np.array([[x, y, .14]]))
            if not valid.all() or not label_ok.all():
                return None
            low, high = uv.min(axis=0), uv.max(axis=0)
            region = QRectF(QPointF(*low), QPointF(*high))
            region = region.united(metrics.boundingRect("Xe ảo").translated(label[0, 0]+8, label[0, 1]-8))
            damage = damage.united(region.adjusted(-4, -4, 4, 4))
        return damage.toAlignedRect().intersected(self.rect())

    def _draw_observation_floor(self,painter,view):
        """Cache lớp phủ tia đo trong hệ mét; để nguyên nền UNKNOWN ở ngoài."""
        key=(id(self.evidence),view,self.body,self.devicePixelRatioF())
        if key!=self._coverage_key:
            path=QPainterPath();path.setFillRule(Qt.FillRule.WindingFill)
            triangles=getattr(self.evidence,'observed_triangles',None)
            if triangles is not None and len(triangles):
                uv,visible=self._project(view,triangles.reshape(-1,3))
                contours=lo.observation_contours(triangles[visible.reshape(-1,3).all(axis=1)])
                for contour in contours:
                    points,_=self._project(view,contour)
                    path.addPolygon(QPolygonF([QPointF(*p) for p in points]));path.closeSubpath()
            self._coverage_key,self._coverage_path=key,path
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor('#243b49'))
        painter.drawPath(self._coverage_path)
        painter.restore()

    def paintEvent(self, event):
        view = self._current_view()
        dpr = self.devicePixelRatioF()
        refs = (self.evidence, self.walls, self.plan_overlay)
        key = (view, self.body, self.wheelbase, tuple(map(id, refs)), self.goal_mode, self.goal_editable,
               self._goal_preview, self.font().toString(), self.palette().cacheKey(), dpr)
        if key == self._frame_key and self._frame_cache is not None:
            screen = QPainter(self)
            screen.drawPixmap(0, 0, self._frame_cache)
            screen.end()
            return
        overlay = self.plan_overlay
        pose = overlay.simulated_vehicle if overlay is not None else None
        fixed_overlay = None if overlay is None else (id(overlay.slots), id(overlay.path), id(overlay.obstacles),
            overlay.chosen, overlay.goal, overlay.draft_goal, repr(overlay.goal_context))
        static_key = (view, self.body, self.wheelbase, id(self.evidence), id(self.walls),
                      fixed_overlay, self.goal_mode, self.goal_editable, self._goal_preview,
                      self.font().toString(), self.palette().cacheKey(), dpr)
        clip = (self._motion_damage(view, self._motion_pose, pose)
                if (self._frame_cache is not None and static_key == self._motion_static_key
                    and not math.isclose(view.elevation_deg, 90., abs_tol=1e-8)) else None)
        # Sao chép ảnh đục rồi xóa/vẽ đúng vùng thay đổi: không chồng thêm alpha lên tường hoặc bóng cũ.
        frame = (QPixmap(self._frame_cache) if clip is not None else
                 QPixmap(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))))
        frame.setDevicePixelRatio(dpr)
        painter = QPainter(frame)
        self._motion_clip = clip
        if clip is not None:
            painter.setClipRect(clip)
        painter.setFont(self.font())
        background=QLinearGradient(0,0,0,self.height())
        background.setColorAt(0,QColor('#101a25'));background.setColorAt(1,QColor('#172430'))
        painter.fillRect(self.rect(),background)
        # Nền mặc định UNKNOWN cả phía sau biên vật, không chỉ các góc thiếu tia.
        painter.fillRect(self.rect(),_unknown_brush())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._draw_observation_floor(painter,view)

        # Lưới chỉ để thấy tỷ lệ; nền không phải vùng LiDAR xác nhận là trống.
        r = lo.MAX_RANGE_M
        grid = []
        for value in np.arange(-r, r + 1e-9, GRID_SPACING_M):
            grid += [((value, -r, 0), (value, r, 0)), ((-r, value, 0), (r, value, 0))]
        painter.setPen(QPen(QColor(93,125,149,45), 1))
        self._lines(painter, view, grid)
        self._draw_vehicle_shadow(painter, view)
        self._draw_plan_overlay(painter, view)

        evidence = self.evidence
        if evidence is not None:
            origin = np.asarray(self.lidar_xy)
            sectors = np.flatnonzero(~evidence.covered)
            ang = (sectors + 0.5) * (2 * math.pi / len(evidence.covered))
            vec = np.column_stack((np.cos(ang), np.sin(ang)))
            a = np.column_stack((origin + 0.30 * vec, np.full(len(vec), s3.LIDAR_HEIGHT_M)))
            b = np.column_stack((origin + 0.38 * vec, np.full(len(vec), s3.LIDAR_HEIGHT_M)))
            painter.setPen(QPen(QColor("#8996a0"), 2, Qt.PenStyle.DashLine))
            self._lines(painter, view, np.stack((a, b), axis=1))

        # Car and walls share projection/depth sorting. No model/GPU asset load
        # on each frame; all decoration stays within the active metric footprint.
        top_edges = self.walls.top_edges if self.walls is not None else None
        model, centers, colors, normals = _vehicle_faces(self.body, self.wheelbase)
        quads = model
        moving = np.zeros(len(quads), bool)
        simulated = self.plan_overlay.simulated_vehicle if self.plan_overlay is not None else None
        goal = self._display_goal()
        for pose, paint, is_moving in ((simulated, "#b6a0ef", True), (goal, "#35d595", False)):
            if pose is None or not np.isfinite(pose).all():
                continue
            ghost, ghost_centers, ghost_colors, ghost_normals = _vehicle_faces(self.body, self.wheelbase, paint)
            x, y, yaw = pose
            c, s = math.cos(yaw), math.sin(yaw)
            rotation = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            ghost = ghost @ rotation.T + [x, y, 0]
            quads = np.concatenate((quads, ghost))
            centers = np.concatenate((centers, ghost_centers @ rotation.T + [x, y, 0]))
            colors += ghost_colors
            normals = np.concatenate((normals, ghost_normals @ rotation.T))
            moving = np.concatenate((moving, np.full(len(ghost), is_moving, bool)))
        eye, _, _, _ = _view_basis(view)
        facing = (normals[:, 2] > 1e-6 if math.isclose(view.elevation_deg, 90., abs_tol=1e-8)
                  else np.einsum("ij,ij->i", normals, eye - centers) > 1e-9)
        # Hide undersides/back faces instead of painting them through cabin glass.
        quads, centers = quads[facing], centers[facing]
        moving = moving[facing]
        colors = tuple(color for color, visible in zip(colors, facing) if visible)
        body_count = len(quads)
        if top_edges is not None and len(top_edges):
            wall_quads, wall_centers, n = self._quad_geometry(self.body, top_edges)
            quads = np.concatenate((quads, wall_quads[n:]))
            centers = np.concatenate((centers, wall_centers[n:]))
            moving = np.concatenate((moving, np.zeros(len(wall_quads) - n, bool)))
        order, polygons = self._project_quads(view, quads, centers)
        self._paint_sorted_faces(painter, view, order, polygons, colors, body_count, moving, goal)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if simulated is not None:
            label, visible = self._project(view, np.array([[simulated[0], simulated[1], .14]]))
            if visible[0]:
                painter.setPen(QColor("#c2a5ff"))
                painter.drawText(QPointF(label[0, 0] + 8, label[0, 1] - 8), "Xe ảo")

        if evidence is not None:
            point_key = (view, id(evidence), s3.LIDAR_HEIGHT_M)
            if point_key != self._point_cache_key:
                points = np.column_stack((evidence.points, np.full(len(evidence.points), s3.LIDAR_HEIGHT_M)))
                uv, ok = self._project(view, points)
                self._point_cache = QPolygonF([QPointF(*p) for p in uv[ok]])
                self._point_cache_key = point_key
            painter.setPen(QPen(QColor("#f5ce8b"), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if not self._point_cache.isEmpty():
                painter.drawPoints(self._point_cache)
        else:
            painter.setPen(QColor(theme.TEXT_DIM))
            text = "Không có vòng LiDAR mới — chưa biết môi trường"
            # chữ ở mép trên để không đè lên hình xe hay ô/đường
            painter.drawText(self.rect().adjusted(0, 48, 0, 0), Qt.AlignmentFlag.AlignHCenter, text)
        self._draw_goal_control(painter, view, goal)
        self._draw_metric_reference(painter)
        painter.end()
        self._frame_cache, self._frame_key, self._frame_refs = frame, key, refs
        # Nhớ đúng xe ảo để xóa cả vị trí cũ ở khung sau, không lấy tư thế xe đích.
        self._motion_static_key, self._motion_pose = static_key, simulated
        self._motion_clip = None
        screen = QPainter(self)
        screen.drawPixmap(0, 0, frame)
        screen.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._reset_drag()
            hit = self._goal_hit_at(event.position())
            if hit is not None:
                ground = self.ground_point_at(event.position().x(), event.position().y())
                if ground is not None:
                    goal = self._display_goal()
                    self._target_drag = _TargetDrag(hit, goal, ground, self._current_view())
                    self._goal_preview = goal
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self.update()
                return
            if self.goal_mode:
                start = self.ground_point_at(event.position().x(), event.position().y())
                if start is not None:
                    goal = self.plan_overlay.goal if self.plan_overlay is not None else None
                    yaw = goal[2] if goal is not None and math.isfinite(goal[2]) else 0.0
                    self._goal_drag = (event.position(), start, yaw)
                    self._goal_preview = (*start, yaw)
                    self.update()
                return
            self._drag = (event.position(), self.view)
            self._dragging = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._target_drag is not None:
            preview = self._target_at_position(event.position())
            self._goal_preview = preview if self._target_drag is not None else None
            self.update()
            return
        if self.goal_mode:
            if self._goal_drag is not None:
                self._goal_preview = self._goal_at_position(event.position())
                self.update()
            return
        if self._drag is not None:
            p, base = self._drag
            delta = event.position() - p
            if not self._dragging and abs(delta.x()) + abs(delta.y()) < CLICK_PX:
                return
            if not self._dragging:
                self._dragging = True                # 07/12/2026: chỉ bỏ góc nhìn đặt sẵn khi kéo thật
                if self.on_manual_view:
                    self.on_manual_view()
            self.view = replace(base, azimuth_deg=base.azimuth_deg - .4 * delta.x(),
                                elevation_deg=max(15, min(89.5, base.elevation_deg + .3 * delta.y())))
            self.update()
        elif self.goal_editable:
            hit = self._goal_hit_at(event.position())
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit == "rotate" else
                           Qt.CursorShape.SizeAllCursor if hit == "translate" else
                           Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._target_drag is not None:
            goal = self._target_at_position(event.position())
            accepted = self.plan_overlay.goal if self.plan_overlay is not None else None
            unchanged = (goal is not None and accepted is not None
                         and np.allclose(goal, accepted, rtol=0., atol=1e-10))
            self._reset_drag()
            self.update()
            if goal is not None and not unchanged and self.on_goal_selected is not None:
                self.on_goal_selected(*goal)
            return
        if self.goal_mode:
            goal = self._goal_at_position(event.position())
            self._reset_drag()
            self.update()
            if goal is not None and self.on_goal_selected is not None:
                self.on_goal_selected(*goal)
            return
        clicked = (self._drag is not None and not self._dragging
                   and event.button() == Qt.MouseButton.LeftButton)
        self._drag = None
        self._dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if clicked and self.on_slot_clicked is not None:
            index = self.slot_at(event.position().x(), event.position().y())
            if index is not None:
                self.on_slot_clicked(index)

    def wheelEvent(self, event):
        self._reset_drag()
        distance = self.view.distance_m * 1.1 ** (-event.angleDelta().y() / 120.0)
        self.view = replace(self.view, distance_m=max(.6, min(8.0, distance)))
        self.update()

    def resizeEvent(self, event):
        self._reset_drag()
        super().resizeEvent(event)

    def hideEvent(self, event):
        self._reset_drag()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._reset_drag()
            self.update()
        super().changeEvent(event)


def _overlay_key(overlay: PlanOverlay | None):
    if overlay is None:
        return None
    slots = tuple((i, tuple(np.round(np.asarray(c, float), 4).ravel())) for i, c in overlay.slots)
    path = tuple((tuple(np.round(np.asarray(p, float), 4).ravel()), d) for p, d in overlay.path)
    obstacles = tuple(tuple(np.round(np.asarray(c, float), 4).ravel()) for c in overlay.obstacles)
    return (slots, overlay.chosen, path, obstacles, overlay.goal, overlay.simulated_vehicle,
            overlay.draft_goal, overlay.goal_context)


def _overlay_edit_key(overlay: PlanOverlay | None):
    """Cancel edits on map/goal/frame changes, not on path/playback refreshes.

    Exact snapshots also catch sub-millimetre edits and caller-owned NumPy arrays
    changed in place; rounded draw keys alone are not safe gesture identities.
    """
    if overlay is None:
        return None
    def geometry(points):
        array = np.asarray(points, np.float64)
        return array.shape, array.tobytes()
    return (tuple((i, geometry(c)) for i, c in overlay.slots), overlay.chosen,
            tuple(geometry(c) for c in overlay.obstacles), overlay.goal,
            overlay.draft_goal, overlay.goal_context)
