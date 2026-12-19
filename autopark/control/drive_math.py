"""Phép tính từng nhịp, không đọc cảm biến hoặc ghi lên bo."""
import math

THROTTLE_STEP_PERCENT = 10
_THROTTLE_STEPS = 100 // THROTTLE_STEP_PERCENT


def throttle_step(fraction: float) -> float:
    """Làm tròn độ lớn lên nấc kế tiếp, giữ nguyên chiều và lệnh dừng."""
    if not math.isfinite(fraction) or abs(fraction) > 1.:
        raise ValueError("Mức ga ngoài dải điều khiển")
    if fraction == 0.:
        return 0.
    # 0.1 + 0.2 cách 0.3 một đơn vị làm tròn nhị phân.
    scaled = abs(fraction) * _THROTTLE_STEPS
    steps = max(1, math.ceil(math.nextafter(scaled, 0.)))
    return math.copysign(steps / _THROTTLE_STEPS, fraction)


try:
    from autopark.control._drive_native import slew, steer, throttle
except ImportError:
    BACKEND = "python"

    def throttle(left, stop, decel, delay, target, cap, ff, kp, along):
        reserve = decel * delay
        safe = math.sqrt(reserve * reserve + 2 * decel * max(0., left-stop)) - reserve
        demand = min(abs(target), cap, safe)
        effort = ff * (.78 + .22 * min(1., safe / cap)) + kp * (demand - along)
        return safe, demand, effort

    def steer(ff, direction, heading_gain, heading, lateral_gain, lateral, speed, eps, limit):
        angle = ff + direction*heading_gain*heading - math.atan(lateral_gain*lateral / (speed+eps))
        return max(-limit, min(limit, angle))

    def slew(previous, requested, rate, dt):
        step = max(0., rate) * max(0., min(dt, .02))
        return previous + max(-step, min(step, requested-previous))
else:
    BACKEND = "c"
