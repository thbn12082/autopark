"""Đối chiếu quỹ đạo lập xong với bài thẳng 50 cm đã chọn trên giao diện."""
import math

from autopark.domain.types import wrap_angle


def straight_trial_matches(start, trajectory, reverse):
    """Kiểm hướng thân xe, thứ tự tiến độ và cả hai đầu của đường trong hệ trục sau."""
    if trajectory is None or not trajectory.valid or len(trajectory.points) < 2 or trajectory.n_cusps:
        return False
    if not math.isfinite(trajectory.length) or abs(trajectory.length - .50) > .002:
        return False
    direction = -1 if reverse else 1
    previous = 0.0
    for index, point in enumerate(trajectory.points):
        x, y = start.to_body(point.pose.x, point.pose.y)
        longitudinal = direction * x
        raw_angle = point.pose.yaw - start.yaw
        if not all(map(math.isfinite, (x, y, raw_angle, point.steer))):
            return False
        angle = wrap_angle(raw_angle)
        if (point.direction != direction or abs(y) > .002 or abs(angle) > math.radians(1)
                or abs(point.steer) > math.radians(1) or longitudinal + 1e-5 < previous
                or index == 0 and abs(longitudinal) > .002):
            return False
        previous = longitudinal
    return abs(previous - .50) <= .002
