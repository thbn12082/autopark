"""Dự báo điểm phải dừng trên bản đồ C1 trước khi chọn đường cho FSD."""

from dataclasses import replace
import math

from autopark.control.steering_response import wide_reverse_limit
from autopark.domain.computation import checkpoint
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.safety.c1_guard import Corridor, SWEEP_STEP_M, arc_pose, corridor_distances


class C1Preview:
    """Dữ liệu bất biến của một lần lập đường. Không đọc thiết bị hay thay đổi bản đồ."""

    def __init__(self, cfg, obstacles, bounds, throttle, latency_s, *, preset_tolerance=None):
        self.limits = Corridor(latency_s, throttle.coast_decel)
        self.throttle = throttle
        self.cfg = cfg
        self.preset_tolerance = preset_tolerance
        # Chốt trực tiếp xét phản hồi thật. Vùng chưa quét vẫn bị chặn
        # bởi phép kiểm toàn thân của bộ lập đường, không giả làm điểm đo C1.
        occupied = [o for o in obstacles if o.kind != "unknown"]
        body = replace(cfg, width=cfg.width + 2*self.limits.side_margin_m)
        self.sweep = FastCollisionChecker(body, occupied, bounds)

    def _near_obstacle(self, pose, direction, angle, horizon):
        c, s = math.cos(pose.yaw), math.sin(pose.yaw)
        k = math.tan(angle)/self.cfg.wheelbase
        n = max(1, math.ceil(horizon/SWEEP_STEP_M))
        # Xét đầu xa trước, thường là nơi gặp cản khi đang lấy đà.
        for i in range(n, -1, -1):
            dx, dy, turn = arc_pose(direction*horizon*i/n, k)
            if not self.sweep.pose_ok(pose.x+c*dx-s*dy, pose.y+s*dx+c*dy, pose.yaw+turn):
                return True
        return False

    def straight_finish_clear(self, finish, direction, *, boosted=False):
        """Kiểm cả biên hãm cuối đoạn thẳng, độc lập bước lấy mẫu quỹ đạo."""
        t = self.throttle
        speed = t.overspeed if boosted else t.speed_cap
        _, horizon = corridor_distances(speed, t.stop_band, self.limits)
        origin = replace(finish, x=finish.x-direction*t.stop_band*math.cos(finish.yaw),
                         y=finish.y-direction*t.stop_band*math.sin(finish.yaw))
        return not self._near_obstacle(origin, direction, 0., horizon)

    def straight_runout(self):
        """Trả lái đủ sớm để có chỗ hãm cả sau lệnh bù cuối cung."""
        t = self.throttle
        hold = t.boost_guard_s(self.limits.latency_s, t.BOOST_VALIDITY_S)
        _, stop = corridor_distances(t.overspeed, 0., self.limits)
        return t.overspeed*hold + stop

    def first_conflict(self, trajectory):
        """Xét từng chặng riêng. Vòng điều khiển vẫn kiểm lại với dữ liệu tức thời."""
        pts = trajectory.points
        limit = min(self.cfg.max_steer, wide_reverse_limit(self.throttle.speed_cap))
        hold = self.throttle.boost_guard_s(self.limits.latency_s, self.throttle.BOOST_VALIDITY_S)
        for leg, (a, b) in enumerate(trajectory.segments, 1):
            previous = 0.
            # Chặng bắt đầu khi đứng yên. Nếu bộ bám yêu cầu đặt lái
            # trước khi cấp ga, xét cả mép dung sai gần phía thẳng nhất.
            # Chốt thời gian thực luôn xét thêm đúng góc bo phản hồi.
            if self.preset_tolerance is not None:
                initial = pts[a].steer
                previous = math.copysign(max(0., abs(initial)-self.preset_tolerance), initial)
            checked = -math.inf
            boosted_until = pts[a].s + self.throttle.launch_stop_reserve_m
            for i in range(a, b):
                pt = pts[i]
                left = pts[b].s - pt.s
                if left <= self.throttle.stop_band:
                    break
                # Trả lái không kết thúc ngay dự phòng sau lần bù cuối.
                # Dùng giới hạn vận tốc để bao cả quãng trôi có thể có.
                bend = self.throttle.rolling_bend(pt.steer)
                rolling = pt.direction < 0 and bend
                if bend and left > self.throttle.rolling_stop_reserve_m:
                    boosted_until = max(boosted_until, pt.s + self.throttle.overspeed*hold)
                # Không bỏ qua điểm đổi độ cong dù hai điểm cực gần.
                if pt.s-checked < .03 and pt.steer == previous and i+1 < b:
                    continue
                checkpoint()
                checked = pt.s
                # Khi bù ga cần đủ chỗ tới ngưỡng quá tốc. Đoạn tiếp
                # cận không bù vẫn phải đủ chỗ ở trần tốc độ bám.
                speed = self.throttle.overspeed if pt.s <= boosted_until else self.throttle.speed_cap
                _, horizon = corridor_distances(speed, left, self.limits)
                # C1 đã đo góc đặt bo tới 18,5° trên cung danh nghĩa
                # 12,4°. Xét cả khi đang chuyển từ góc trước sang góc mới.
                corrected = math.copysign(limit if rolling else min(limit, 1.5*abs(pt.steer)), pt.steer)
                angles = dict.fromkeys((pt.steer, previous, (previous+pt.steer)/2, corrected))
                if pt.direction > 0 and abs(pt.steer) >= math.radians(8.):
                    # Dự phòng cả đầu xe quét khi bộ bám bù thiếu lái
                    # theo C1. Không dùng giới hạn của cung lùi cho xe tiến.
                    angles[math.copysign(self.cfg.max_steer, pt.steer)] = None
                if any(self._near_obstacle(pt.pose, pt.direction, angle, horizon) for angle in angles):
                    mode = "tiến" if pt.direction > 0 else "lùi"
                    return (f"C1 dự báo vướng khi {mode} ở chặng {leg}, "
                            f"cách đầu chặng {(pt.s-pts[a].s)*100:.0f} cm")
                previous = pt.steer
        return None
