"""Vẽ cảnh 3D Gaussian Splatting bằng OpenGL 3.3 (tab FSD beta, thêm 30/11/2026), không cần PyTorch hay CUDA.

```
CPU                                         GPU (mỗi khung)
├── SplatCloud → texture RGBA32F (1 lần) ─► shader: chiếu hiệp phương sai 3D thành elip 2D (như 3DGS gốc)
├── sắp xếp xa → gần (luồng nền, ≈ 10 Hz) ► vẽ instanced, trộn alpha từ sau ra trước
└── tư thế xe trên bản đồ ─────────────────► camera ảo bám xe, mô hình xe, LiDAR, vật mới (khối cam)
```

Thứ tự sắp xếp có thể trễ một nhịp so với góc nhìn (như các trình xem 3DGS trên web): xoay nhanh thì vài hạt chồng sai
thứ tự trong chốc lát. Xe, LiDAR và vật mới vẽ đè lên cảnh (không bị cảnh che).
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import math

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QMatrix4x4, QVector2D, QVector3D
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLPixelTransferOptions, QOpenGLShader, QOpenGLShaderProgram,
                              QOpenGLTexture, QOpenGLVertexArrayObject)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from autopark.perception.gaussian_splat import TEXTURE_WIDTH, SplatCloud
from autopark.perception.tof_overlay import TOF_DISPLAY_Z_M, TofOverlayFrame
from autopark.ui.surround_3d_gl import (BG_BOTTOM, BG_TOP, FLAT_FS, FLAT_VS, GL_BLEND, GL_COLOR_BUFFER_BIT,
                                        GL_DEPTH_BUFFER_BIT, GL_DEPTH_TEST, GL_FLOAT, GL_ONE_MINUS_SRC_ALPHA,
                                        GL_LINES, GL_POINTS, GL_PROGRAM_POINT_SIZE, GL_SRC_ALPHA, GL_TRIANGLES, _format, _rgb,
                                        car_mesh)

GL_ONE = 0x0001

SPLAT_VS = """#version 330 core
layout(location = 0) in vec2 corner;          // góc hình vuông −1..1
layout(location = 1) in float splatIndex;     // chỉ số Gaussian theo thứ tự xa → gần
uniform sampler2D data;
uniform int texWidth;
uniform mat4 view;
uniform mat4 proj;
uniform vec2 focal;                           // tiêu cự (điểm ảnh)
uniform vec2 viewport;                        // kích thước khung (điểm ảnh)
out vec4 vColor;
out vec2 vCoord;
vec4 fetch(int i) { return texelFetch(data, ivec2(i % texWidth, i / texWidth), 0); }
void main() {
    int base = int(splatIndex + 0.5) * 4;
    vec4 t0 = fetch(base), t1 = fetch(base + 1), t2 = fetch(base + 2), t3 = fetch(base + 3);
    vec4 cam = view * vec4(t0.xyz, 1.0);
    if (cam.z > -0.01) { gl_Position = vec4(0.0, 0.0, 2.0, 1.0); return; }    // sau lưng camera ảo
    vec4 clip = proj * cam;
    mat3 S = mat3(t1.x, t1.y, t1.z,  t1.y, t1.w, t2.x,  t1.z, t2.x, t2.y);
    float z = -cam.z;
    // Jacobi của phép chiếu (u phải, v lên) theo (x, y, z) hệ camera OpenGL; cột theo kiểu GLSL
    mat3 J = mat3(focal.x / z, 0.0, 0.0,
                  0.0, focal.y / z, 0.0,
                  focal.x * cam.x / (z * z), focal.y * cam.y / (z * z), 0.0);
    mat3 T = J * mat3(view);
    mat3 C = T * S * transpose(T);
    float a = C[0][0] + 0.3, b = C[0][1], d = C[1][1] + 0.3;               // +0,3: lọc khử răng cưa như 3DGS
    float mid = 0.5 * (a + d);
    float rad = sqrt(max(0.25 * (a - d) * (a - d) + b * b, 0.0));
    float l1 = mid + rad, l2 = max(mid - rad, 0.1);
    vec2 v1 = abs(b) > 1e-8 ? normalize(vec2(b, l1 - a)) : (a >= d ? vec2(1.0, 0.0) : vec2(0.0, 1.0));
    vec2 v2 = vec2(-v1.y, v1.x);
    vec2 ax1 = min(3.0 * sqrt(l1), 1024.0) * v1;
    vec2 ax2 = min(3.0 * sqrt(l2), 1024.0) * v2;
    vec2 offset = (corner.x * ax1 + corner.y * ax2) * 2.0 / viewport;
    gl_Position = clip + vec4(offset * clip.w, 0.0, 0.0);
    vCoord = corner * 3.0;                                                  // đơn vị độ lệch chuẩn
    vColor = vec4(t2.z, t2.w, t3.x, t0.w);
}
"""

SPLAT_FS = """#version 330 core
in vec4 vColor;
in vec2 vCoord;
out vec4 color;
void main() {
    float alpha = vColor.a * exp(-0.5 * dot(vCoord, vCoord));
    if (alpha < 1.0 / 255.0) discard;
    color = vec4(vColor.rgb * alpha, alpha);                                // nhân sẵn alpha
}
"""

MODEL_VS = """#version 330 core
layout(location = 0) in vec3 pos;
layout(location = 1) in vec3 normal;
layout(location = 2) in vec4 rgba;
uniform mat4 mvp;
uniform mat4 model;
out vec3 vNormal;
out vec4 vColor;
out vec3 vPos;
void main() {
    vNormal = mat3(model) * normal; vColor = rgba;
    vec4 world = model * vec4(pos, 1.0); vPos = world.xyz;
    gl_Position = mvp * world;
}
"""

MODEL_FS = """#version 330 core
in vec3 vNormal;
in vec4 vColor;
in vec3 vPos;
out vec4 color;
uniform vec3 eye;
void main() {
    vec3 n = normalize(vNormal);
    if (dot(n, eye - vPos) < 0.0) n = -n;
    vec3 light = normalize(vec3(-0.35, 0.45, 0.82));
    float diffuse = max(dot(n, light), 0.0);
    vec3 view = normalize(eye - vPos);
    float spec = pow(max(dot(reflect(-light, n), view), 0.0), 40.0) * (vColor.a < 0.99 ? 1.0 : 0.35);
    float rim = pow(1.0 - max(dot(n, view), 0.0), 3.0) * 0.25;
    color = vec4(vColor.rgb * (0.40 + 0.20 * (0.5 + 0.5 * n.z) + 0.50 * diffuse) + vec3(spec + rim), 1.0);
}
"""

QUAD = np.array([[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]], np.float32)
RESORT_MOVE_M = 0.02
RESORT_TURN_RAD = math.radians(1.5)


class ChaseCamera:
    """Camera ảo bám xe trong hệ bản đồ: đặt sau-trên xe, nhìn về phía trước; đi theo mượt (lọc thông thấp)."""

    def __init__(self, *, azimuth_deg=180.0, elevation_deg=20.0, distance_m=0.95, ahead_m=0.42, fov_deg=64.0):
        self.azimuth_deg, self.elevation_deg = azimuth_deg, elevation_deg
        self.distance_m, self.ahead_m, self.fov_deg = distance_m, ahead_m, fov_deg
        self.top_down = False
        self._pose: np.ndarray | None = None       # tư thế xe đã lọc (x, y, góc)

    def preset(self, key: str) -> None:
        self.top_down = key == "tren"
        values = {"bam_sau": (180.0, 20.0, 0.95, 0.42), "bam_cao": (180.0, 40.0, 1.45, 0.50),
                  "nhin_lui": (0.0, 22.0, 0.95, -0.25), "tren": (180.0, 89.0, 1.8, 0.10)}[key]
        self.azimuth_deg, self.elevation_deg, self.distance_m, self.ahead_m = values

    def follow(self, vehicle_pose, rate: float = 0.25) -> None:
        pose = np.asarray(vehicle_pose, np.float64)
        if self._pose is None or np.hypot(*(pose[:2] - self._pose[:2])) > 1.0:
            self._pose = pose.copy()                  # mới khớp hoặc nhảy xa: đặt thẳng
            return
        d = (pose[2] - self._pose[2] + math.pi) % (2 * math.pi) - math.pi
        self._pose[:2] += (pose[:2] - self._pose[:2]) * rate
        self._pose[2] += d * rate

    @property
    def pose(self) -> np.ndarray | None:
        return self._pose

    def eye_target(self) -> tuple[np.ndarray, np.ndarray]:
        x, y, th = self._pose if self._pose is not None else (0.0, 0.0, 0.0)
        target = np.array([x + self.ahead_m * math.cos(th), y + self.ahead_m * math.sin(th), 0.03])
        az, el = th + math.radians(self.azimuth_deg), math.radians(min(self.elevation_deg, 89.0))
        eye = target + self.distance_m * np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az),
                                                   math.sin(el)])
        return eye, target


def depth_order(positions: np.ndarray, eye: np.ndarray, forward: np.ndarray) -> np.ndarray:
    """Chỉ số Gaussian từ xa tới gần theo hướng nhìn (float32 cho thuộc tính instanced)."""
    depth = positions @ forward.astype(np.float32) - float(np.dot(eye, forward))
    return np.argsort(-depth, kind="stable").astype(np.float32)


def model_matrix(pose) -> QMatrix4x4:
    x, y, th = (float(v) for v in pose)
    m = QMatrix4x4()
    m.translate(x, y, 0.0)
    m.rotate(math.degrees(th), 0.0, 0.0, 1.0)
    return m


class SplatGLWidget(QOpenGLWidget):
    """Cảnh 3DGS + xe bám theo. `set_cloud`, `set_vehicle_pose`, `set_lidar`, `set_new_objects`."""

    def __init__(self, parent=None, *, body=None):
        super().__init__(parent)
        from autopark.perception.surround_view import BODY
        self.setFormat(_format())
        self.setMinimumSize(420, 280)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.body = body or BODY
        self.camera = ChaseCamera()
        self.cloud: SplatCloud | None = None
        self._cloud_dirty = False
        self._order: np.ndarray | None = None
        self._order_dirty = False
        self._sorter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="autopark-splat-sort")
        self._sort_job: Future | None = None
        self._sorted_for: tuple[np.ndarray, np.ndarray] | None = None
        self._vehicle_pose: np.ndarray | None = None
        self._lidar = np.zeros((0, 7), np.float32)
        self._new_tris = np.zeros((0, 7), np.float32)
        self._extras_dirty = True
        self._tof_lines = np.zeros((0, 7), np.float32)
        self._tof_dirty = True
        self._drag: tuple[QPointF, float, float] | None = None
        self.on_manual_view = None
        self._ready = False
        self.error: Exception | None = None
        self.frames_drawn = 0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ------------------------------------------------------------------ đầu vào
    def set_cloud(self, cloud: SplatCloud | None) -> None:
        self.cloud = cloud
        self._order, self._sorted_for = None, None
        self._cloud_dirty = True
        self.update()

    def set_vehicle_pose(self, pose) -> None:
        self._vehicle_pose = None if pose is None else np.asarray(pose, np.float64)
        if pose is None:
            self.camera._pose = None
            self.set_tof_overlay(None)
        self.update()

    def set_lidar(self, points_xy: np.ndarray | None, new_mask: np.ndarray | None = None, z: float = 0.16,
                  *, uncertain_mask: np.ndarray | None = None) -> None:
        if points_xy is None or len(points_xy) == 0:
            self._lidar = np.zeros((0, 7), np.float32)
        else:
            pts = np.asarray(points_xy, np.float32).reshape(-1, 2)
            colors = np.tile(np.array(_rgb("#ffd166", 0.9), np.float32), (len(pts), 1))
            if new_mask is not None:
                colors[np.asarray(new_mask, bool)] = _rgb("#ff8a3d", 1.0)
            if uncertain_mask is not None:
                colors[np.asarray(uncertain_mask, bool)] = _rgb("#d6a9ff", 0.95)
            self._lidar = np.hstack([pts, np.full((len(pts), 1), z, np.float32), colors]).astype(np.float32)
        self._extras_dirty = True

    def set_new_objects(self, walls) -> None:
        """Vật mới (LiDAR thấy mà bản đồ không có): `live_obstacles.Walls` trong hệ bản đồ, vẽ khối cam trong suốt."""
        if walls is None or walls.empty:
            self._new_tris = np.zeros((0, 7), np.float32)
        else:
            color = np.tile(np.array(_rgb("#ff8a3d", 0.55), np.float32), (len(walls.triangles), 1))
            self._new_tris = np.hstack([walls.triangles, color]).astype(np.float32)
        self._extras_dirty = True

    @staticmethod
    def _tof_world_vertices(frame: TofOverlayFrame | None, pose) -> np.ndarray:
        """Cung ToF tách riêng khỏi LiDAR/khối đứng; chỉ đổi hệ khi pose hiện tại hợp lệ."""
        if frame is None or not frame.fresh or pose is None:
            return np.zeros((0, 7), np.float32)
        pose = np.asarray(pose, np.float64)
        if pose.shape != (3,) or not np.isfinite(pose).all():
            return np.zeros((0, 7), np.float32)
        c, s = math.cos(pose[2]), math.sin(pose[2])
        vertices = []
        for reading in frame.readings:
            if not reading.valid or reading.health is False or len(reading.arc_xy) < 2:
                continue
            xy = np.asarray(reading.arc_xy, np.float64)
            if not np.isfinite(xy).all():
                continue
            world = np.column_stack((pose[0] + c * xy[:, 0] - s * xy[:, 1],
                                     pose[1] + s * xy[:, 0] + c * xy[:, 1],
                                     np.full(len(xy), TOF_DISPLAY_Z_M)))
            segments = np.stack((world[:-1], world[1:]), axis=1)
            if reading.health is None:  # nét đứt: firmware cũ không có health riêng
                segments = segments[::2]
            xyz = segments.reshape(-1, 3)
            colors = np.tile(_rgb("#4de0f5", 0.95), (len(xyz), 1))
            vertices.append(np.hstack((xyz, colors)))
        return np.concatenate(vertices).astype(np.float32) if vertices else np.zeros((0, 7), np.float32)

    def set_tof_overlay(self, frame: TofOverlayFrame | None, pose=None) -> None:
        vertices = self._tof_world_vertices(frame, pose)
        if not np.array_equal(vertices, self._tof_lines):
            self._tof_lines = vertices
            self._tof_dirty = True
            self.update()

    def use_preset(self, key: str) -> None:
        self.camera.preset(key)
        self.update()

    # ------------------------------------------------------------------ chuột: xoay quanh xe, lăn để phóng to
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.position(), self.camera.azimuth_deg, self.camera.elevation_deg)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self.on_manual_view is not None:
                self.on_manual_view()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            start, az, el = self._drag
            delta = event.position() - start
            self.camera.azimuth_deg = az - 0.4 * delta.x()
            self.camera.elevation_deg = min(max(el + 0.3 * delta.y(), 5.0), 89.0)
            self.camera.top_down = False
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        steps = -event.angleDelta().y() / 120.0
        self.camera.distance_m = min(max(self.camera.distance_m * (1.1 ** steps), 0.3), 6.0)
        self.update()

    # ------------------------------------------------------------------ nhịp: bám xe, sắp xếp lại
    def _tick(self) -> None:
        if self._vehicle_pose is not None:
            self.camera.follow(self._vehicle_pose)
        self._maybe_resort()
        if self.isVisible():
            self.update()

    def _view_basis(self) -> tuple[np.ndarray, np.ndarray]:
        eye, target = self.camera.eye_target()
        forward = target - eye
        return eye, forward / max(np.linalg.norm(forward), 1e-9)

    def _maybe_resort(self) -> None:
        cloud = self.cloud
        if cloud is None or len(cloud) == 0:
            return
        job = self._sort_job
        if job is not None:
            if not job.done():
                return
            self._sort_job = None
            try:
                order, basis = job.result()
            except Exception:  # noqa: BLE001 - sắp xếp hỏng: giữ thứ tự cũ, thử lại nhịp sau
                return
            if job.cloud is cloud:
                self._order, self._sorted_for, self._order_dirty = order, basis, True
        eye, forward = self._view_basis()
        last = self._sorted_for
        if last is not None and (np.linalg.norm(eye - last[0]) < RESORT_MOVE_M
                                 and float(np.dot(forward, last[1])) > math.cos(RESORT_TURN_RAD)):
            return
        positions = cloud.positions
        self._sort_job = self._sorter.submit(lambda: (depth_order(positions, eye, forward), (eye, forward)))
        self._sort_job.cloud = cloud

    # ------------------------------------------------------------------ OpenGL
    def _program(self, vs: str, fs: str) -> QOpenGLShaderProgram:
        program = QOpenGLShaderProgram(self)
        if not (program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs)
                and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs) and program.link()):
            raise RuntimeError("Lỗi shader FSD beta: " + program.log())
        return program

    def _vertex_buffer(self, program, data: np.ndarray, layout) -> list:
        vao = QOpenGLVertexArrayObject(self)
        vao.create()
        vao.bind()
        vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        vbo.create()
        vbo.bind()
        vbo.allocate(data.tobytes(), data.nbytes)
        stride = sum(n for _, n in layout) * 4
        offset = 0
        for location, size in layout:
            self.gl.glEnableVertexAttribArray(location)
            program.setAttributeBuffer(location, GL_FLOAT, offset, size, stride)
            offset += size * 4
        vao.release()
        return [vao, vbo, len(data)]

    @staticmethod
    def _refill(item: list, data: np.ndarray, width: int = 7) -> None:
        item[1].bind()
        payload = data.tobytes() if len(data) else np.zeros(width, np.float32).tobytes()
        item[1].allocate(payload, len(payload))
        item[2] = len(data)

    def initializeGL(self):
        try:
            self._initialize()
        except Exception as exc:  # noqa: BLE001 - Qt nuốt lỗi trong initializeGL: in ra và đánh dấu
            import traceback
            traceback.print_exc()
            self.error = exc

    def _initialize(self):
        self.gl = self.context().functions()
        self.egl = self.context().extraFunctions()
        from autopark.ui.surround_3d_gl import BG_FS, BG_VS
        self.bg_program = self._program(BG_VS, BG_FS)
        self.splat_program = self._program(SPLAT_VS, SPLAT_FS)
        self.model_program = self._program(MODEL_VS, MODEL_FS)
        self.flat_program = self._program(FLAT_VS, FLAT_FS)
        self._bg = self._vertex_buffer(self.bg_program, np.array([[-1, -1], [3, -1], [-1, 3]], np.float32), [(0, 2)])
        self._car = self._vertex_buffer(self.model_program, car_mesh(self.body), [(0, 3), (1, 3), (2, 4)])
        empty = np.zeros((1, 7), np.float32)
        self._points = self._vertex_buffer(self.flat_program, empty, [(0, 3), (1, 4)])
        self._new = self._vertex_buffer(self.flat_program, empty, [(0, 3), (1, 4)])
        self._tof = self._vertex_buffer(self.flat_program, empty, [(0, 3), (1, 4)])
        self._points[2] = self._new[2] = self._tof[2] = 0
        # hình vuông dùng chung + chỉ số instanced (thứ tự xa → gần)
        self._splat_vao = QOpenGLVertexArrayObject(self)
        self._splat_vao.create()
        self._splat_vao.bind()
        self._quad_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self._quad_vbo.create()
        self._quad_vbo.bind()
        self._quad_vbo.allocate(QUAD.tobytes(), QUAD.nbytes)
        self.gl.glEnableVertexAttribArray(0)
        self.splat_program.setAttributeBuffer(0, GL_FLOAT, 0, 2, 8)
        self._index_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self._index_vbo.create()
        self._index_vbo.bind()
        self._index_vbo.allocate(np.zeros(1, np.float32).tobytes(), 4)
        self.gl.glEnableVertexAttribArray(1)
        self.splat_program.setAttributeBuffer(1, GL_FLOAT, 0, 1, 4)
        self.egl.glVertexAttribDivisor(1, 1)
        self._splat_vao.release()
        self._splat_count = 0
        self._data_tex: QOpenGLTexture | None = None
        self._transfer = QOpenGLPixelTransferOptions()
        self._transfer.setAlignment(1)
        self._cloud_dirty = self.cloud is not None
        self._order_dirty = self._order is not None
        self._extras_dirty = self._tof_dirty = True
        self._ready = True

    def _upload(self) -> None:
        if self._cloud_dirty:
            self._cloud_dirty = False
            if self._data_tex is not None:
                self._data_tex.destroy()
                self._data_tex = None
            self._splat_count = 0
            if self.cloud is not None and len(self.cloud):
                texels = self.cloud.texels()
                tex = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
                tex.setSize(texels.shape[1], texels.shape[0])
                tex.setFormat(QOpenGLTexture.TextureFormat.RGBA32F)
                tex.allocateStorage()
                tex.setMinificationFilter(QOpenGLTexture.Filter.Nearest)
                tex.setMagnificationFilter(QOpenGLTexture.Filter.Nearest)
                tex.setData(QOpenGLTexture.PixelFormat.RGBA, QOpenGLTexture.PixelType.Float32,
                            np.ascontiguousarray(texels).tobytes(), self._transfer)
                self._data_tex = tex
        if self._order_dirty and self._order is not None and self.cloud is not None:
            self._order_dirty = False
            self._index_vbo.bind()
            self._index_vbo.allocate(self._order.tobytes(), self._order.nbytes)
            self._splat_count = len(self._order)
        if self._extras_dirty:
            self._extras_dirty = False
            self._refill(self._points, self._lidar)
            self._refill(self._new, self._new_tris)
        if self._tof_dirty:
            self._tof_dirty = False
            self._refill(self._tof, self._tof_lines)

    def matrices(self) -> tuple[QMatrix4x4, QMatrix4x4, np.ndarray, float]:
        eye, target = self.camera.eye_target()
        aspect = max(self.width(), 1) / max(self.height(), 1)
        hfov = math.radians(self.camera.fov_deg)
        vfov = 2 * math.atan(math.tan(hfov / 2) / max(aspect, 1e-3))
        vfov = max(vfov, math.radians(25.0))
        proj = QMatrix4x4()
        proj.perspective(math.degrees(vfov), aspect, 0.01, 40.0)
        view = QMatrix4x4()
        forward = target - eye
        up = (0.0, 0.0, 1.0) if abs(forward[2]) < 0.98 * np.linalg.norm(forward) else (
            math.cos(self.camera.pose[2]) if self.camera.pose is not None else 1.0,
            math.sin(self.camera.pose[2]) if self.camera.pose is not None else 0.0, 0.0)
        view.lookAt(QVector3D(*eye), QVector3D(*target), QVector3D(*up))
        return proj, view, eye, vfov

    def _draw(self, item, mode) -> None:
        vao, _, count = item
        if count:
            vao.bind()
            self.gl.glDrawArrays(mode, 0, count)
            vao.release()

    def paintGL(self):
        if not self._ready:
            return
        gl = self.gl
        self._upload()
        gl.glClearColor(*BG_BOTTOM, 1.0)
        gl.glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        proj, view, eye, vfov = self.matrices()
        mvp = proj * view

        gl.glDisable(GL_DEPTH_TEST)
        bg = self.bg_program
        bg.bind()
        bg.setUniformValue(bg.uniformLocation("top"), QVector3D(*BG_TOP))
        bg.setUniformValue(bg.uniformLocation("bottom"), QVector3D(*BG_BOTTOM))
        self._draw(self._bg, GL_TRIANGLES)

        if self._splat_count and self._data_tex is not None:
            dpr = self.devicePixelRatio()
            w, h = self.width() * dpr, self.height() * dpr
            fy = (h / 2) / math.tan(vfov / 2)
            s = self.splat_program
            s.bind()
            s.setUniformValue("view", view)
            s.setUniformValue("proj", proj)
            s.setUniformValue(s.uniformLocation("focal"), QVector2D(fy, fy))
            s.setUniformValue(s.uniformLocation("viewport"), QVector2D(w, h))
            s.setUniformValue(s.uniformLocation("texWidth"), TEXTURE_WIDTH)
            s.setUniformValue(s.uniformLocation("data"), 0)
            self._data_tex.bind(0)
            gl.glEnable(GL_BLEND)
            gl.glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)            # màu đã nhân alpha, vẽ từ xa tới gần
            self._splat_vao.bind()
            self.egl.glDrawArraysInstanced(GL_TRIANGLES, 0, 6, self._splat_count)
            self._splat_vao.release()
            gl.glDisable(GL_BLEND)

        gl.glEnable(GL_DEPTH_TEST)
        gl.glClear(GL_DEPTH_BUFFER_BIT)
        f = self.flat_program
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        f.bind()
        f.setUniformValue("mvp", mvp)
        f.setUniformValue(f.uniformLocation("roundDots"), 0)
        self._draw(self._new, GL_TRIANGLES)
        gl.glDisable(GL_BLEND)

        pose = self.camera.pose
        if pose is not None:
            m = self.model_program
            m.bind()
            model = model_matrix(pose)
            m.setUniformValue("mvp", mvp)
            m.setUniformValue("model", model)
            m.setUniformValue(m.uniformLocation("eye"), QVector3D(*eye))
            self._draw(self._car, GL_TRIANGLES)

        gl.glEnable(GL_BLEND)
        gl.glEnable(GL_PROGRAM_POINT_SIZE)
        f.bind()
        f.setUniformValue("mvp", mvp)
        f.setUniformValue(f.uniformLocation("roundDots"), 1)
        f.setUniformValue1f("pointSize", 6.0 * self.devicePixelRatio())
        self._draw(self._points, GL_POINTS)
        # ToF là cung hiển thị ở mặt phẳng thấp giả định, không thêm vào điểm LiDAR hoặc khối cam.
        f.setUniformValue(f.uniformLocation("roundDots"), 0)
        self._draw(self._tof, GL_LINES)
        gl.glDisable(GL_BLEND)
        self.frames_drawn += 1

    def shutdown(self) -> None:
        self._timer.stop()
        self._sorter.shutdown(wait=False, cancel_futures=True)

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)
