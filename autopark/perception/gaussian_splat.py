"""Đọc cảnh 3D Gaussian Splatting (tệp .ply kiểu INRIA, do gsplat / nerfstudio / 3DGS gốc xuất) cho tab FSD beta
(thêm 30/11/2026). Chỉ để hiển thị.

```
scene.ply (huấn luyện trên server)
└── load_ply ──► SplatCloud: tâm, hiệp phương sai 3D, màu (bậc SH 0), độ đục
    ├── transformed(scale, R, t): đưa về hệ bản đồ LiDAR của địa điểm (places.py)
    ├── limited(n): giữ n Gaussian "đáng kể" nhất cho GPU 4 GB
    └── texels(): gói 4 texel RGBA32F mỗi Gaussian cho shader (ui/splat_gl.py)
```

Màu chỉ lấy bậc SH 0 (màu không đổi theo hướng nhìn): sa bàn trong nhà ít phản chiếu, và GPU nhẹ hơn nhiều. Tệp có bậc
SH cao hơn vẫn đọc được, phần thêm bị bỏ qua.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import numpy as np

SH_C0 = 0.28209479177387814
TEXELS_PER_SPLAT = 4
TEXTURE_WIDTH = 2048          # texel mỗi hàng (bội của 4: một Gaussian không vắt qua hai hàng)

_PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
              "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
              "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}
REQUIRED = ("x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity", "scale_0", "scale_1", "scale_2",
            "rot_0", "rot_1", "rot_2", "rot_3")


@dataclass(frozen=True)
class SplatCloud:
    positions: np.ndarray     # (N, 3) float32
    covariances: np.ndarray   # (N, 6) float32: c00 c01 c02 c11 c12 c22
    colors: np.ndarray        # (N, 3) float32, 0..1
    opacities: np.ndarray     # (N,) float32, 0..1

    def __len__(self) -> int:
        return len(self.positions)

    def transformed(self, scale: float, rotation, translation) -> "SplatCloud":
        """p' = s·R·p + t; Σ' = s²·R·Σ·Rᵀ."""
        r = np.asarray(rotation, np.float64).reshape(3, 3)
        t = np.asarray(translation, np.float64).reshape(3)
        pos = (scale * (self.positions.astype(np.float64) @ r.T) + t).astype(np.float32)
        cov = full_covariances(self.covariances).astype(np.float64)
        cov = (scale * scale) * np.einsum("ij,njk,lk->nil", r, cov, r)
        return SplatCloud(pos, pack_covariances(cov), self.colors, self.opacities)

    def limited(self, max_count: int) -> "SplatCloud":
        """Giữ `max_count` Gaussian có độ đục × kích thước lớn nhất (bỏ hạt bé, mờ trước)."""
        if len(self) <= max_count:
            return self
        cov = self.covariances
        size = np.cbrt(np.abs(cov[:, 0] * cov[:, 3] * cov[:, 5]) + 1e-30)
        keep = np.sort(np.argpartition(-(self.opacities * size), max_count - 1)[:max_count])
        return self.subset(keep)

    def subset(self, index) -> "SplatCloud":
        return SplatCloud(self.positions[index], self.covariances[index], self.colors[index], self.opacities[index])

    def texels(self, width: int = TEXTURE_WIDTH) -> np.ndarray:
        """(hàng, width, 4) float32: mỗi Gaussian 4 texel liền nhau [x y z α] [c00 c01 c02 c11] [c12 c22 r g] [b 0 0 0]."""
        n = len(self)
        data = np.zeros((n, TEXELS_PER_SPLAT, 4), np.float32)
        data[:, 0, :3], data[:, 0, 3] = self.positions, self.opacities
        data[:, 1] = self.covariances[:, :4]
        data[:, 2, :2], data[:, 2, 2:] = self.covariances[:, 4:], self.colors[:, :2]
        data[:, 3, 0] = self.colors[:, 2]
        per_row = width // TEXELS_PER_SPLAT
        rows = max(1, math.ceil(n / per_row))
        out = np.zeros((rows * per_row, TEXELS_PER_SPLAT, 4), np.float32)
        out[:n] = data
        return out.reshape(rows, width, 4)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.positions.min(axis=0), self.positions.max(axis=0)


def full_covariances(packed: np.ndarray) -> np.ndarray:
    c = np.asarray(packed)
    out = np.empty((len(c), 3, 3), c.dtype)
    out[:, 0, 0], out[:, 0, 1], out[:, 0, 2] = c[:, 0], c[:, 1], c[:, 2]
    out[:, 1, 0], out[:, 1, 1], out[:, 1, 2] = c[:, 1], c[:, 3], c[:, 4]
    out[:, 2, 0], out[:, 2, 1], out[:, 2, 2] = c[:, 2], c[:, 4], c[:, 5]
    return out


def pack_covariances(full: np.ndarray) -> np.ndarray:
    f = np.asarray(full)
    return np.stack([f[:, 0, 0], f[:, 0, 1], f[:, 0, 2], f[:, 1, 1], f[:, 1, 2], f[:, 2, 2]], axis=1).astype(np.float32)


def quaternion_matrices(q: np.ndarray) -> np.ndarray:
    """Quaternion (N, 4) theo thứ tự w x y z (như 3DGS) → ma trận quay (N, 3, 3)."""
    q = np.asarray(q, np.float64)
    q = q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)
    w, x, y, z = q.T
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], axis=1),
        np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], axis=1),
        np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], axis=1),
    ], axis=1)


def _read_header(handle) -> tuple[int, list[tuple[str, str]], str]:
    if handle.readline().strip() != b"ply":
        raise ValueError("không phải tệp PLY")
    fmt, count, props, in_vertex = "", 0, [], False
    while True:
        line = handle.readline()
        if not line:
            raise ValueError("PLY thiếu end_header")
        words = line.decode("ascii", "replace").split()
        if not words:
            continue
        if words[0] == "end_header":
            break
        if words[0] == "format":
            fmt = words[1]
        elif words[0] == "element":
            in_vertex = words[1] == "vertex"
            if in_vertex:
                count = int(words[2])
            elif count == 0:
                raise ValueError("PLY có phần tử khác đứng trước vertex: chưa hỗ trợ")
        elif words[0] == "property" and in_vertex:
            if words[1] == "list":
                raise ValueError("vertex có thuộc tính dạng list: không phải tệp 3DGS")
            props.append((words[2], _PLY_TYPES[words[1]]))
    return count, props, fmt


def load_ply(path) -> SplatCloud:
    """Đọc .ply nhị phân little-endian kiểu INRIA (x y z, f_dc_*, opacity, scale_*, rot_*)."""
    path = Path(path)
    with path.open("rb") as handle:
        count, props, fmt = _read_header(handle)
        if fmt != "binary_little_endian":
            raise ValueError(f"{path.name}: chỉ đọc PLY nhị phân little-endian (tệp là {fmt or 'không rõ'})")
        names = [name for name, _ in props]
        missing = [name for name in REQUIRED if name not in names]
        if missing:
            raise ValueError(f"{path.name}: thiếu thuộc tính 3DGS {', '.join(missing)}")
        dtype = np.dtype([(name, "<" + kind) for name, kind in props])
        data = np.frombuffer(handle.read(count * dtype.itemsize), dtype=dtype, count=count)

    def cols(*keys):
        return np.stack([data[k].astype(np.float64) for k in keys], axis=1)

    positions = cols("x", "y", "z")
    colors = np.clip(0.5 + SH_C0 * cols("f_dc_0", "f_dc_1", "f_dc_2"), 0.0, 1.0)
    opacities = 1.0 / (1.0 + np.exp(-data["opacity"].astype(np.float64)))
    scales = np.exp(cols("scale_0", "scale_1", "scale_2"))
    rot = quaternion_matrices(cols("rot_0", "rot_1", "rot_2", "rot_3"))
    m = rot * scales[:, None, :]                       # R·S
    cov = m @ np.transpose(m, (0, 2, 1))               # R·S·Sᵀ·Rᵀ
    good = np.all(np.isfinite(positions), axis=1) & np.all(np.isfinite(cov.reshape(-1, 9)), axis=1)
    return SplatCloud(positions[good].astype(np.float32), pack_covariances(cov[good]),
                      colors[good].astype(np.float32), opacities[good].astype(np.float32))


def write_ply(path, positions, colors, opacities, scales, quaternions) -> None:
    """Ghi .ply kiểu INRIA tối giản (bậc SH 0). Dùng cho test và cảnh mẫu; `opacities` và `scales` là giá trị THẬT
    (0..1 và mét), hàm tự đổi sang logit / log như 3DGS lưu."""
    positions = np.asarray(positions, np.float32).reshape(-1, 3)
    n = len(positions)
    op = np.clip(np.asarray(opacities, np.float64).reshape(n), 1e-6, 1 - 1e-6)
    fields = {
        "x": positions[:, 0], "y": positions[:, 1], "z": positions[:, 2],
        "nx": np.zeros(n), "ny": np.zeros(n), "nz": np.zeros(n),
        **{f"f_dc_{i}": (np.asarray(colors, np.float64).reshape(n, 3)[:, i] - 0.5) / SH_C0 for i in range(3)},
        "opacity": np.log(op / (1 - op)),
        **{f"scale_{i}": np.log(np.asarray(scales, np.float64).reshape(n, 3)[:, i]) for i in range(3)},
        **{f"rot_{i}": np.asarray(quaternions, np.float64).reshape(n, 4)[:, i] for i in range(4)},
    }
    dtype = np.dtype([(name, "<f4") for name in fields])
    rows = np.empty(n, dtype)
    for name, values in fields.items():
        rows[name] = values
    header = "ply\nformat binary_little_endian 1.0\nelement vertex %d\n%send_header\n" % (
        n, "".join(f"property float {name}\n" for name in fields))
    with Path(path).open("wb") as handle:
        handle.write(header.encode("ascii"))
        handle.write(rows.tobytes())
