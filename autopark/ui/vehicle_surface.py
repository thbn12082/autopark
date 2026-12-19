"""Ánh sáng và màu bề mặt coupe dùng chung giữa hình chiếu bằng và FSD 3D."""
from functools import lru_cache

import numpy as np
from PySide6.QtGui import QColor, QLinearGradient

from autopark.ui.fsd_vehicle_mesh import build_vehicle_mesh


def _corner_colours(faces, normals, base, materials):
    """Lấy trung bình pháp tuyến tại mỗi đỉnh liền khối để mặt sơn không hiện vệt sọc."""
    # Hai biên kính vẫn cùng độ cong với mui. Lòng bánh tách khỏi sơn và lốp.
    group = np.where(np.isin(materials, ("paint", "glass")), 0, np.where(materials == "well", 2, 1))
    keys = np.column_stack((np.round(faces.reshape(-1, 3), 10), np.repeat(group, 4)))
    _, index = np.unique(keys, axis=0, return_inverse=True)
    index = index.ravel()
    smooth = np.zeros((index.max()+1, 3))
    np.add.at(smooth, index, np.repeat(normals, 4, axis=0))
    smooth /= np.maximum(np.linalg.norm(smooth, axis=1, keepdims=True), 1e-9)
    key = np.einsum("ij,j->i", smooth, [.23, .51, .83]).clip(0., 1.)
    rim = np.einsum("ij,j->i", smooth, [-.36, -.64, .68]).clip(0., 1.)
    brightness = .746 + .15*smooth[:, 2] + .123*key + .095*rim**8
    shade = brightness[index].reshape(-1, 4)
    height = faces[:, :, 2] / faces[:, :, 2].max()
    shade += .044*(height-.45)
    corners = np.rint(np.clip(base[:, None, :]*shade[:, :, None], 0., 1.)*255).astype(np.uint8)
    corners.setflags(write=False)
    return corners


def smooth_brushes(colors, corners, order, polygons):
    """Nội suy sắc độ theo mặt chiếu khi phóng lớn. Chỉ vẽ mặt kín, không tô cạnh."""
    # Tìm hướng biến thiên độ sáng qua bốn đỉnh bằng bình phương tối thiểu.
    vehicle = order < len(colors)
    indices = order[vehicle]
    if not len(indices):
        return colors
    points = polygons[vehicle]
    changes = np.ptp(corners[indices, :, 1], axis=1)
    need = (changes >= 3) & (np.ptp(points, axis=1).max(axis=1) >= 3.)
    ids, points = indices[need], points[need]
    centered = points - points.mean(axis=1, keepdims=True)
    x, y = centered[:, :, 0], centered[:, :, 1]
    lum = corners[ids, :, 1].astype(float)
    xx, xy, yy = (x*x).sum(1), (x*y).sum(1), (y*y).sum(1)
    lx, ly = (x*lum).sum(1), (y*lum).sum(1)
    direction = np.stack((lx*yy-ly*xy, ly*xx-lx*xy), axis=1)
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-9)
    t = np.einsum("ijk,ik->ij", centered, direction)
    brushes = list(colors)
    anchor = points.mean(axis=1)
    start = anchor + direction*t.min(axis=1)[:, None]
    end = anchor + direction*t.max(axis=1)[:, None]
    for i, p, q, a, b in zip(ids, start, end, t.argmin(1), t.argmax(1)):
        if a == b:
            continue
        gradient = QLinearGradient(*p, *q)
        gradient.setColorAt(0., QColor(*corners[i, a].tolist()))
        gradient.setColorAt(1., QColor(*corners[i, b].tolist()))
        brushes[i] = gradient
    return brushes


@lru_cache(maxsize=16)
def _surface(body, wheelbase, paint, compact):
    """Dùng chung các đỉnh và pháp tuyến bất biến, chỉ đổi ánh sáng theo màu sơn."""
    mesh = build_vehicle_mesh(body, wheelbase, paint=paint, compact=compact)
    faces, normals, base = mesh.faces, mesh.normals, mesh.rgb
    materials = np.asarray(mesh.materials)
    corners = _corner_colours(faces, normals, base, materials)
    centers = faces.mean(axis=1)
    centers.setflags(write=False)
    return faces, centers, normals, materials, corners


@lru_cache(maxsize=36)
def shaded_vehicle(body, wheelbase, paint, compact, lights=0):
    """Đổi độ sáng cụm đèn theo chiều xe hiển thị, không ảnh hưởng vị trí các mặt."""
    faces, centers, normals, material, base = _surface(body, wheelbase, paint, compact)
    corners = base.copy()
    # Mắt lùi cùng màu với đèn hậu khi tắt.
    white = (239, 252, 255) if lights > 0 else (91, 115, 147)
    red = (197, 46, 59)
    ruby = (131, 29, 47)
    reverse = (238, 250, 255) if lights < 0 else ruby
    for name, outer, inner in (
        ("rim", (26, 31, 41), (26, 31, 41)),
        ("housing", (7, 12, 21), (7, 12, 21)),
        ("headlamp", white, white),
        ("ruby", (119, 27, 42), (147, 32, 49)),
        ("taillamp", red, (240, 83, 89)),
        ("red_lens", (179, 32, 47), ruby),
        ("reverse", reverse, reverse),
    ):
        corners[material == name] = [outer, inner, inner, outer]
    # Phản sáng theo độ cao chung của chóa để các ô lưới không tạo sọc chéo.
    reflector = material == "reflector"
    z = faces[reflector, :, 2]
    highlight = ((z - z.min()) / max(np.ptp(z), 1e-9))[:, :, None] ** 2
    corners[reflector] = [11, 16, 26] + highlight * [20, 23, 27]
    corners.setflags(write=False)
    channels = np.rint(corners.mean(axis=1)).astype(np.uint8)
    brushes = tuple(QColor(int(r), int(g), int(b)) for r, g, b in channels)
    return faces, centers, brushes, normals, corners
