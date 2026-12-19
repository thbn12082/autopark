"""Vẽ xe, xe đích và tường C1 bằng OpenGL. Không đọc thiết bị hay gửi lệnh."""
import math
import logging

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QVector2D, QVector3D, QVector4D
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram,
                              QOpenGLVertexArrayObject)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from autopark.ui.lidar_schematic import PEARL, _SchematicScene, _view_basis
from autopark.ui.surround_3d_gl import _format
from autopark.ui.vehicle_surface import shaded_vehicle


_VERTEX = """#version 330 core
layout(location=0) in vec3 position;
layout(location=1) in vec3 rgb;
uniform vec3 eye, rightAxis, downAxis, forwardAxis;
uniform vec4 bodyPose;
uniform vec2 frame;
uniform float focal;
uniform int overhead;
out vec3 shade;
void main() {
    mat2 R = mat2(bodyPose.z,bodyPose.w,-bodyPose.w,bodyPose.z);
    vec3 rel = vec3(R*position.xy + bodyPose.xy, position.z) - eye;
    float depth = dot(forwardAxis, rel);
    if (overhead != 0) rel.z = -eye.z;
    float w = dot(forwardAxis, rel);
    vec2 xy = (2.0*focal*vec2(dot(rightAxis,rel),dot(downAxis,rel)) - w)/frame;
    float z = overhead != 0 ? (depth/16.0 - 1.0)*w : 1.0006252*depth - 0.02000625;
    gl_Position = vec4(xy.x, -xy.y, z, w);
    shade = rgb;
}
"""
_FRAGMENT = """#version 330 core
in vec3 shade;
out vec4 pixel;
void main() { pixel = vec4(shade, 1.0); }
"""

_TRIANGLES = 0x0004
_LINES = 0x0001
_FLOAT = 0x1406
_DEPTH_BUFFER = 0x0100
_DEPTH_TEST = 0x0B71
_BLEND = 0x0BE2
_LEQUAL = 0x0203
_LESS = 0x0201


def _triangles(quads, colours):
    """Tách mặt bốn đỉnh thành hai tam giác, giữ nguyên màu từng đỉnh."""
    data = np.empty((*quads.shape[:2], 6), np.float32)
    data[:, :, :3] = quads
    data[:, :, 3:] = colours
    return np.ascontiguousarray(data[:, (0, 1, 2, 0, 2, 3)].reshape(-1, 6))


def _wall_vertices(edges):
    """Gom các tấm chắn và mép trên của một vòng C1 vào cùng bộ đệm."""
    edges = np.asarray(edges, dtype=np.float32).reshape(-1, 2, 3)
    edges = edges[np.isfinite(edges).all(axis=(1, 2))]
    floor = edges.copy()
    floor[:, :, 2] = 0
    faces = np.concatenate((floor, edges[:, ::-1]), axis=1)
    delta = edges[:, 1, :2] - edges[:, 0, :2]
    length = np.maximum(np.linalg.norm(delta, axis=1), 1e-9)
    light = .78 + .22 * np.abs(delta[:, 0]-delta[:, 1]) / (length * math.sqrt(2))
    walls = _triangles(faces, light[:, None, None] * np.array([.68, .53, .39]))
    rim = np.empty((len(edges)*2, 6), np.float32)
    rim[:, :3] = edges.reshape(-1, 3)
    rim[:, 3:] = (233/255, 196/255, 155/255)
    return np.concatenate((walls, rim)), len(walls)


class _Batch:
    """Một bộ đệm đỉnh trong context hiện tại. Chỉ nạp lại khi hình học đổi."""

    def __init__(self, owner, program):
        self.vao = QOpenGLVertexArrayObject(owner)
        self.vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        if not self.vao.create() or not self.vbo.create():
            raise RuntimeError("Không tạo được bộ đệm OpenGL")
        self.vao.bind()
        self.vbo.bind()
        for location, offset in ((0, 0), (1, 12)):
            program.enableAttributeArray(location)
            program.setAttributeBuffer(location, _FLOAT, offset, 3, 24)
        self.vao.release()
        self.vbo.release()
        self.count = self.solid = 0

    def upload(self, data, solid=None):
        self.count = len(data)
        self.solid = self.count if solid is None else solid
        self.vbo.bind()
        self.vbo.allocate(data.tobytes(), data.nbytes)
        self.vbo.release()

    def draw(self, gl):
        self.vao.bind()
        gl.glDrawArrays(_TRIANGLES, 0, self.solid)
        if self.solid < self.count:
            gl.glDrawArrays(_LINES, self.solid, self.count-self.solid)
        self.vao.release()

    def release(self):
        self.vao.destroy()
        self.vbo.destroy()


