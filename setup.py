"""Biên dịch phần khớp C1 và điều khiển nếu máy có trình biên dịch C."""
import json
import os
from pathlib import Path
import sys
import pybind11

from setuptools import Extension, setup

flags = ["/O2", "/fp:precise", "/utf-8"] if sys.platform == "win32" else ["-O3", "-ffp-contract=off"]
extensions = [
    Extension("autopark.lidar._c1_native", ["autopark/lidar/_c1_native.c"],
              extra_compile_args=flags, optional=True),
    Extension("autopark.control._drive_native", ["autopark/control/_drive_native.c"],
              extra_compile_args=flags, optional=True)
]
cpp = flags + (["/std:c++17", "/EHsc"] if sys.platform == "win32" else ["-std=c++17", "-fvisibility=hidden"])
bindings = json.loads(Path("native/bindings/sources.json").read_text(encoding="utf8"))
for group, sources in bindings.items():
    extensions.append(Extension(
        f"autopark.{group}._kernels", sources, include_dirs=["native", pybind11.get_include()],
        depends=[str(path) for path in Path("native").glob("*.hpp")],
        language="c++", extra_compile_args=cpp, optional=True))

# Dựng bản chạy trên Pi ở thư mục riêng. Không để mô-đun nhị phân
# che mã Python đang sửa trên laptop. Bản Pi phải có đủ cả hai lõi C.
if os.environ.get("AUTOPARK_NATIVE") == "1":
    from Cython.Build import cythonize

    for ext in extensions:
        ext.optional = False
    modules = [
        "control.lidar_motion", "control.lidar_fusion", "control.imu_motion",
        "control.lidar_throttle", "control.steering_response", "control.tracker",
        "safety.c1_guard", "geometry.fast_collision", "geometry.footprint",
        "lidar.scan_odometry", "lidar.localize", "lidar.occupancy", "lidar.pose_estimator",
        "planning.cand_reference", "planning.cand_lattice_macro", "planning.heuristic",
        "planning.portfolio", "planning.trajectory", "planning.cand_maneuver_arcs",
        "application.fsd_vehicle_link", "application.fsd_control",
    ]
    native = [Extension("autopark." + name, ["autopark/" + name.replace(".", "/") + ".py"],
                        language="c++", extra_compile_args=cpp) for name in modules]
    extensions += cythonize(native, build_dir="build/cpp", compiler_directives={
        "language_level": 3, "annotation_typing": False, "binding": True,
        "embedsignature": True, "infer_types": False,
    })
setup(ext_modules=extensions)
