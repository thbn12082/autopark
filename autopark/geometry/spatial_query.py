"""Truy vấn hình học chung, độc lập với phiên ứng dụng và thiết bị LiDAR."""
from shapely.geometry import Point, Polygon

from autopark.domain.types import Scenario


def point_has_clearance(scenario: Scenario, x: float, y: float, clearance: float) -> bool:
    """Điểm nằm trong biên và cách mọi vật ít nhất ``clearance`` mét.

Đây là kiểm điểm đặt cảm biến mô phỏng, không thay kiểm toàn thân xe.
Giữ cùng quy tắc biên đóng của các bộ dựng bản đồ trước khi tách module.
"""
    bounds = scenario.bounds
    if not (bounds.xmin + clearance <= x <= bounds.xmax - clearance
            and bounds.ymin + clearance <= y <= bounds.ymax - clearance):
        return False
    point = Point(x, y)
    return all(Polygon(obstacle.corners()).distance(point) >= clearance for obstacle in scenario.obstacles)