class LiveLidarGL(_SchematicScene, QOpenGLWidget):
    """Cùng góc nhìn và tọa độ chọn đích với sơ đồ Qt. GPU xử lý độ sâu."""

    def __init__(self, parent=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.setFormat(_format())
        self.gl_error = None
        self.renderer = None
        self._program = None
        self._cars = {}
        self._car_shape = None
        self._panels = self._wall_source = None

    def initializeGL(self):
        try:
            self.gl_error = None
            self.renderer = self.context().functions().glGetString(0x1F01)
            self.context().aboutToBeDestroyed.connect(self._release_gl)
            program = QOpenGLShaderProgram(self)
            if not (program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERTEX)
                    and program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _FRAGMENT)
                    and program.link() and program.bind()):
                raise RuntimeError(program.log())
            self._program = program
            self._panels = _Batch(self, program)
            program.release()
        except Exception as exc:
            self._use_cpu(exc)

    def _use_cpu(self, exc):
        self.gl_error = str(exc)
        logging.getLogger(__name__).warning("FSD dùng lại bản Qt do lỗi OpenGL: %s", exc)

    def shutdown(self):
        """Thu hồi tài nguyên khi cửa sổ vẫn còn context OpenGL."""
        if self.context() is not None and self.isValid():
            self._release_gl()

    def _release_gl(self):
        if self._program is None and self._panels is None:
            return
        self.makeCurrent()
        for batch in self._cars.values():
            batch.release()
        self._cars.clear()
        if self._panels is not None:
            self._panels.release()
        self._panels = self._wall_source = None
        if self._program is not None:
            self._program.release()
            self._program.deleteLater()
            self._program = None
        self.doneCurrent()

    def _paint_geometry(self, view, simulated, goal):
        gl = self.context().functions()
        program = self._program
        if not program.bind():
            raise RuntimeError("Không kích hoạt được shader FSD")
        gl.glDisable(_BLEND)
        gl.glEnable(_DEPTH_TEST)
        gl.glDepthMask(True)
        gl.glDepthFunc(_LEQUAL)
        gl.glClear(_DEPTH_BUFFER)
        try:
            for name, vector in zip(("eye", "rightAxis", "downAxis", "forwardAxis"), _view_basis(view)):
                program.setUniformValue(program.uniformLocation(name), QVector3D(*vector))
            program.setUniformValue(program.uniformLocation("frame"), QVector2D(view.width, view.height))
            program.setUniformValue1f("focal", view.focal_px)
            program.setUniformValue(program.uniformLocation("overhead"), int(abs(view.elevation_deg-90.) < 1e-8))
            origin = program.uniformLocation("bodyPose")
            program.setUniformValue(origin, QVector4D(0, 0, 1, 0))
            walls = self.walls
            if walls is not None and len(walls.top_edges):
                if walls is not self._wall_source:
                    self._panels.upload(*_wall_vertices(walls.top_edges))
                    self._wall_source = walls
                self._panels.draw(gl)
            if self._car_shape != (self.body, self.wheelbase):
                for batch in self._cars.values():
                    batch.release()
                self._cars.clear()
                self._car_shape = self.body, self.wheelbase
            compact = view.focal_px*(self.body.x_max-self.body.x_min)/view.distance_m < 270.
            lamps = self.plan_overlay.lights if self.plan_overlay else 0
            cars = [((0., 0., 0.), PEARL, lamps if simulated is None else 0),
                    (simulated, "#b6a0ef", lamps), (goal, "#35d595", 0)]
            for pose, paint, lights in cars:
                if pose is None or not np.isfinite(pose).all():
                    continue
                key = (paint, compact, lights)
                if key not in self._cars:
                    faces, _, _, _, colours = shaded_vehicle(self.body, self.wheelbase, paint, compact, lights)
                    batch = _Batch(self, program)
                    batch.upload(_triangles(faces, colours/255.))
                    self._cars[key] = batch
                x, y, yaw = pose
                program.setUniformValue(origin, QVector4D(x, y, math.cos(yaw), math.sin(yaw)))
                self._cars[key].draw(gl)
        finally:
            gl.glDepthFunc(_LESS)
            gl.glDisable(_DEPTH_TEST)
            program.release()

    def paintGL(self):
        if self.gl_error is not None or self._program is None:
            self._paint_software()
            return
        view = self._current_view()
        simulated = self.plan_overlay.simulated_vehicle if self.plan_overlay else None
        goal = self._display_goal()
        painter = QPainter(self)
        try:
            self._draw_floor(painter, view)
            painter.beginNativePainting()
            try:
                self._paint_geometry(view, simulated, goal)
            finally:
                painter.endNativePainting()
            self._draw_annotations(painter, view, simulated, goal)
        except Exception as exc:
            self._use_cpu(exc)
            self.update()
        finally:
            painter.end()
