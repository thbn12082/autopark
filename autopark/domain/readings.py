"""Hợp đồng số đo dùng chung giữa thu thập, giám sát và lớp hiển thị.

Miền dữ liệu chỉ mô tả số đo; không mở thiết bị, đọc cấu hình hay quyết định
cho phép xe chạy. ``health`` là tình trạng giao tiếp, khác ``valid`` của giá trị.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Reading:
    """Một số đo có đơn vị, độ hợp lệ và thông tin chẩn đoán độc lập."""

    value: float | None
    unit: str
    valid: bool
    detail: str = ""
    health: bool | None = None  # None: giao thức/nguồn chưa cung cấp tình trạng.
