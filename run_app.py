"""Mở AutoPark: Đỗ xe, Kết nối xe, Lái tay, Cảm biến và Quan sát xe.

    python run_app.py [--page do_xe|ket_noi_xe|lai_tay|cam_bien_esp32|quan_sat_pi]
                      [--scenario scenarios/thao_tac_cua_hep.json] [--host IP_PI]
"""
import sys

from autopark.bootstrap.desktop import run_cli as main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
