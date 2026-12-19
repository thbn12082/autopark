"""Phép tính từng nhịp, không đọc cảm biến hoặc ghi lên bo."""
import math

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
