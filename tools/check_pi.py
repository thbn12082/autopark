"""Dùng Python ở thư mục bản dựng để chạy kiểm thử, không chạm thiết bị."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    import pytest
    from autopark.bootstrap.pi_parking import require_native
    print("Số mô-đun biên dịch", require_native())
    files = sys.argv[1:] or [str(ROOT/"tests"/f) for f in (
        "test_pi_controller.py","test_pi_kernels.py","test_cruise_real_loss.py",
        "test_pi_turn_drive.py","test_pi_wall_kernel.py","test_c1_launch_lag.py")]
    raise SystemExit(pytest.main(["-o", "addopts=", "-q", "--tb=short", *files]))
