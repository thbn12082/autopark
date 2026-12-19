"""Phân tích tham số khởi động, dùng chung cho điểm vào mới và CLI tương thích."""
import argparse
from pathlib import Path

from .compat import PAGES
from .pages import DEFAULT_SCENARIO


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="run_app.py",
                                     description="AutoPark: một cửa sổ chung cho mọi công cụ (thêm 26/11/2026).")
    entry = parser.add_mutually_exclusive_group()
    entry.add_argument("--pi-fsd", action="store_true", help="FSD với vòng điều khiển chạy cục bộ trên Pi")
    entry.add_argument("--thu-xe", action="store_true", help="mở danh mục đỗ xe FSD 2D và kết nối Pi")
    entry.add_argument("--page", choices=[page.key for page in PAGES], default=PAGES[0].key,
                        help="trang mở khi khởi động")
    parser.add_argument("--scenario", type=Path, default=DEFAULT_SCENARIO, help="kịch bản cho trang Đỗ xe")
    parser.add_argument("--host", default="", help="địa chỉ IP của Pi cho trang Quan sát xe")
    return parser.parse_args(argv)
