"""Bảng ga lăn của một xe. Đơn vị m/s, rad và phần dải ga lái tay."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from math import atan2, cos, isfinite, radians, sin, tan
from statistics import median


def _sector(angle, direction):
    if abs(angle) <= radians(5):
        return 0
    # Khi lùi, tách cung rộng tới 11° khỏi vùng tải cao hơn. Hai góc
    # khác tải có thể cho tốc độ thấp hơn dù ga lớn hơn.
    band = 1 + int(abs(angle) > radians(16))
    if direction < 0 and abs(angle) > radians(11):
        band += 1
    return band if angle > 0 else -band


def _leg(direction, side):
    move = "tiến" if direction > 0 else "lùi"
    return move + (" thẳng" if not side else " trái" if side > 0 else " phải")


@dataclass(frozen=True)
class DrivePoint:
    direction: int
    steer: float
    speed: float
    fraction: float
    count: int

    def __post_init__(self):
        if (type(self.direction) is not int or self.direction not in (-1, 1)
                or type(self.count) is not int or self.count < 3
                or not all(isfinite(v) for v in (self.steer, self.speed, self.fraction))
                or not .018 <= self.speed <= .18
                or not .10 <= self.fraction <= (.66 if self.direction < 0 and abs(self.steer) >= radians(10) else .52)
                or abs(self.steer) > radians(25.8)):
            raise ValueError("Điểm hiệu chuẩn xe không hợp lệ")


@dataclass(frozen=True)
class DriveProfile:
    points: tuple[DrivePoint, ...]
    steering_gain: float | None = None

    def __post_init__(self):
        if self.steering_gain is not None and (type(self.steering_gain) not in (int, float)
                                               or not .65 <= self.steering_gain <= 1.15):
            raise ValueError("Đáp ứng lái ngoài vùng kiểm chứng")
        if not isinstance(self.points, tuple) or len(self.points) > 72:
            raise ValueError("Bảng ga không hợp lệ")
        missing = [_leg(d, side) for d in (1, -1) for side in (0, 1, -1)
                   if not any(self._row(d, band*side) for band in (1, 2, 3))]
        if missing:
            raise ValueError("Thiếu mẫu ga ổn định · " + ", ".join(missing))
        for d in (-1, 1):
            for sector in range(-3, 4):
                row = self._row(d, sector)
                if any(a.speed >= b.speed or a.fraction > b.fraction for a, b in pairwise(row)):
                    raise ValueError("Bảng ga không đơn điệu")

    def _row(self, direction, sector):
        return [p for p in self.points if p.direction == direction and _sector(p.steer, direction) == sector]

    def lookup(self, direction, speed, steer):
        """Tra ô đã đo, nội suy tốc độ trong cùng chiều và cùng phía cua."""
        if not isfinite(speed) or not isfinite(steer) or speed <= 0:
            return None
        row = [p for p in self._row(direction, _sector(steer, direction))
               if abs(p.steer - steer) <= radians(6)]
        for a, b in pairwise(row):
            if a.speed <= speed <= b.speed and b.speed - a.speed <= .04 + 1e-9:
                alpha = (speed - a.speed) / (b.speed - a.speed)
                return a.fraction + alpha * (b.fraction - a.fraction)
        # Bề rộng một ô vận tốc là 0,02 m/s. Không suy ngoài vùng đo.
        if row:
            p = min(row, key=lambda item: abs(item.speed - speed))
            if abs(speed - p.speed) <= .01000001:
                return p.fraction
        return None


@dataclass(frozen=True)
class RollingMap:
    """Bảng tải cục bộ theo xe, không suy mức ga từ vùng chưa được đo."""
    points: tuple[DrivePoint, ...]
    coast: tuple

    def lookup(self, direction, speed, steer):
        # Chỉ dùng mốc lân cận. Hồi tiếp ga cũ làm quan hệ ga và
        # tốc độ không đơn điệu, không nghịch đảo đường cong này.
        band = _sector(steer, direction)
        near = [p for p in self.points if p.direction == direction
                and _sector(p.steer, direction) == band and abs(p.steer-steer) <= radians(4)
                and abs(speed-p.speed) <= .02]
        return median(p.fraction for p in near) if near else None

    def coast_distance(self, direction, speed, steer, effort):
        """Biên quãng trôi đo được trên ít nhất hai lượt tương đồng."""
        if effort is None:
            return None
        visits = {}
        for name, v, a, level, distance in self.coast:
            if (direction*v > 0. and abs(abs(v)-speed) <= .02
                    and abs(a-steer) <= radians(3) and _sector(a,direction) == _sector(steer,direction)
                    and abs(level-effort) <= .04):
                visits[name] = max(visits.get(name, 0.), distance)
        return max(visits.values()) if len(visits) >= 2 else None


def _frame_times(frames):
    """Sau khi dừng, đặt khung ESP32 lên đồng hồ C1 theo thời điểm lấy mẫu của bo."""
    received = [v["t_io"] for v in frames]
    if not all(map(isfinite, received)) or any(a > b for a, b in pairwise(received)):
        raise ValueError("Thời gian phản hồi bo không hợp lệ")
    if not any("device_time_ms" in row for row in frames):
        # Dữ liệu tổng hợp đã đồng bộ có thể chỉ có một đồng hồ.
        return received
    elapsed = 0
    previous = None
    stamps = []
    for row in frames:
        stamp = row.get("device_time_ms")
        if type(stamp) is not int or not 0 <= stamp <= 0xffffffff:
            raise ValueError("Thiếu thời gian lấy mẫu ESP32")
        if previous is not None:
            dt = (stamp - previous) & 0xffffffff
            if not 0 < dt < (1 << 31):
                raise ValueError("Đồng hồ ESP32 lặp hoặc quay ngược")
            elapsed += dt
        stamps.append(elapsed / 1000.)
        previous = stamp
    # Wi-Fi chỉ làm chậm lúc nhận. Khớp độ lệch bằng khung ít trễ nhất
    # như GyroMotion. Không chèn khung, không lấp khoảng mất dữ liệu.
    offset = min(t - tick for t, tick in zip(received, stamps))
    aligned = [offset + tick for tick in stamps]
    if any(t - est > .30 for t, est in zip(received, aligned)):
        raise ValueError("Không đồng bộ được thời gian C1 và ESP32")
    return aligned


def _valid_window(times, frames, start, end):
    """Chỉ ghép đoạn có phản hồi liên tục của bo trong cùng lần chạy."""
    # Chừa 1 ns cho sai số số thực khi cộng mốc của hai đồng hồ.
    i, j = bisect_left(times, start - 1e-9), bisect_right(times, end + 1e-9)
    group = frames[i:j]
    if (len(group) < 5 or times[i] - start > .05 or end - times[j-1] > .05
            or any(b-a > .06 for a, b in pairwise(times[i:j]))
            or any(v["state"] != "RUNNING" or v["fault"] != "NONE"
                   or v["gyro_z_rad_s"] in ("", None) or v["steer_rad"] in ("", None)
                   for v in group)):
        return ()
    return group


def _steering_delay_ms(times, frames):
    """Đo từ lúc lệnh lái qua 0 đến khi thân xe đổi hướng quay trên hai nhánh chữ S."""
    crossings = {}
    for i, (a, b) in enumerate(pairwise(frames), 1):
        x, y = a["steer_rad"], b["steer_rad"]
        if x in (None, "", 0) or y in (None, "") or not isfinite(x) or not isfinite(y) or x*y > 0:
            continue
        t = times[i]
        group = _valid_window(times, frames, t-.20, t+.36)
        if not group:
            continue
        direction = 1 if b["effort"] > 0 else -1
        side = 1 if x > 0 else -1
        # Loại trả lái về giữa, nhấp nhả ga, đổi số và lắc nhẹ quanh 0.
        if (any(not isfinite(v["effort"]) or not isfinite(v["steer_rad"])
                or v["effort"]*direction < .025 for v in group)
                or median(v["steer_rad"]*side for v in group[:4]) < radians(6)
                or median(v["steer_rad"]*side for v in group[-4:]) > -radians(6)):
            continue
        rates = [v["gyro_z_rad_s"]*side*direction for v in group]
        if (not all(map(isfinite, rates)) or median(rates[:4]) < .012
                or median(rates[-4:]) > -.012):
            continue
        # Dùng giờ lấy mẫu ESP32 cho cả hai tín hiệu, kể cả khi Wi-Fi dồn gói.
        start = bisect_left(times, t-.20-1e-9)
        if any(not 0 < v-u <= .04 + 1e-9 for u, v in pairwise(times[start:start+len(group)])):
            continue
        changes = [j for j, (u, v) in enumerate(pairwise(rates), start+1) if u > 0 >= v]
        if len(changes) != 1 or direction in crossings:
            return None
        delay = round(1000 * (times[changes[0]] - t))
        if not 0 <= delay <= 160:
            return None
        crossings[direction] = (side, delay)
    if len(crossings) != 2:
        return None
    (side_out, forward), (side_back, reverse) = crossings[1], crossings[-1]
    if side_out == side_back or abs(forward - reverse) > 25:
        return None
    return round((forward + reverse) / 2)


def rolling_wide_valid(angles, rates, speed, effort, rotation):
    """Chỉ nhận cung rộng giữ lái ổn định, đủ bằng chứng đúng chiều."""
    if len(angles) < 5 or len(angles) != len(rates):
        return False
    if not all(map(isfinite, (*angles, *rates, speed, effort, rotation))):
        return False
    angle = median(angles)
    return (radians(5) < abs(angle) < radians(9)
            and max(angles) - min(angles) <= radians(1)
            and all(value * angle > 0 and abs(value) > radians(5) for value in angles)
            and .018 <= abs(speed) <= .18 and speed * effort > 0
            and .10 <= abs(effort) <= .52
            and rotation * speed * angle > 0
            and abs(median(rates)) >= .008
            and all(rate * speed * angle > 0 for rate in rates))


def _samples(scans, frames, assisted, times, delay):
    """Ghép dịch chuyển C1 với ga, góc đặt và con quay đã nhận trong cùng khoảng."""
    window = []
    previous = None
    for scan in scans:
        t = scan.get("t_io_scan")
        if scan["phase"] != "run" or scan["decision"] != "OK" or t in ("", None):
            window.clear()
            continue
        if not isfinite(t) or (previous is not None and t < previous):
            raise ValueError("Thời gian C1 không hợp lệ")
        if previous == t:
            continue
        if previous is not None and not .075 <= t - previous <= .15:
            window.clear()
        previous = t
        x, y, yaw = scan["vehicle_x"], scan["vehicle_y"], radians(scan["vehicle_yaw_deg"])
        if not all(map(isfinite, (x, y, yaw))):
            raise ValueError("Tư thế C1 không hợp lệ")
        window.append((t, x, y, yaw))
        if len(window) < 3:
            continue
        t0, x0, y0, yaw0 = window.pop(0)
        dt = t - t0
        group = _valid_window(times, frames, t0, t)
        if not group:
            continue
        effort = [4 * v["effort"] for v in group]  # Bo 1.13, 250 phần nghìn là toàn dải ga.
        angles = [v["steer_rad"] for v in group]
        rates = [v["gyro_z_rad_s"] for v in group]
        if not all(map(isfinite, effort + angles + rates)):
            raise ValueError("Phản hồi ESP32 không hữu hạn")
        if (max(effort) > .52 or min(effort) < -.66 or max(effort) - min(effort) > .035
                or max(angles) - min(angles) > radians(3)):
            continue
        angle = median(angles)
        # Không học ga khởi hành như ga duy trì. Mẫu vượt 52% chỉ hợp lệ
        # trong cung lùi đã bù khi bo xác nhận đúng số lệnh.
        if min(effort) < -.52 and (abs(angle) < radians(10) or any(
                v.get("last_cmd_seq") not in assisted for v in group if v["effort"] < -.13)):
            continue
        rotation = atan2(sin(yaw-yaw0), cos(yaw-yaw0))
        heading = yaw0 + .5 * rotation
        dx = (x-x0)*cos(heading) + (y-y0)*sin(heading)
        dy = (y-y0)*cos(heading) - (x-x0)*sin(heading)
        speed, u = dx / dt, median(effort)
        gyro = median(rates)
        if radians(5) < abs(angle) < radians(9):
            # Không học một lần servo chỉ lướt qua góc 5–9°.
            held = _valid_window(times,frames,t0-max(delay,.16),t)
            if not held or any(not isfinite(row["effort"]) or row["effort"]*u <= 0
                               or abs(4*row["effort"]-u) > .035 for row in held):
                continue
            if not rolling_wide_valid([row["steer_rad"] for row in held],
                                      [row["gyro_z_rad_s"] for row in held], speed,u,rotation):
                continue
        if (not .018 <= abs(speed) <= .18 or speed*u <= 0 or abs(u) < .10
                or abs(dy) > .004 or abs(rotation - gyro*dt) > radians(1.5)
                or (abs(angle) > radians(5) and (gyro*speed*angle <= 0 or abs(gyro) < .008))):
            continue
        # Bảng ga vẫn tra theo góc đặt cùng thời điểm. Chỉ phép đo độ cong
        # cần ghép chuyển động với góc đặt trước đó đúng khoảng trễ đã đo.
        response_angle = angle
        if delay and abs(angle) >= radians(9):
            earlier = _valid_window(times, frames, t0-delay, t-delay)
            previous_angles = [v["steer_rad"] for v in earlier]
            if (not earlier or any(v["effort"]*u <= 0 for v in earlier)
                    or not all(map(isfinite, previous_angles))
                    or max(previous_angles) - min(previous_angles) > radians(3)
                    or median(previous_angles)*angle <= 0):
                response_angle = None
            else:
                response_angle = median(previous_angles)
        yield (1 if speed > 0 else -1), angle, abs(speed), abs(u), dx, rotation, gyro*dt, response_angle


def _steering_gain(turns):
    """So độ quay với mô hình xe đạp ở cả hai phía, khi tiến và lùi."""
    estimates = []
    for direction, side in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        name = _leg(direction, side)
        group = turns.get((direction, side), ())
        # Mỗi cửa sổ dài hai nhịp C1 và có thể chồng lấn cửa sổ kế bên.
        if len(group) < 6 or sum(abs(dx) for dx, _, _ in group) < .12:
            return None, f"Chưa đủ mẫu lái khi {name}"
        _, lidar, gyro = zip(*group)
        for sensor, source in (("C1", lidar), ("BNO085", gyro)):
            centre = median(source)
            if median(abs(v - centre) for v in source) > .08:
                return None, f"{sensor} dao động khi {name}"
            estimates.append(centre)
        if abs(estimates[-1] - estimates[-2]) > .06:
            return None, f"C1 và BNO085 lệch nhau khi {name}"
        if min(estimates[-2:]) < .65 or max(estimates[-2:]) > 1.15:
            return None, f"Đáp ứng lái ngoài giới hạn khi {name}"
    if max(estimates) - min(estimates) > .12:
        return None, "Đáp ứng lái giữa các cung chênh lệch lớn"
    return round(median(estimates), 2), ""


@dataclass(frozen=True)
class CalibrationFit:
    """Tách kết quả kiểm tra sau khi dừng khỏi bảng dùng trong lúc chạy."""
    profile: DriveProfile
    steering_delay_ms: int | None
    steering_issue: str


def fit_calibration(scans, frames, control_trace=(), *, wheelbase_m=None) -> CalibrationFit:
    """Loại quá độ và ngoại lai, gộp các ô xung đột nhẹ theo trung vị."""
    cells = defaultdict(list)
    assisted = {row["seq"] for row in control_trace if row["curve"] in ("apply", "hold")
                and -.66 <= row["fraction"] < -.52 and 0 < row["validity_ms"] <= 100}
    turns = defaultdict(list)
    times = _frame_times(frames)
    has_base = type(wheelbase_m) in (float, int) and isfinite(wheelbase_m) and wheelbase_m > 0
    delay_ms = _steering_delay_ms(times, frames) if has_base else None
    samples = _samples(scans, frames, assisted, times, (delay_ms or 0) / 1000.)
    for direction, angle, speed, u, dx, yaw, gyro, response_angle in samples:
        cells[direction, _sector(angle, direction), round(speed/.02)].append((speed, angle, u))
        if has_base and response_angle is not None and radians(9) <= abs(response_angle) <= radians(25.8):
            predicted = dx * tan(response_angle) / wheelbase_m
            if abs(predicted) >= .009:
                turns[direction, 1 if angle > 0 else -1].append((dx, yaw / predicted, gyro / predicted))
    rows = defaultdict(list)
    for (direction, sector, _), group in sorted(cells.items()):
        if len(group) < 3:
            continue
        mid = median(u for _, _, u in group)
        stable = [p for p in group if abs(p[2] - mid) <= .025]
        if len(stable) < max(3, .7 * len(group)):
            continue
        groups = rows[direction, sector]
        groups.append(stable)
        # Khi các số đo rất gần nhau, gộp hai ô thay vì đảo quan hệ ga và tốc độ.
        while len(groups) >= 2:
            first, last = (median(p[2] for p in cell) for cell in groups[-2:])
            if first <= last:
                break
            if first - last > .04:
                raise ValueError("Dữ liệu ga và vận tốc mâu thuẫn")
            groups[-2:] = [groups[-2] + groups[-1]]
    points = []
    for (direction, _), groups in rows.items():
        for group in groups:
            speed, angle, duty = map(median, zip(*group))
            points.append(DrivePoint(direction, angle, speed, duty, len(group)))
    gain, issue = _steering_gain(turns) if has_base else (None, "Thiếu chiều dài cơ sở")
    return CalibrationFit(DriveProfile(tuple(points), gain), delay_ms, issue)


def fit_profile(scans, frames, control_trace=(), *, wheelbase_m=None) -> DriveProfile:
    return fit_calibration(scans, frames, control_trace, wheelbase_m=wheelbase_m).profile
