"""Dùng Python ở thư mục bản dựng để chạy kiểm thử, không chạm thiết bị."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    import pytest
    from autopark.bootstrap.pi_parking import require_native
    print("Số mô-đun biên dịch", require_native())
    from autopark.control import _kernels as motion, drive_math, _drive_native
    from autopark.geometry import _kernels as geometry
    from autopark.lidar import _kernels as lidar, _c1_native
    for module in (motion, drive_math, _drive_native, geometry, lidar, _c1_native):
        if not Path(module.__file__).resolve().is_relative_to(ROOT):
            raise RuntimeError(f"Nạp sai bản dựng {module.__file__}")
    if drive_math.BACKEND != "c":
        raise RuntimeError("Chưa nạp phần điều khiển C")
    for module, api in ((motion,"LidarMotion"),(motion,"GyroMotion"),(motion,"LongitudinalMotion"),
                        (geometry,"parking_path"),(lidar,"ScanStream"),(_c1_native,"descend")):
        if not hasattr(module, api):
            raise RuntimeError(f"Bản dựng đã cũ, thiếu {module.__name__}.{api}")
    files = sys.argv[1:] or [str(ROOT/"tests"/f) for f in (
        "test_c1_combined_arcs.py", "test_c1_direction_interlock.py", "test_fsd_forward_cusp.py",
        "test_throttle_steps.py","test_fixed_map_legs.py","test_cpp_parking.py","test_pi_controller.py",
        "test_pi_kernels.py","test_cruise_real_loss.py",
        "test_pi_turn_drive.py","test_pi_wall_kernel.py","test_c1_launch_lag.py")]
    raise SystemExit(pytest.main(["-o", "addopts=", "-q", "--tb=short", *files]))
