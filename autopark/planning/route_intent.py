"""Ý nghĩa quỹ đạo của bài tập, được xét trước khi kiểm bám và nhận đường."""
import math

from autopark.domain.types import wrap_angle


def route_matches(intent, trajectory):
    if not intent:
        return True
    legs = [trajectory.points[a].direction for a, _ in trajectory.segments]
    if intent == "drive_calibration":
        start = trajectory.points[0].pose
        x, y = start.to_body(trajectory.end_pose.x, trajectory.end_pose.y)
        return (trajectory.source_id == intent and legs in ([1, -1], [-1, 1])
                and x * legs[0] > 0 and abs(y) < 1e-5
                and abs(start.heading_error_to(trajectory.end_pose)) < 1e-5
                and all(min(p.steer for p in part) < 0 < max(p.steer for p in part)
                        for part in (trajectory.segment_points(0), trajectory.segment_points(1))))
    if intent in ("forward_entry", "reverse_entry"):
        return bool(legs) and legs[-1] == (1 if intent == "forward_entry" else -1)
    if intent == "two_changes":
        return legs == [1, -1, 1]
    if intent in ("left_s", "right_s"):
        if legs != [1]:
            return False
        # Chữ S phải đổi phía đánh lái theo đúng thứ tự, lệch hướng rõ khỏi trục ban đầu.
        sign = 1 if intent == "left_s" else -1
        yaw = trajectory.points[0].pose.yaw
        excursion = max(sign * wrap_angle(p.pose.yaw - yaw) for p in trajectory.points)
        return excursion >= math.radians(8) and abs(wrap_angle(trajectory.end_pose.yaw - yaw)) <= math.radians(5)
    return legs == {"forward": [1], "reverse": [-1]}.get(intent)

