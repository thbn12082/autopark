"""Nối hình học theo kiểu thao tác đã chọn. Kiểm từng cung trên vật cản của bản đồ hiện tại."""
from dataclasses import dataclass, replace
from itertools import groupby
import math

from autopark.domain.computation import checkpoint
from autopark.domain.types import wrap_angle
from autopark.geometry.fast_collision import FastCollisionChecker
from autopark.geometry.footprint import check_motion, check_pose, path_clear
from autopark.planning import reeds_shepp_full as rs
from autopark.planning.computation import controlled_plan
from autopark.planning.c1_preview import C1Preview
from autopark.planning.trajectory import TerminalBrake, build_trajectory
from autopark.planning.types import PlanResult
from autopark.simulation.vehicle import integrate_bicycle


# Chuyển sang bộ quay đầu phía trên góc này. Các tiếp tuyến vẫn
# cắt nhau hữu hạn khi thân xe vừa quay quá 90°.
TANGENT_LIMIT = math.radians(115.) + 1e-9


@dataclass(frozen=True)
class ArcParams:
    intent: str
    time_limit: float = .5
    approach_m: float = 0.
    min_leg_m: float = 0.
    steering_gain: float | None = None
    min_curve: float = 0.
    preview: C1Preview | None = None


def _arcs(x, y, yaw, intent):
    """Trả dãy (quãng đường có dấu, độ cong có dấu) trong hệ trục sau."""
    if intent == "aligned" and abs(yaw) < 1e-6 and abs(x) > .01:
        if abs(y) < 1e-6:
            return [(x, 0.)]
        # Hai cung cùng chiều chạy, đổi dấu góc lái ở giữa. atan(y/x)
        # cho chiều dài âm khi đích ở sau và không vòng ngược qua pi.
        if abs(y) <= abs(x) * .5:
            r = (x*x + y*y) / (4*y)
            length = 2*r*math.atan(y/x)
            return [(length, 1/r), (length, -1/r)]
    if intent in ("left_s", "right_s") and x > 0 and abs(y) > .001 and abs(yaw) < 1e-6:
        # Hai cung đối xứng nối hai hướng song song.
        r = (x*x + y*y) / (4*y)
        angle = 2 * math.atan2(y, x)
        return [(r * angle, 1/r), (r * angle, -1/r)]
    if intent == "two_changes" and abs(yaw) > .01:
        # Hai cung tiến/lùi quay cùng chiều, rồi tiến thẳng theo hướng cuối.
        a = 2 * math.sin(yaw/2) - math.sin(yaw)
        b = 1 - 2 * math.cos(yaw/2) + math.cos(yaw)
        c, s = math.cos(yaw), math.sin(yaw)
        determinant = a*s - b*c
        if abs(determinant) > 1e-6:
            r = (x*s - y*c) / determinant
            straight = (a*y - b*x) / determinant
            if r*yaw > 0 and straight > 0:
                return [(r*yaw/2, 1/r), (-r*yaw/2, -1/r), (straight, 0)]
    if intent in ("forward", "reverse", "forward_entry", "reverse_entry"):
        direction = 1 if intent in ("forward", "forward_entry") else -1
        if abs(yaw) < 1e-6 and abs(y) < 1e-5 and direction*x > 0:
            return [(x, 0)]
        if abs(math.sin(yaw)) > 1e-5:
            r = x / math.sin(yaw)
            if direction*r*yaw > 0 and abs(r*(1-math.cos(yaw)) - y) < 1e-5:
                return [(r*yaw, 1/r)]
    return []


def _opposed_curvature(x, y, yaw):
    """Độ cong hai cung ngược dấu, nối cả vị trí và hướng đích khác điểm đầu."""
    d = y*(1+math.cos(yaw)) - x*math.sin(yaw)
    square = x*x + y*y
    return (d + math.copysign(math.sqrt(d*d + 2*square*(1-math.cos(yaw))), d)) / square


def _shallow_entry(x, y, yaw, cfg, intent, steering_gain=None):
    """Hai cung cùng chiều chạy để sửa lệch nhỏ suốt chặng, kể cả khi đích hơi xoay."""
    # Sau khi khựng, đích cũ có thể lệch vài phần mười mm trong hệ
    # C1 mới. Đường một chiều vẫn được phép nối bằng hai cung nhẹ
    # cùng số. Không đổi đích hoặc thêm một chặng ngược chiều.
    direction = {"forward": 1, "reverse": -1, "forward_entry": 1,
                 "reverse_entry": -1, "aligned": 1 if x > 0 else -1}.get(intent)
    # Độ lệch ngang cho phép phụ thuộc khoảng lùi và góc cần đánh.
    if not direction or direction*x < cfg.length or abs(yaw) > math.radians(8):
        return []
    # Với hai độ cong k và -k, giải góc giao từ vị trí và góc đích.
    # Chỉ giữ nghiệm đi đúng chiều trên cả hai phần của đường.
    s, c = math.sin(yaw), math.cos(yaw)
    k = _opposed_curvature(x, y, yaw)
    # Khi biết đáp ứng lái, dùng cùng giới hạn với nhánh tiến chỉnh.
    # Tránh loại một đường lùi chỉ vì ô lệch hướng một phần nhỏ của độ.
    limit = min(cfg.max_steer, math.radians(10))
    if intent == "aligned" and direction < 0 and steering_gain is not None and .65 <= steering_gain <= 1.:
        limit = _parallel_limit(cfg, steering_gain)
    if abs(k) < 1e-8 or math.atan(abs(k)*cfg.wheelbase) > limit:
        return []
    turn = math.atan2(x*k + s, 1+c - y*k)
    parts = [(turn/k, k), ((turn-yaw)/k, -k)]
    return parts if all(direction*length >= 0 for length, _ in parts) else []


@controlled_plan(.5)
def plan(start, goal, cfg, obstacles, bounds, params):
    x, y = start.to_body(goal.x, goal.y)
    yaw = wrap_angle(goal.yaw - start.yaw)
    arcs = _arcs(x, y, yaw, params.intent) or _shallow_entry(x, y, yaw, cfg, params.intent, params.steering_gain)
    if (params.intent == "aligned" and x > 0 and abs(yaw) < 1e-6 and params.min_leg_m > 0
            and 4*abs(y)*cfg.min_turn_radius > x*x + y*y):
        # Khi không thể đi hết chữ S trong khoảng dọc hiện có, lùi
        # thẳng lấy chỗ. Hai cung vẫn kết thúc chính xác tại đích cũ.
        radius = 1.2 * cfg.min_turn_radius
        span = math.sqrt(max(0., 4*abs(y)*radius - y*y))
        approach = max(params.min_leg_m + .03, span - x, 2*abs(y) - x)
        arcs = [(-approach, 0.), *_arcs(x + approach, y, yaw, "aligned")]
    if len(arcs) == 3 and params.intent == "two_changes" and params.approach_m > 0:
        # Thêm đoạn thẳng đầu/cuối và bù đúng hình chiếu ở giữa. Hai cung vẫn
        # giữ góc quay cũ, nhưng xe có đủ đường để khởi hành sau mỗi lần đổi số.
        detour = params.approach_m
        half_yaw = wrap_angle(goal.yaw - start.yaw) / 2
        arcs = [(detour, 0), arcs[0], (-2*detour*math.cos(half_yaw), 0),
                arcs[1], (arcs[2][0] + detour, 0)]
    trajectory = _connect(start, goal, cfg, obstacles, bounds, arcs)
    if (params.preview is not None and abs(x) >= cfg.length and abs(yaw) <= math.radians(8.)
            and params.intent in ("aligned", "forward", "reverse", "forward_entry", "reverse_entry")
            and (trajectory is None or params.preview.first_conflict(trajectory) is not None)):
        # Nếu hai cung đối xứng bị vướng thì dời điểm đổi góc lái
        # bằng cách đổi tỉ số bán kính. Giữ chính xác cả đích lẫn góc
        # và vẫn kiểm từng ứng viên với cùng khoảng dự phòng C1.
        direction = 1 if x > 0 else -1
        expected = {"forward":1, "reverse":-1, "forward_entry":1, "reverse_entry":-1}
        if direction == expected.get(params.intent,direction):
            limit = min(cfg.max_steer, math.radians(10.))
            for ratio in (.8, 1.25, .625, 1.6, .5, 2., .4, 2.5):
                checkpoint()
                for pair in _opposed_pair(x, y, yaw, cfg.wheelbase, limit, ratio=ratio):
                    if len(pair) != 2 or any(d * direction < cfg.width/2 for d, _ in pair):
                        continue
                    trial = _connect(start, goal, cfg, obstacles, bounds, pair)
                    if trial is not None and params.preview.first_conflict(trial) is None:
                        return PlanResult("OK", "Hai cung khác bán kính cùng chiều chạy", trial)
    if trajectory is None:
        return PlanResult("NO_PATH", "Cung vượt góc lái, vùng trống hoặc không nối tới đích")
    if params.intent == "two_changes" and params.min_leg_m > 0:
        pts = trajectory.points
        if any(pts[b].s - pts[a].s <= params.min_leg_m for a, b in trajectory.segments):
            return PlanResult("NO_PATH", "Chặng chỉnh hướng quá ngắn để khởi hành và hãm")
    return PlanResult("OK", "Đã nối cung theo kiểu thao tác", trajectory)


def _connect(start, goal, cfg, obstacles, bounds, arcs, *, fast_check=None, clearance=0.,
             bend_reserve_m=0.):
    pose = start
    raw = []
    for distance, curvature in arcs:
        if abs(distance) < 1e-8:
            continue
        steer = math.atan(cfg.wheelbase * curvature)
        if abs(steer) > cfg.max_steer:
            return None
        direction = 1 if distance > 0 else -1
        count = max(1, math.ceil(abs(distance) / .012))
        raw.append((pose, direction, steer))
        for _ in range(count):
            checkpoint()
            pose = integrate_bicycle(pose, distance/count, steer, 1., cfg.wheelbase)
            if fast_check is not None and not fast_check.pose_obj_ok(pose):
                return None
            raw.append((pose, direction, steer))
    if not raw or pose.distance_to(goal) > 1e-5 or abs(pose.heading_error_to(goal)) > 1e-5:
        return None
    if not path_clear(cfg, [row[0] for row in raw], obstacles, bounds, clearance):
        return None
    return build_trajectory(raw, goal, cfg, .10, .07, bend_reserve_m=bend_reserve_m)


CALIBRATION_INTENT = "drive_calibration"
CALIBRATION_END = .10


@controlled_plan(.5)
def plan_calibration(start, goal, cfg, obstacles, bounds, params):
    """Một đường chữ S đi và về để đo cả hai chiều, hai phía và một lần đổi chiều."""
    if params.intent != CALIBRATION_INTENT:
        return PlanResult("NO_PATH", "Thiếu yêu cầu hiệu chuẩn")
    x, y = start.to_body(goal.x, goal.y)
    if (abs(abs(x)-CALIBRATION_END) > 1e-6 or abs(y) > 1e-6
            or abs(start.heading_error_to(goal)) > 1e-6):
        return PlanResult("NO_PATH", "Đích hiệu chuẩn phải cách mốc đầu 10 cm trên trục xe")
    first = 1 if x > 0 else -1
    bend = math.tan(math.radians(12)) / cfg.wheelbase
    # Ưu tiên cung dài để có thêm mẫu. Khi sàn hẹp, thu ngắn cung và
    # giữ ít nhất 26 cm trả thẳng ở cả hai đầu trước khi dừng.
    # Khi lùi trước, dành thêm đoạn cho góc 21° ổn định trước lúc đổi
    # phía. Giữ nguyên tổng chiều dài, đoạn thẳng đầu/cuối và trần ga.
    compact = (.08, .16, .26) if first < 0 else (.12, .12, .26)
    for gentle_m, strong_m, tail_m in ((.17, .19, .36), compact):
        for side in (1, -1):
            arc = side * bend
            strong = side * math.tan(math.radians(21)) / cfg.wheelbase
            outward = [(.36, 0.), (gentle_m, arc), (strong_m, strong),
                       (strong_m, -strong), (gentle_m, -arc), (tail_m, 0.)]
            # Đảo chiều dọc thân xe, vẫn kiểm từng tư thế với đúng phần nhô đầu và đuôi.
            outward = [(first*distance, k) for distance, k in outward]
            inward = [(-distance, k) for distance, k in reversed(outward)]
            inward[-1] = (-outward[0][0] + first*CALIBRATION_END, 0.)
            path = _connect(start, goal, cfg, obstacles, bounds, outward + inward)
            if path is not None and path.n_cusps == 1:
                path.source_id = CALIBRATION_INTENT
                label = "Tiến chữ S, dừng rồi lùi về" if first > 0 else "Lùi chữ S, dừng rồi tiến về"
                return PlanResult("OK", label, path)
    return PlanResult("NO_PATH", "C1 chưa thấy đủ chỗ cho cả đường hiệu chuẩn đi và về")


@controlled_plan(.65)
def plan_three_bends(start, goal, cfg, obstacles, bounds, params):
    """Ba cung cùng bán kính, hai lần đổi chiều. Giữ nguyên hai đầu mút."""
    x, y = start.to_body(goal.x,goal.y)
    theta = start.heading_error_to(goal)
    angle = abs(theta)
    if not math.radians(45.) <= angle <= TANGENT_LIMIT or params.min_leg_m <= 0.:
        return PlanResult("NO_PATH", "Không cần nối ba cung")
    turn = math.copysign(1., theta)
    sign = -1 if params.intent == "reverse_entry" else 1
    sin_a, cos_a = math.sin(angle), math.cos(angle)
    candidates = []
    # Phản chiếu về chuyển động tiến và hướng quay dương. Vectơ
    # chênh giữa cung đơn và đích bằng hai lần dây cung giữa.
    for grow in (0., .25, .5, 1., 1.5):
        radius = cfg.min_turn_radius + grow*cfg.width
        for lead in (0., cfg.width/2, .75*cfg.width, cfg.width, cfg.width*1.5):
            for tail in (0., cfg.width/2, cfg.width, cfg.length):
                u = sin_a - (sign*x-lead-tail*cos_a)/radius
                v = 1.-cos_a - (sign*turn*y-tail*sin_a)/radius
                ratio = math.hypot(u,v)/4.
                if not 0. < ratio < 1.:
                    continue
                middle, half = math.atan2(v,u), math.asin(ratio)
                one, two, three = middle-half, 2*half, angle-middle-half
                if min(one,two,three) <= 0.:
                    continue
                lengths = lead+one*radius, two*radius, tail+three*radius
                if min(lengths) <= params.min_leg_m:
                    continue
                k = sign*turn/radius
                parts = ((sign*lead,0.), (sign*one*radius,k),
                         (-sign*two*radius,-k), (sign*three*radius,k), (sign*tail,0.))
                # Trừ hình chiếu đoạn lấy đà ngay khi giải cung. Không
                # thêm đoạn thẳng sau khi kiểm vì sẽ làm dịch đích.
                cost = (lead < .06, min(lengths) < params.min_leg_m+cfg.width,
                        min(lengths) < params.min_leg_m+.04, sum(lengths)-.3*tail)
                candidates.append((cost,parts))
    fast = FastCollisionChecker(cfg,obstacles,bounds,margin=.012)
    for _, parts in sorted(candidates):
        checkpoint()
        path = _connect(start,goal,cfg,obstacles,bounds,parts,fast_check=fast,clearance=.012)
        if path is None or path.n_cusps != 2:
            continue
        if abs(parts[0][0]) > 0.:
            i, j = path.segments[0]
            first_curve = next((x.s for x in path.points[i:j+1] if abs(x.steer) > .0005), None)
            if first_curve is None or first_curve-path.points[i].s < .06:
                continue
        path.rolling_turns = True
        path.reverse_corner_reserve_m = params.min_leg_m
        if params.preview is None or not params.preview.first_conflict(path):
            return PlanResult("OK","Nối ba cung, giữ chiều vào ô",path)
    return PlanResult("NO_PATH","Thiếu khoảng trống cho ba cung")


def compact_corner_applicable(x, y, yaw, cfg):
    """Đích cua tới trước nhưng hai nhánh đều ngắn hơn bán kính quay nhỏ nhất."""
    return (math.radians(80) <= abs(yaw) <= math.radians(100) and y*yaw > 0
            and cfg.width <= min(x, abs(y)) and max(x, abs(y)) < cfg.min_turn_radius)


@controlled_plan(.5)
def plan_compact_corner(start, goal, cfg, obstacles, bounds, params):
    """Lùi lấy chỗ, tiến một cung rồi lùi thẳng tới đích. Không dịch đích."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = wrap_angle(goal.yaw - start.yaw)
    if params.intent != "compact_corner" or not compact_corner_applicable(x, y, yaw, cfg):
        return PlanResult("NO_PATH", "Không phải góc cua ngắn")
    a, side = abs(yaw), math.copysign(1., y)
    s, c = math.sin(a), math.cos(a)
    # Giải đồng thời hai đoạn thẳng theo bán kính R của cung giữa.
    # Chừa thêm dung sai điểm đổi chiều để chặng cuối vẫn đủ dự phòng hãm.
    minimum = params.min_leg_m + .03
    r0 = max(cfg.min_turn_radius, (abs(y) + minimum*s)/(1-c),
             ((x + minimum)*s - abs(y)*c)/(1-c))
    if params.steering_gain is not None and .65 <= params.steering_gain < 1.:
        # Tránh phải giữ hết lái trong suốt cung. Chừa chỗ sửa hướng.
        r0 = max(r0, cfg.wheelbase/(params.steering_gain*math.tan(math.radians(24.5))))
    fast = FastCollisionChecker(cfg, obstacles, bounds)
    for extra in (0., .01, .02, .04, .06):
        checkpoint()
        radius = r0 + extra
        finish = (radius*(1-c) - abs(y))/s
        lead = radius*s - x - finish*c
        parts = [(-lead, 0.), (radius*a, side/radius), (-finish, 0.)]
        tr = _connect(start, goal, cfg, obstacles, bounds, parts, fast_check=fast)
        if tr is not None and tr.n_cusps == 2 and min(lead, finish) > params.min_leg_m:
            return PlanResult("OK", "Lùi lấy chỗ, tiến qua góc rồi lùi thẳng", tr)
    return PlanResult("NO_PATH", "Không đủ chỗ kéo dài hai chặng lùi")


def reverse_corner_applicable(x, y, yaw):
    """Đích nằm phía sau, đuôi dịch ngược dấu quay của thân xe."""
    return x < 0 and y*yaw < 0 and math.radians(60) <= abs(yaw) <= math.radians(115)


def reverse_adjustment_applicable(x, y, yaw, cfg):
    """Đích chếch sau cần đổi hướng. Hai cung không đòi hỏi góc vuông."""
    return (x < 0 and y*yaw < 0 and abs(yaw) <= math.radians(115)
            and (reverse_corner_applicable(x, y, yaw)
                 or (abs(y) >= cfg.width and abs(yaw) > math.radians(8))))


def _reverse_corner(x, y, yaw, cfg, reserve, lead=None):
    """Lùi thẳng, ôm cua rồi nới bán kính trong đoạn hãm, giữ nguyên đích."""
    if not reverse_corner_applicable(x, y, yaw) or not reserve > 0:
        return
    if lead is not None and not 0 <= lead <= -x:
        return
    a = abs(yaw)
    side = -math.copysign(1., yaw)
    x, y = -x, side * y
    s, c = math.sin(a), math.cos(a)
    # Chiếu lên pháp tuyến hướng cuối để loại độ dài đoạn trả thẳng.
    span = x*s - y*c
    if span < cfg.min_turn_radius * (1 - c):
        return
    # Đích thả tự do cho phép chọn đoạn đầu. Khi có sẵn đoạn thẳng,
    # chỉ giải bán kính và đoạn cuối, không dịch điểm bắt đầu cua.
    if lead is None:
        radius = min(span, y) / (1 - c)
        if radius >= max(cfg.min_turn_radius, cfg.wheelbase / math.tan(math.radians(17))):
            yield [(-max(0., span - radius*(1-c))/s, 0.), (-radius*a, side/radius),
                   (-max(0., y - radius*(1-c))/s, 0.)]
            return
    for angle in (17., 18., 19.):
        end = cfg.wheelbase / math.tan(math.radians(angle))
        q = reserve / end
        if q >= a or end < cfg.min_turn_radius:
            continue
        # Trong 6 lát cung trước vùng hãm, nội suy bán kính theo góc quay.
        ramp = min(q * .4, (a - q) / 2)
        steps = [(a - q - ramp, 0.), *[(ramp/6, (i + .5)/6) for i in range(6)], (q, 1.)]
        rem = a
        coeff = lateral = 0.
        for delta, blend in steps:
            coeff += blend * (math.cos(rem - delta) - math.cos(rem))
            lateral += blend * (math.cos(a - rem) - math.cos(a - rem + delta))
            rem -= delta
        # Hai hình chiếu đều tuyến tính theo bán kính đầu. Khi không
        # ấn định đoạn thẳng, lấy bán kính lớn nhất để giảm góc lái.
        approach = lead or 0.
        first = (span - approach*s - end*coeff) / (1 - c - coeff)
        if lead is None:
            first = min(first, (y - end*lateral) / (1 - c - lateral))
            approach = max(0., (span - first*(1-c-coeff) - end*coeff) / s)
        if first < cfg.min_turn_radius or first >= end:
            continue
        tail = (y - first*(1-c-lateral) - end*lateral) / s
        arcs = [(-approach, 0.)]
        for delta, blend in steps:
            radius = first + blend * (end - first)
            arcs.append((-radius*delta, side/radius))
        if tail >= -1e-7:
            yield [*arcs, (-max(0., tail), 0.)]


@controlled_plan(.5)
def plan_reverse_corner(start, goal, cfg, obstacles, bounds, params):
    """Ưu tiên trả lái dần trước đích. Mọi ứng viên vẫn qua kiểm va chạm."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = wrap_angle(goal.yaw - start.yaw)
    for arcs in _reverse_corner(x, y, yaw, cfg, params.min_leg_m, params.approach_m or None):
        checkpoint()
        trajectory = _connect(start, goal, cfg, obstacles, bounds, arcs)
        if trajectory is not None:
            # Đường quá gắt cần đủ góc lái để theo hình học đã chọn.
            # Chỉ dùng giảm tải khi có thể mở lái nhẹ trên một cung duy nhất.
            if max(abs(p.steer) for p in trajectory.points) <= math.radians(23):
                trajectory.reverse_corner_reserve_m = params.min_leg_m
            return PlanResult("OK", "Lùi theo cung mở dần trước đích", trajectory)
    return PlanResult("NO_PATH", "Không đủ chỗ để nới cung lùi trước đích")


def lateral_reverse_entry(x, y, yaw, cfg):
    """Đích nằm ngang trục sau hoặc nhích lên trước sau một lần lùi dở."""
    return (0 <= x <= cfg.width / 2 and cfg.width <= abs(y) and math.hypot(x, y) <= .50
            and y*yaw < 0 and math.radians(60) <= abs(yaw) <= math.pi / 2)


def _reverse_adjustments(x, y, yaw, cfg, reserve, *, reduced_response=False):
    """Lùi vào cung, tiến chỉnh hướng rồi lùi thẳng. Hai lần đổi chiều đều có chỗ lấy đà."""
    lateral = lateral_reverse_entry(x, y, yaw, cfg)
    if not (reverse_adjustment_applicable(x, y, yaw, cfg) or lateral) or not reserve > 0:
        return
    # Quy về trường hợp đuôi sang trái. Trong hệ này X dương về đuôi,
    # Y dương về phía ô. Chiếu hai cung lên X,Y để giải hai đoạn thẳng.
    side = -math.copysign(1., yaw)
    angle = abs(yaw)
    s, c = math.sin(angle), math.cos(angle)
    # Trả lái trước khi mất quyền bù tải ở cuối chặng. Khi quay vuông góc
    # cần thêm 6 cm cho vùng rút bù. Giữ đường cũ nếu không đủ chỗ.
    distance = math.hypot(x, y)
    near = distance <= .50 and angle <= math.pi / 2
    perpendicular = .50 < distance <= 1. and math.radians(85.) <= angle <= math.radians(95.)
    angles = [10.75,] if lateral else [10.75, 11, 13, 14, 15, 16, 17, 18, 19]
    if perpendicular and reduced_response and not lateral:
        angles = (16, 15, *[a for a in angles if a not in (15, 16)])
    for reverse_deg in angles:
        forward_angles = [10, 12] if reverse_deg < 16 else [12, 10, 14]
        if lateral:
            # Rút ngắn chặng lùi bằng cách giao thêm phần xoay cho chặng tiến.
            forward_angles = (11.5, 11., 10.5, 10.)
        elif reverse_deg <= 11:
            forward_angles = (10,)
        for forward_deg in forward_angles:
            rr = cfg.wheelbase / math.tan(math.radians(reverse_deg))
            rf = cfg.wheelbase / math.tan(math.radians(forward_deg))
            if min(rr, rf) < cfg.min_turn_radius:
                continue
            straight_lengths = (0.,)
            if reverse_deg == 10.75 or (perpendicular and reduced_response and reverse_deg in (15, 16)):
                if lateral:
                    # Quãng dự phòng phải nằm trọn trên đoạn thẳng sau cung.
                    straight_lengths = (reserve,)
                elif near:
                    straight_lengths = (reserve, 0.)
                else:
                    straight_lengths = (reserve + .06, 0.)
            for straight in straight_lengths:
                # Tìm đoạn lấy đà ngắn nhất theo mm. Chỉ thử thêm mỗi 2 cm
                # cho các ứng viên cũ để giới hạn chi phí kiểm vật cản.
                wide = reverse_deg <= 11
                stop_mm = 721 if wide else (501 if reverse_deg < 16 else 201)
                if straight:
                    stop_mm = 1121
                next_check = 0
                for mm in range(0, stop_mm, 1 if wide else 20):
                    if mm < next_check:
                        continue
                    checkpoint()
                    adjust = reserve + .07 + mm / 1000.
                    split = angle - adjust / rf
                    if split <= 0 or (straight and rr*split < .07):
                        break
                    u, v = math.sin(split), math.cos(split)
                    # Trừ hình chiếu của đoạn trả thẳng trước khi giải hai đoạn còn lại.
                    tail = (side*y - rr*(1-v) + rf*(v-c) - straight*u) / s
                    lead = -x - rr*u + rf*(s-u) - tail*c - straight*v
                    if lead < .07 or tail < reserve + .06 or lead + rr*split + straight < reserve + .06:
                        continue
                    parts = [(-lead, 0.), (-rr*split, side/rr)]
                    if straight:
                        parts.append((-straight, 0.))
                    elif lead + rr*split < 2*reserve:
                        # Nếu phần lớn cung ngắn nằm trong vùng hãm, xe mất
                        # lực trước khi tới điểm đổi chiều. Kéo dài tiếp tuyến
                        # rồi đi ngược lại đúng đoạn đó, không đổi tư thế đích.
                        room = reserve + .06
                        yield [*parts, (-room, 0.), (room, 0.),
                               (adjust, -side/rf), (-tail, 0.)]
                    yield [*parts, (adjust, -side/rf), (-tail, 0.)]
                    if straight:
                        break
                    next_check = mm + 20


def _lateral_curve_speed(path, cfg, reserve):
    """Tạo đà ở cung đầu, giữ nguyên tốc độ các đoạn thẳng và dự phòng hãm."""
    first, last = path.segments[0]
    points = path.points
    arc_start = None
    for i in range(first + 1, last):
        pt = points[i]
        left = points[last].s - pt.s
        if abs(pt.steer) < 1e-6 or left <= reserve or pt.v < .10:
            continue
        # Tăng dần từ 10 đến 12 cm/s trong 2 cm đầu, trả dần trước đoạn hãm.
        if arc_start is None:
            arc_start = points[i-1].s
        extra = .02 * min(1., (left - reserve)/.03, (pt.s - arc_start)/.02)
        v = min(pt.v + extra, cfg.max_speed,
                math.sqrt(points[i-1].v**2 + 2*cfg.max_accel*(pt.s - points[i-1].s)),
                math.sqrt(points[i+1].v**2 + 2*cfg.max_decel*(points[i+1].s - pt.s)))
        points[i] = replace(pt, v=max(pt.v, v))


@controlled_plan(.5)
def plan_reverse_adjustment(start, goal, cfg, obstacles, bounds, params):
    """Dự phòng cho ô lệch bên hông hoặc phía sau khi cần tiến chỉnh."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = wrap_angle(goal.yaw - start.yaw)
    if params.intent != "reverse_entry" and lateral_reverse_entry(x, y, yaw, cfg):
        return PlanResult("NO_PATH", "Chỉ thử đích ngang hông cho thao tác lùi vào ô")
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=.01)
    reduced = params.steering_gain is not None and .65 <= params.steering_gain < 1.
    for parts in _reverse_adjustments(x, y, yaw, cfg, params.min_leg_m, reduced_response=reduced):
        path = _connect(start, goal, cfg, obstacles, bounds, parts, fast_check=fast)
        if path is not None and path.n_cusps == 2 and all(
                path.points[b].s - path.points[a].s > params.min_leg_m for a, b in path.segments):
            # Bám thử và chạy thật phải dùng cùng dự phòng trước điểm đổi chiều.
            path.reverse_corner_reserve_m = params.min_leg_m
            if lateral_reverse_entry(x, y, yaw, cfg):
                _lateral_curve_speed(path, cfg, params.min_leg_m)
            return PlanResult("OK", "Lùi theo cung, tiến chỉnh hướng và lùi thẳng vào đích", path)
    return PlanResult("NO_PATH", "Thiếu khoảng trống cho ba chặng chỉnh hướng")


def forward_setup_applicable(x, y, yaw, cfg):
    """Đích chếch phía trước, đuôi xe đích hướng về phía ô."""
    # Khi xoay vuông góc, cần đủ khoảng lùi thẳng sau cung thứ hai.
    perpendicular = abs(abs(yaw) - math.pi/2) <= math.radians(5) + 1e-9
    max_side = .80 if perpendicular else .50
    return (cfg.width / 2 < x <= .50 and cfg.width <= abs(y) <= max_side
            and y*yaw < 0 and (perpendicular or math.radians(45.) <= abs(yaw) <= math.pi / 2))


def _forward_setups(x, y, yaw, cfg, reserve, *, align_early=False):
    """Chiếu hai cung lên trục xe để tìm đoạn lấy đà và đoạn lùi thẳng cuối."""
    side = math.copysign(1., y)
    angle = abs(yaw)
    s, c = math.sin(angle), math.cos(angle)
    # Bắt đầu thẳng, rẽ ra xa ô, trả thẳng trước đổi chiều, rồi lùi cong vào ô.
    # Giữ cả hai đoạn trả thẳng dài ít nhất bằng dự phòng của bộ ga.
    # Khi kéo quá 90° một chút, chia thêm góc cho chặng lùi nếu chặng
    # tiến thiếu đoạn lấy đà. Không làm tròn hướng đích về 90°.
    splits = range(40, 71)
    if angle > math.pi / 2:
        splits = (*splits, *range(39, 29, -1))
    angles = ((13., 15.), (12., 15.), (11., 15.), (13., 16.))
    if align_early:
        # Khi sườn ô xa, ưu tiên xoay nhiều hơn ở chặng tiến để xe đã
        # thẳng trục trước miệng ô. Có thể đặt lái ngay tại chỗ xuất phát.
        splits = range(60, 27, -1)
        angles = ((15., 16.), (14., 16.), (13., 16.), (13., 15.))
    for forward, reverse in angles:
        rf = cfg.wheelbase / math.tan(math.radians(forward))
        rr = cfg.wheelbase / math.tan(math.radians(reverse))
        if min(rf, rr) < cfg.min_turn_radius:
            continue
        for percent in splits:
            checkpoint()
            turn = angle * percent / 100
            u, v = math.sin(turn), math.cos(turn)
            tail = (abs(y) - rf*(v - 1) - rr*(v - c) + reserve*u) / s
            lead = x - rf*u + rr*(s - u) - reserve*v + tail*c
            # Trả lái sớm cần một thân xe thẳng trục trước vùng dự phòng hãm.
            if lead >= (0. if align_early else .07) and tail >= reserve + (cfg.length if align_early else .06):
                yield [(lead, 0.), (rf*turn, -side/rf), (reserve, 0.),
                       (-rr*(angle - turn), side/rr), (-tail, 0.)]


@controlled_plan(.5)
def plan_forward_setup(start, goal, cfg, obstacles, bounds, params):
    """Một lần tiến chỉnh và lùi vào ô, kiểm thân xe trên toàn quỹ đạo."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = wrap_angle(goal.yaw - start.yaw)
    if (params.intent != "reverse_entry" or not params.min_leg_m > 0
            or not forward_setup_applicable(x, y, yaw, cfg)):
        return PlanResult("NO_PATH", "Không phải ô chếch phía trước cần lùi vào")
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=.01)
    for parts in _forward_setups(x, y, yaw, cfg, params.min_leg_m):
        path = _connect(start, goal, cfg, obstacles, bounds, parts, fast_check=fast)
        if path is not None and path.n_cusps == 1:
            path.reverse_corner_reserve_m = params.min_leg_m
            return PlanResult("OK", "Tiến trả thẳng, lùi vào ô", path)
    return PlanResult("NO_PATH", "Không đủ chỗ để trả thẳng trước và sau đổi chiều")


def _balanced_shuffles(x, y, yaw, cfg, reserve):
    """Giải hai đoạn thẳng còn lại khi đã chọn hai bán kính và góc ở lần đổi chiều đầu."""
    side = math.copysign(1., yaw)
    angle, y = abs(yaw), side*y
    sin_end, cos_end = math.sin(angle), math.cos(angle)
    radii = [cfg.min_turn_radius*ratio for ratio in (1.02, 1.07, 1.16, 1.25, 1.34, 1.43)]
    for split in range(5, 12):
        checkpoint()
        turn = angle*split/20
        sin_mid, cos_mid = math.sin(turn), math.cos(turn)
        det = math.sin(angle - turn)
        if det < 1e-5:
            continue
        for forward_radius in radii:
            for reverse_radius in radii:
                arc_in = forward_radius*turn
                arc_out = reverse_radius*(angle - turn)
                dx = x - forward_radius*sin_mid + reverse_radius*(sin_end - sin_mid)
                dy = y - forward_radius*(1 - cos_mid) - reverse_radius*(cos_end - cos_mid)
                for steps in range(7):
                    lead = cfg.wheelbase*steps/10
                    back = (dy*cos_end - (dx - lead)*sin_end)/det
                    finish = (dy*cos_mid - (dx - lead)*sin_mid)/det
                    if back >= 0 and min(lead + arc_in, back + arc_out, finish) > reserve:
                        lengths = (lead, arc_in, -back, -arc_out, finish)
                        arcs = list(zip(lengths, (0., side/forward_radius, 0., -side/reverse_radius, 0.)))
                        yield sum(map(abs, lengths)), arcs


@controlled_plan(.7)
def plan_balanced(start, goal, cfg, obstacles, bounds, params):
    """Thử tiến–lùi–tiến với ba chặng đủ chỗ bù khởi hành."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    if (params.steering_gain is not None and .65 <= params.steering_gain < 1.
            and math.radians(20) < abs(yaw) < math.radians(75)):
        # Dành đoạn lùi thẳng cuối cho cả thời gian rút bù và quãng hãm.
        pool = _head_in_candidates(start, goal, cfg, params.min_leg_m + .04,
                                   runout=params.min_leg_m + .06, straighten=True)
        candidates = ((score, parts) for score, parts in pool
                      if abs(math.atan(parts[3][1] * cfg.wheelbase)) >= params.min_curve - 1e-9)
        checked = ParkingArcParams(params.min_leg_m + .01, entry_direction=1)
        result = _checked_entry(start, goal, cfg, obstacles, bounds, checked, candidates)
        if result.ok:
            result.trajectory.reverse_corner_reserve_m = params.min_leg_m
            return result
    fast = FastCollisionChecker(cfg, obstacles, bounds)
    candidates = sorted(_balanced_shuffles(x, y, yaw, cfg, params.min_leg_m), key=lambda pair: pair[0])
    for _, arcs in candidates:
        trajectory = _connect(start, goal, cfg, obstacles, bounds, arcs, fast_check=fast)
        if trajectory is not None:
            points = trajectory.points
            if all(points[b].s - points[a].s > params.min_leg_m for a, b in trajectory.segments):
                return PlanResult("OK", "Ba chặng đủ chỗ bù khởi hành", trajectory)
    return PlanResult("NO_PATH", "Chưa có ba chặng đủ dài trong vùng đã quét")


@dataclass(frozen=True)
class ParkingArcParams:
    min_leg_m: float
    time_limit: float = .6
    entry_direction: int | None = None
    min_curve: float = 0.
    max_cusps: int | None = None


@dataclass(frozen=True)
class ParallelParams:
    min_leg_m: float
    steering_gain: float
    min_curve: float
    time_limit: float = .6
    preview: C1Preview | None = None


def _parallel_limit(cfg, steering_gain):
    # Chừa phần đánh lái từ 23° tới giới hạn cơ khí cho bộ bám sửa sai.
    return min(cfg.max_steer, math.atan(steering_gain * math.tan(math.radians(23))))


def needs_parallel_correction(x, y, yaw, cfg, steering_gain):
    """Chọn đường đủ góc lái dự phòng, kể cả khi ô C1 hơi lệch hướng."""
    if x >= 0 or abs(y) < cfg.width or abs(yaw) > math.radians(10):
        return False
    required = math.atan(cfg.wheelbase * abs(_opposed_curvature(x, y, yaw)))
    return required > _parallel_limit(cfg, steering_gain)


def _parallel_corrections(x, y, yaw, cfg, params):
    """Lùi theo chữ S, trả thẳng rồi tiến chỉnh. Tính ngược từ đúng tư thế đích."""
    side = math.copysign(1., y)
    end = yaw * side
    # Chừa góc lái để sửa sai. Góc danh nghĩa là góc trong mô hình xe đạp.
    max_curve = _parallel_limit(cfg, params.steering_gain)
    for angle in (6., 8., 10., 12., 14., 16.):
        checkpoint()
        if math.radians(angle) > max_curve:
            continue
        radius = cfg.wheelbase / math.tan(math.radians(angle))
        for extra in (.03, .05, .07, .09):
            forward = params.min_leg_m + extra
            j = forward / radius - end
            u, v = math.sin(j), math.cos(j)
            bx = x - radius*(math.sin(end) + u)
            by = abs(y) + radius*(math.cos(end) - v)
            for delta in (.1, .5, 1.):
                # Chọn bán kính thuộc vùng bù tải đã kiểm và nằm trong
                # khả năng lái đo được. Tính đoạn thẳng từ chính bán kính đó.
                nominal = params.min_curve + math.radians(delta)
                if not 0 < nominal <= max_curve:
                    continue
                r = cfg.wheelbase / math.tan(nominal)
                p, q = -bx + r*u, r*(1+v) - by
                # Hai cung lùi ngược dấu có cùng bán kính. Khử góc giao
                # bằng sin² + cos² = 1, lấy nghiệm ngắn trước khi đi quá ô.
                det = 4*r*r - (p*u + q*v)**2
                if det <= 0:
                    continue
                tail = p*v - q*u - math.sqrt(det)
                turn = math.atan2(p - tail*v, q + tail*u)
                if tail < params.min_leg_m + .015 or not max(0., j) < turn < math.pi/2:
                    continue
                parts = [(-r*turn, side/r), (-r*(turn-j), -side/r),
                         (-tail, 0.), (forward, side/radius)]
                yield (max(0., tail - cfg.length), sum(abs(d) for d, _ in parts)), parts


@controlled_plan(.6)
def plan_parallel_correction(start, goal, cfg, obstacles, bounds, params):
    """Thử tiến chỉnh khi đích tự do cần cung chữ S gắt hơn xe đã đo."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    if (x >= 0 or abs(y) < cfg.width or abs(yaw) > math.radians(10) or params.min_leg_m <= 0
            or not .65 <= params.steering_gain < 1.):
        return PlanResult("NO_PATH", "Không phải đích song song cần tiến chỉnh")
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=.01)
    def order(candidate):
        score, parts = candidate
        if params.preview is None:
            return score
        # Ưu tiên trả thẳng đủ sớm để hết khoảng dự phòng sau bù
        # trước khi vào sát hộp sau. Mọi phương án vẫn kiểm hành lang.
        limit = params.preview.limits
        ctl = params.preview.throttle
        runout = ctl.overspeed*ctl.boost_guard_s(limit.latency_s, ctl.BOOST_VALIDITY_S)
        runout += limit.corner_lookahead_m
        return (-parts[-2][0] < runout, parts[-1][0], abs(-parts[-2][0] - runout), score)
    for _, parts in sorted(_parallel_corrections(x, y, yaw, cfg, params), key=order):
        path = _connect(start, goal, cfg, obstacles, bounds, parts, fast_check=fast)
        if path is not None and path.n_cusps == 1 and all(
                path.points[b].s - path.points[a].s > params.min_leg_m + .01 for a, b in path.segments):
            path.reverse_corner_reserve_m = params.min_leg_m
            if params.preview is not None and params.preview.first_conflict(path):
                continue
            return PlanResult("OK", "Lùi vào ô song song rồi tiến chỉnh", path)
    return PlanResult("NO_PATH", "Thiếu chỗ để trả lái trước khi tiến chỉnh")


def _parking_candidates(start, goal, cfg, params, straight=0.):
    """Nối tới đầu đoạn trả thẳng, rồi đi nốt đúng hướng tới đích ban đầu."""
    entry = params.entry_direction
    target = goal
    if straight:
        x, y = goal.to_world(-entry * straight, 0.)
        target = type(goal)(x, y, goal.yaw)
    for ratio in (.86, .90, .94):
        curvature = math.tan(cfg.max_steer * ratio) / cfg.wheelbase
        turns = {"L": curvature, "S": 0., "R": -curvature}
        for path in rs.candidate_paths(start, target, curvature):
            checkpoint()
            arcs = [(length / curvature, turns[turn]) for length, turn in zip(path.lengths, path.ctypes)
                    if abs(length / curvature) >= 1e-8]
            if not arcs or (entry is not None and entry * arcs[-1][0] <= 0):
                continue
            if straight:
                arcs.append((entry * straight, 0.))
            legs = [sum(abs(distance) for distance, _ in leg)
                    for _, leg in groupby(arcs, key=lambda arc: arc[0] > 0)]
            if min(legs) > params.min_leg_m:
                yield sum(legs), arcs


def extend_short_legs(path, cfg, obstacles, bounds, min_leg, *, margin=0.):
    """Dời điểm đổi chiều trên tiếp tuyến, giữ nguyên từng cung và tư thế đích."""
    points = path.points
    spans = [points[b].s - points[a].s for a, b in path.segments]
    if len(spans) < 2 or min(spans) > min_leg:
        return None
    raw = []
    extra = 0.
    for i, (a, b) in enumerate(path.segments):
        checkpoint()
        raw.extend((p.pose, p.direction, p.steer) for p in points[a:b+1])
        if i == len(spans)-1:
            break
        here = spans[i] + extra
        extra = 0.
        # Đi thẳng thêm rồi quay lại đúng tiếp điểm ban đầu. Một phần
        # nối dùng được cho cả hai chặng, không làm tăng số lần đổi chiều.
        tip = points[b]
        if tip.direction != -points[path.segments[i+1][0]].direction:
            return None
        # Cả điểm đổi chiều sau khi đã bù đủ quãng cũng cần tiếp
        # tuyến nếu hai cung đổi dấu lái ngay tại chỗ dừng.
        needed = max(0., min_leg + .01 - min(here, spans[i+1]))
        next_steer = points[path.segments[i+1][0]].steer
        if not needed and tip.steer*next_steer >= 0:
            continue
        distances = (max(cfg.width/2, needed), max(cfg.width/4, needed), needed)
        for distance in dict.fromkeys(distances):
            if distance <= 0.:
                continue
            end = type(tip.pose)(*tip.pose.to_world(tip.direction*distance, 0.), tip.pose.yaw)
            sweep = check_motion(cfg, tip.pose, end, obstacles, bounds, margin=margin)
            if sweep.ok and sweep.min_clearance >= .03:
                extra = distance
                break
        if not extra:
            if here <= min_leg:
                return None
            continue
        n = math.ceil(extra/.012)
        extension = [type(tip.pose)(*tip.pose.to_world(tip.direction*extra*j/n, 0.), tip.pose.yaw)
                     for j in range(1, n+1)]
        raw.extend((pose, tip.direction, 0.) for pose in extension)
        raw.extend((pose, -tip.direction, 0.) for pose in reversed(extension))
    if spans[-1]+extra <= min_leg:
        return None
    result = build_trajectory(raw, path.goal, cfg, .10, .07, bend_reserve_m=min_leg)
    if result.n_cusps != path.n_cusps or any(
            result.points[b].s-result.points[a].s <= min_leg for a, b in result.segments):
        return None
    result.reverse_corner_reserve_m = min_leg
    result.rolling_turns = True
    result.source_id = path.source_id
    return result


def _rolling_reversals(start, goal, cfg, params):
    """Nối hai tư thế gần ngược hướng, có đoạn thẳng ở mỗi lần đổi chiều."""
    # Khi đổi số, đi thêm trên tiếp tuyến rồi trở về cùng điểm trước
    # khi bẻ lái. Hai đoạn triệt tiêu nhau về hình học, nhưng cả hai
    # vẫn phải qua kiểm vùng quét, kể cả phần mũi xe vươn ra ngoài.
    tangent = .065
    angles = sorted({min(math.radians(step), cfg.max_steer) for step in range(11, 17)})
    for sign in (-1, 1):
        for length in (tangent, cfg.width/2, .75*cfg.width, cfg.width):
            lead = sign*length
            origin = type(start)(*start.to_world(lead, 0.), start.yaw)
            # Xét cả giới hạn thực giữa hai nấc độ nguyên. Làm tròn lên
            # vượt khả năng lái, còn làm tròn xuống có thể mất đường.
            for angle in angles:
                checkpoint()
                degrees = math.degrees(angle)
                k = math.tan(angle)/cfg.wheelbase
                turns = {"L": k, "S": 0., "R": -k}
                for extra in (.025, .075, .125):
                    tail = params.entry_direction*(params.min_leg_m+extra)
                    end = type(goal)(*goal.to_world(-tail, 0.), goal.yaw)
                    for route in rs.candidate_paths(origin, end, k):
                        arcs = [(d/k, turns[t]) for d, t in zip(route.lengths, route.ctypes)
                                if abs(d/k) > 1e-6]
                        if not arcs or arcs[0][0]*lead <= 0 or arcs[-1][0]*tail <= 0:
                            continue
                        parts = [(lead, 0.)]
                        for distance, curvature in arcs:
                            if distance*parts[-1][0] < 0:
                                extension = math.copysign(tangent, parts[-1][0])
                                parts.extend(((extension, 0.), (-extension, 0.)))
                            parts.append((distance, curvature))
                        parts.append((tail, 0.))
                        legs = [sum(abs(d) for d, _ in group)
                                for _, group in groupby(parts, key=lambda p: p[0] > 0)]
                        if min(legs) <= params.min_leg_m+.01:
                            continue
                        if params.max_cusps is not None and len(legs)-1 > params.max_cusps:
                            continue
                        yield (max(0, degrees-13), len(legs), sum(legs)+.04*degrees), parts


@controlled_plan(.8)
def plan_rolling_reversal(start, goal, cfg, obstacles, bounds, params):
    """Giữ hướng vào ô đã chọn, tìm chỗ trả lái trước khi quay đầu."""
    if params.entry_direction not in (-1, 1) or params.min_leg_m <= 0:
        return PlanResult("NO_PATH", "Chưa có chiều vào ô hoặc quãng dự phòng")
    result = _checked_entry(start, goal, cfg, obstacles, bounds, params,
                            _rolling_reversals(start, goal, cfg, params), clearance=.03)
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = True
    return result


def _opposed_pair(dx, dy, yaw, wheelbase, limit, *, ratio=1.):
    """Nối hai cung ngược dấu, với ratio là bán kính cung sau chia cho cung đầu."""
    if abs(dy) < 1e-9 and abs(yaw) < 1e-9:
        yield [(dx, 0.)]
        return
    s, c = math.sin(yaw), math.cos(yaw)
    square = dx*dx + dy*dy
    if square < 1e-10:
        return
    # Với độ cong k và -k/ratio, khử góc tiếp tuyến chung bằng
    # sin² + cos² = 1. Hai nghiệm đều phải thỏa giới hạn của cả hai cung.
    d = dy*(1+ratio*c) - dx*ratio*s
    root = math.sqrt(d*d + 2*ratio*square*(1-c))
    for k in ((d+root)/square, (d-root)/square):
        if abs(k) < 1e-8 or math.atan(max(abs(k), abs(k/ratio))*wheelbase) > limit:
            continue
        turn = math.atan2(dx*k+ratio*s, 1+ratio*c-dy*k)
        first, second = turn/k, ratio*(turn-yaw)/k
        if min(dx*first, dx*second) >= -1e-10:
            yield [(first, k), (second, -k/ratio)]


def _offset_entry(start, goal, cfg, params):
    """Dời điểm đổi phía lái để tránh vật nằm lệch một bên miệng ô C1."""
    direction = params.entry_direction
    x, y = start.to_body(goal.x, goal.y)
    heading = start.heading_error_to(goal)
    if direction is None or x*direction <= 0:
        return
    step = cfg.width/4
    takeoff = direction*cfg.width/2
    limit = min(cfg.max_steer, math.radians(16))
    for n in range(1+math.ceil(3*cfg.length/step)):
        checkpoint()
        if n and params.max_cusps == 0:
            break
        lead = -direction*(params.min_leg_m+.06+(n-1)*step) if n else 0.
        for ratio in (.3, .4, .5, .75, 1.5, 2., 2.5):
            for tail in (direction*cfg.width/2, 0.):
                u = x - lead - takeoff - tail*math.cos(heading)
                v = y - tail*math.sin(heading)
                for pair in _opposed_pair(u, v, heading, cfg.wheelbase, limit, ratio=ratio):
                    if any(d*direction <= 0 for d, _ in pair):
                        continue
                    parts = [(lead, 0.), (takeoff, 0.), *pair, (tail, 0.)]
                    peak = math.degrees(math.atan(cfg.wheelbase*max(abs(k) for _, k in pair)))
                    yield (sum(abs(d) for d, _ in parts)+cfg.width*max(0., peak-13.), not tail), parts


@controlled_plan(.8)
def plan_offset_entry(start, goal, cfg, obstacles, bounds, params):
    """Giữ chính xác ô đỗ, chiều vào và khoảng hở khi hai cung đều bị vướng."""
    result = _checked_entry(start, goal, cfg, obstacles, bounds, params,
                            _offset_entry(start, goal, cfg, params), clearance=cfg.width/4)
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = True
    return result


@dataclass(frozen=True)
class SetupParams:
    min_leg_m: float
    preview: C1Preview
    time_limit: float = .8
    tolerance_xy: float = 0.


# Tên đã dùng cho bộ nối song song trong các bài đối chứng trước.
ParallelSetupParams = SetupParams


def _parallel_setups(start, goal, cfg, params):
    """Lùi chữ S trên tiếp tuyến dài, tiến một cung ngắn để trả thân xe."""
    x, y = start.to_body(goal.x, goal.y)
    if x >= 0 or abs(y) < cfg.width or abs(start.heading_error_to(goal)) > math.radians(8):
        return
    preview = params.preview
    ctl = preview.throttle
    limits = preview.limits
    # Đủ đoạn thẳng cho phần dự phòng sau bù tải và vùng nhìn trước.
    runout = ctl.overspeed * ctl.boost_guard_s(limits.latency_s, ctl.BOOST_VALIDITY_S)
    runout += limits.corner_lookahead_m
    step = cfg.width / 4
    reserve = params.min_leg_m + .015
    limit = min(cfg.max_steer, math.radians(13.))
    for extra in (step, 2*step, 0.):
        tail = runout + extra
        for approach in (0., reserve, reserve + step, reserve + 2*step, reserve + 3*step):
            checkpoint()
            # Giải ngược từ tư thế đích. Thử một lần đổi chiều trước
            # khi cần tiến lấy chỗ, luôn giữ hai cung trong bán kính xe.
            for correction in (reserve, reserve + step/2):
                for degrees in (12., 10., 8., 6.):
                    steer = math.copysign(min(limit, math.radians(degrees)), y)
                    cusp = integrate_bicycle(goal, -correction, steer, 1., cfg.wheelbase)
                    bend = integrate_bicycle(cusp, tail, 0., 1., cfg.wheelbase)
                    dx, dy = start.to_body(bend.x, bend.y)
                    yaw = start.heading_error_to(bend)
                    # Xe dừng giữa cung đã xoay thân. Ép lùi thẳng thêm
                    # nửa bề rộng xe có thể làm mất tiếp tuyến còn lại.
                    # Không rút ngắn đoạn hãm hay khoảng dành cho đổi chiều.
                    launches = (2*step,) if approach else (2*step, step/2, 0., step)
                    for launch in launches:
                        for ratio in (1., 1.25, .8):
                            for pair in _opposed_pair(dx-approach+launch, dy, yaw,
                                                       cfg.wheelbase, limit, ratio=ratio):
                                if all(d < 0 for d, _ in pair):
                                    yield [(approach, 0.), (-launch, 0.), *pair, (-tail, 0.),
                                           (correction, math.tan(steer)/cfg.wheelbase)]


@controlled_plan(.8)
def plan_parallel_setup(start, goal, cfg, obstacles, bounds, params):
    """Thử thêm phương án khi chữ S ngắn khiến C1 chặn trước điểm đổi chiều."""
    clearance = params.preview.limits.margin_m
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=clearance/math.sqrt(2))
    target = check_pose(cfg, goal, obstacles, bounds)
    if not target.ok:
        return PlanResult("NO_PATH", "Vị trí đích không trống")
    finishes = [goal]
    if target.min_clearance < clearance and params.tolerance_xy > 0.:
        # Mép vùng khuất của lưới có thể nằm sát một góc xe. Chỉ xét
        # điểm dừng lệch tối đa 1 cm trong dung sai, giữ hướng và luôn
        # chấm theo đích gốc. Vùng chưa quét vẫn được coi là vật cản.
        delta = min(.01, params.tolerance_xy / 5)
        # Khi góc xe sát góc ô lưới, dịch chéo có thể đủ khoảng
        # trống dù từng dịch chuyển riêng theo x hoặc y đều thiếu.
        diag = delta / math.sqrt(2.)
        for dx, dy in ((0., delta), (0., -delta), (-delta, 0.), (delta, 0.),
                       (-diag, diag), (-diag, -diag), (diag, diag), (diag, -diag)):
            finishes.append(type(goal)(*goal.to_world(dx, dy), goal.yaw))
    for finish in finishes:
        if check_pose(cfg, finish, obstacles, bounds).min_clearance < clearance:
            continue
        for parts in _parallel_setups(start, finish, cfg, params):
            path = _checked_setup(start, goal, finish, cfg, obstacles, bounds, fast, parts, params)
            if path is not None:
                return PlanResult("OK", "Trả lái trước khi tiến chỉnh vào ô song song", path)
    return PlanResult("NO_PATH", "Chưa đủ khoảng trả lái khi lùi vào ô song song")


def _checked_setup(start, goal, finish, cfg, obstacles, bounds, fast, parts, params):
    """Chấm theo đích gốc kể cả khi thử một điểm dừng trong dung sai."""
    checkpoint()
    clearance = params.preview.limits.margin_m
    if not _turning_points_clear(finish, parts, cfg, obstacles, bounds, fast, clearance):
        return None
    path = _connect(start, finish, cfg, obstacles, bounds, parts, fast_check=fast,
                    clearance=clearance, bend_reserve_m=params.min_leg_m)
    if path is None or any(path.points[b].s-path.points[a].s <= params.min_leg_m
                           for a, b in path.segments):
        return None
    path.goal = goal
    path.reverse_corner_reserve_m = params.min_leg_m
    path.rolling_turns = True
    return path if params.preview.first_conflict(path) is None else None


def _runout_parts(start, finish, cfg, params, fast, direction):
    """Tìm điểm đổi chiều trên một cung, nối chữ S tới đầu đoạn hãm."""
    tail = direction * params.preview.straight_runout()
    end = finish.to_world(-tail, 0.)
    step = cfg.width/4
    limit = min(cfg.max_steer, math.radians(16.))
    # Độ dài tăng dần. Hai hướng quay được xét đối xứng, độ cong
    # không vượt đáp ứng của xe. Cung lấy chỗ không quá bốn thân xe.
    for n in range(1 + int(params.min_leg_m/step), 1 + int(4*cfg.length/step)):
        checkpoint()
        lead = -direction*n*step
        for j in range(17):
            k = (1 if j%2 else -1) * ((j+1)//2) / (8*cfg.min_turn_radius)
            pivot = integrate_bicycle(start, lead, math.atan(cfg.wheelbase*k), 1., cfg.wheelbase)
            if not fast.pose_obj_ok(pivot):
                continue
            u, v = pivot.to_body(*end)
            if direction*u <= 0:
                continue
            yaw = pivot.heading_error_to(finish)
            for ratio in (1., .75, 1.25, .5, 2.):
                for pair in _opposed_pair(u, v, yaw, cfg.wheelbase, limit, ratio=ratio):
                    if len(pair)==2 and all(direction*d >= cfg.width/2 for d, _ in pair):
                        yield [(lead, k), *pair, (tail, 0.)]


@controlled_plan(.8)
def plan_straight_runout(start, goal, cfg, obstacles, bounds, params):
    """Ưu tiên trả lái sớm khi không thể bù tải sát vật ở cuối ô."""
    preview = params.preview
    clearance = preview.limits.margin_m
    target = check_pose(cfg, goal, obstacles, bounds)
    if not target.ok:
        return PlanResult("NO_PATH", "Đích chưa trống")
    x, _ = start.to_body(goal.x, goal.y)
    direction = 1 if x > 0 else -1
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=clearance/math.sqrt(2))
    delta = min(.01, params.tolerance_xy/5)
    if target.min_clearance + delta < clearance:
        return PlanResult("NO_PATH", "Không đủ khoảng hở ở đích")
    finishes = [goal]
    if delta > 0:
        # Sau đích đúng tâm, ưu tiên giữ nguyên khoảng dọc. Dịch
        # ngang giúp tránh góc hộp ở sườn và ít thay đổi điểm hãm.
        for i in sorted(range(12), key=lambda j: abs(j%6-3)):
            angle = i*math.pi/6
            xy = goal.to_world(delta*math.cos(angle), delta*math.sin(angle))
            finishes.append(type(goal)(*xy, goal.yaw))
    for finish in finishes:
        checkpoint()
        if (not preview.straight_finish_clear(finish, direction)
                or check_pose(cfg, finish, obstacles, bounds).min_clearance < clearance):
            continue
        for parts in _runout_parts(start, finish, cfg, params, fast, direction):
            path = _checked_setup(start, goal, finish, cfg, obstacles, bounds, fast, parts, params)
            if path is not None:
                # Chừa phần lệch giữa điểm dừng dự kiến và đích gốc.
                # Bộ bám chỉ dùng giới hạn này để nhả ga sớm hơn.
                path.terminal_brake = TerminalBrake(preview.throttle.coast_decel,
                                                    params.tolerance_xy - finish.distance_to(goal))
                return PlanResult("OK", "Đổi chiều và trả thẳng trước vùng hãm", path)
    return PlanResult("NO_PATH", "Chưa đủ chỗ trả lái trước vùng hãm")


def _shift_candidates(x, y, yaw, cfg, reserve, *, legs, takeoff, runout):
    """Chia dịch ngang cho nhiều chặng khi một chữ S sẽ phải bẻ hết lái."""
    # Với góc nhỏ, độ dịch ngang của hai cung tỉ lệ với bình phương
    # khoảng dọc. Giảm phần giao cho chặng lùi để chừa chỗ trả thẳng.
    step = cfg.width / 4
    room = reserve + .06
    reach = max(2*cfg.length, room+cfg.width)
    stop = math.ceil(reach / step)
    start = math.ceil(room / step)
    for i in range(start, stop+1):
        checkpoint()
        # Giới hạn chiều dài cả chặng cuối, không ép riêng phần vượt
        # qua điểm xuất phát cũng phải dài bằng quãng hãm.
        for j in range(stop+1):
            for sign in (1, -1):
                # Các điểm đổi chiều nằm trên hai đường song song vuông
                # góc trục dọc. Dịch dần tới đích sau mỗi cặp cung.
                stops = [sign*i*step if n % 2 == 0 else -sign*j*step for n in range(legs-1)]
                spans = [b-a for a, b in zip([0., *stops], [*stops, x])]
                if spans[-1] * spans[-2] >= 0. or abs(spans[-1]) < room:
                    continue
                lengths = [dx-takeoff-runout if dx > 0 else dx+room for dx in spans]
                if any(d * span <= 0. for d, span in zip(lengths, spans)):
                    continue
                weights = [dx*dx*(1. if dx > 0 else .65) for dx in lengths]
                total = sum(weights)
                parts = []
                peak = 0.
                for n, (dx, weight) in enumerate(zip(lengths, weights)):
                    angle = yaw if n == legs-1 else 0.
                    tail = -room if spans[n] < 0 else runout
                    lead = takeoff if dx > 0 else 0.
                    u = spans[n] - lead - tail*math.cos(angle)
                    v = y*weight/total - tail*math.sin(angle)
                    limit = min(cfg.max_steer, math.radians(16. if dx > 0 else 11.))
                    pair = next(_opposed_pair(u, v, angle, cfg.wheelbase, limit), None)
                    if pair is None:
                        break
                    if lead:
                        parts.append((lead, 0.))
                    parts.extend(pair)
                    peak = max(peak, math.atan(abs(pair[0][1])*cfg.wheelbase)/limit)
                    if tail:
                        parts.append((tail, 0.))
                else:
                    yield (peak, sum(abs(d) for d, _ in parts)), parts


@controlled_plan(.6)
def plan_shift(start, goal, cfg, obstacles, bounds, params):
    """Chọn ít lần đổi chiều nhất với chỗ lấy đà và trả thẳng trước khi hãm."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    if (params.min_leg_m <= 0 or abs(yaw) > math.radians(8) or abs(y) < cfg.width
            or (params.max_cusps is not None and params.max_cusps < 2)):
        return PlanResult("NO_PATH", "Không phù hợp dịch ngang nhiều chặng")
    clearance = cfg.width/2 + .01
    # Mở rộng hình chữ nhật để loại sớm. Khoảng cách thật đến cả
    # bốn góc và vùng giữa hai mẫu vẫn được kiểm riêng trong _connect.
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=clearance/math.sqrt(2))
    max_legs = 6 if params.max_cusps is None else min(6, params.max_cusps+1)
    # Khoảng đầu cho servo vào lái sau khi xe đã lăn. Khoảng cuối
    # giúp bánh trả thẳng trước khi ga giảm ở điểm đổi chiều.
    options = [(n, .065, .11) for n in range(3, max_legs+1)]
    options.extend(((3, .05, 0.), (3, 0., 0.)))
    candidates = ((n, parts) for n, lead, tail in options
                  for _, parts in sorted(_shift_candidates(x, y, yaw, cfg, params.min_leg_m,
                                                          legs=n, takeoff=lead, runout=tail)))
    for n, parts in candidates:
        checkpoint()
        # Loại sớm ứng viên chạm tường tại các đầu cung. Các điểm
        # giữa vẫn phải qua kiểm vùng quét của _connect.
        pose = start
        for distance, k in parts:
            pose = integrate_bicycle(pose, distance, math.atan(cfg.wheelbase*k), 1., cfg.wheelbase)
            if not fast.pose_obj_ok(pose):
                break
        else:
            path = _connect(start, goal, cfg, obstacles, bounds, parts, fast_check=fast, clearance=clearance)
            if path is not None and path.n_cusps == n-1:
                path.reverse_corner_reserve_m = params.min_leg_m
                return PlanResult("OK", f"Dịch ngang qua {n} chặng", path)
    return PlanResult("NO_PATH", "Không đủ khoảng hở để chia cung")


@dataclass(frozen=True)
class FinishParams:
    tolerance_xy: float
    tolerance_yaw: float
    reserve: float
    time_limit: float = .4
    allow_setup: bool = False


@controlled_plan(.4)
def plan_short_finish(start, goal, cfg, obstacles, bounds, params):
    """Thử chỉnh nốt bằng một chặng ngắn, ưu tiên giữ chính xác đích."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    # Tính độ cong trên phần còn lại sau đoạn lấy đà, không giả định
    # xe đánh hết lái ngay khi còn đứng yên.
    lead = math.copysign(cfg.width/2, x)
    run = x - lead
    if (abs(x) > cfg.length + cfg.width or abs(yaw) > math.radians(15)
            or not check_pose(cfg, goal, obstacles, bounds).ok):
        return PlanResult("NO_PATH", "Không cần chỉnh chặng ngắn")
    if (params.allow_setup and -params.reserve <= x < -params.tolerance_xy
            and abs(y) <= cfg.width / 2):
        # Không cố khởi hành trong vùng hãm. Chỉ với đích tự do, ưu tiên
        # lấy chỗ ở phía trước rồi lùi về đúng đích, tránh lùi quá ô.
        advance = params.reserve + cfg.width/8
        limit = min(cfg.max_steer, math.radians(8.))
        for pair in _opposed_pair(x-advance-lead, y, yaw, cfg.wheelbase, limit):
            if any(d > -cfg.width/2 for d, _ in pair):
                continue
            parts = [(advance, 0.), (lead, 0.), *pair]
            path = _connect(start, goal, cfg, obstacles, bounds, parts, clearance=cfg.width/4,
                            bend_reserve_m=params.reserve)
            if path is not None:
                path.rolling_turns = True
                path.reverse_corner_reserve_m = params.reserve
                return PlanResult("OK", "Tiến lấy chỗ rồi lùi chỉnh vào đích gần", path)
    if abs(x) <= params.reserve or abs(run) < 1e-6:
        return PlanResult("NO_PATH", "Thiếu khoảng khởi hành cho chặng ngắn")
    # Hai cung nhẹ cùng chiều xe có thể nối chính xác tư thế đích
    # mà không cần tiến thêm trước khi lùi. Chừa đủ chỗ cho servo
    # chuyển từ góc thứ nhất sang góc thứ hai, không đổi số.
    if x < 0 and abs(y) > 1e-6:
        limit = min(cfg.max_steer, math.radians(8))
        for ratio in (1., 1.5, 2.):
            for parts in _opposed_pair(x, y, yaw, cfg.wheelbase, limit, ratio=ratio):
                if (len(parts) != 2 or min(-d for d, _ in parts) < cfg.width/2
                        or sum(-d for d, _ in parts) > cfg.length + cfg.width):
                    continue
                path = _connect(start, goal, cfg, obstacles, bounds, parts, clearance=cfg.width/4,
                                bend_reserve_m=params.reserve)
                if path is not None:
                    path.rolling_turns = True
                    path.reverse_corner_reserve_m = params.reserve
                    return PlanResult("OK", "Lùi chỉnh hướng bằng hai cung nhẹ", path)
    if abs(_opposed_curvature(run, y, yaw)) <= 1/cfg.min_turn_radius:
        return PlanResult("NO_PATH", "Không cần chỉnh chặng ngắn")
    # Giữ đích gốc để chấm cả sai số ngang còn lại. Chỉ dùng một
    # phần dung sai, dành phần còn lại cho trôi dọc khi ngắt ga.
    for delta in (0., params.tolerance_yaw/4, params.tolerance_yaw/2):
        turn = yaw + math.copysign(delta, x*(y-run*math.tan(yaw/2)))
        # Bẻ sớm và trả thẳng nếu phần còn lại lệch nhiều về một bên.
        # Không dịch đích để che phần sai số khi báo cáo.
        for tail in (0., lead, math.copysign(params.reserve, x)):
            bend = run - tail*math.cos(turn)
            if bend*x <= 0.:
                continue
            k = math.sin(turn)/bend
            # Chỉ nhận cung chịu tải khi có thể trả thẳng trước khi
            # hết quãng bù. Tránh lặp lại cú khựng ngay trong vùng hãm.
            limit = math.radians(13 if abs(tail) >= params.reserve else 8)
            if abs(math.atan(cfg.wheelbase*k)) > min(cfg.max_steer, limit):
                continue
            shift = bend*math.tan(turn/2) + tail*math.sin(turn)
            finish = type(goal)(*start.to_world(x, shift), wrap_angle(start.yaw+turn))
            if finish.distance_to(goal) > params.tolerance_xy/2:
                continue
            parts = [(lead, 0.), (turn/k if k else bend, k), (tail, 0.)]
            path = _connect(start, finish, cfg, obstacles, bounds, parts, clearance=cfg.width/4,
                            bend_reserve_m=params.reserve)
            if path is not None:
                path.goal = goal
                if tail:
                    path.rolling_turns = True
                    path.reverse_corner_reserve_m = params.reserve
                return PlanResult("OK", "Chỉnh nhẹ trong dung sai của đích ban đầu", path)
    return PlanResult("NO_PATH", "Chặng chỉnh nhẹ không đủ chính xác")


def _tangent_bends(start, goal, cfg, params, *, setup=False):
    """Nối hai tiếp tuyến bằng một cung tròn, giữ đúng đích của trục sau."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    angle = abs(yaw)
    # Với đích ngang hông, chiều vào ô do hướng thân xe đích quyết định.
    direction = 1 if y*yaw > 0 else -1
    if (not 0. < angle <= TANGENT_LIMIT or not y or direction*x < -1e-9
            or params.entry_direction not in (None, direction)):
        return
    # Đo hai đoạn từ giao điểm các tiếp tuyến. Phần mỗi đoạn bị cung
    # chiếm là R*tan(góc/2). Tính cả đoạn lấy đà và chỗ hãm trước
    # khi chọn bán kính, tránh phải lùi qua đích rồi tiến chỉnh lại.
    leg_out = abs(y)/math.sin(angle)
    leg_in = direction*x - leg_out*math.cos(angle)
    tangent = math.tan(angle/2)
    min_radius = max(cfg.min_turn_radius, cfg.wheelbase/math.tan(math.radians(16)))
    if setup:
        # Khi điểm đầu cung nằm sau vị trí xuất phát, đi ngược chiều
        # vào ô vừa đủ để lấy chỗ. Sau đổi chiều, giữ bánh thẳng trong
        # đoạn lấy đà rồi vào một cung duy nhất và trả thẳng tới đích.
        if params.max_cusps == 0 or leg_in >= min_radius*tangent:
            return
        max_radius = (leg_out - params.min_leg_m)/tangent
    else:
        launch = cfg.width/2
        # 08:57:30, lùi trực tiếp với bánh bẻ sẵn bị khựng. Nếu không
        # đủ nửa bề rộng xe, giữ hết đoạn thẳng khả dụng trước cung thay
        # vì bỏ hẳn lấy đà. Vẫn chừa nguyên đoạn hãm ở cuối.
        available = leg_in - min_radius*tangent
        if direction < 0 and cfg.width/4 <= available < launch:
            launch = available
        max_radius = min(leg_in - launch, leg_out - params.min_leg_m)/tangent
    if max_radius < min_radius - 1e-9:
        return
    weights = [0.,] if max_radius-min_radius < 1e-9 else [1., .75, .5, .25, 0.]
    for weight in weights:
        checkpoint()
        radius = min_radius + weight*(max_radius-min_radius)
        lead = leg_in - radius*tangent
        tail = leg_out - radius*tangent
        bend = (direction*angle*radius, math.copysign(1./radius, direction*yaw))
        if setup:
            launch = max(cfg.width/2, params.min_leg_m + cfg.width/8 + lead)
            distance = launch - lead
            # Hai hướng gần song song có giao điểm rất xa. Để các
            # phương án chữ S xử lý thay vì vòng ra xa hơn cả đích.
            if distance > math.hypot(x, y):
                continue
            parts = [(-direction*distance, 0.), (direction*launch, 0.), bend, (direction*tail, 0.)]
            yield sum(abs(d) for d, _ in parts), parts
        else:
            yield -radius, [(direction*lead, 0.), bend, (direction*tail, 0.)]


@controlled_plan(.5)
def plan_single_bend(start, goal, cfg, obstacles, bounds, params):
    """Nối đúng đích bằng một cung, có thể kèm một đoạn thẳng ở đầu hoặc cuối."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    direction = 1 if x > 0 else -1
    if (not math.radians(1) < abs(yaw) <= TANGENT_LIMIT or x*y*yaw <= 0
            or params.entry_direction not in (None, direction)):
        return PlanResult("NO_PATH", "Không cùng hướng với cung đơn")
    # Hai tiếp tuyến của một cung dài bằng nhau. Phần dư chỉ nằm
    # ở một đầu, không cần đoạn trả lái ngắn chen giữa hai lần vào cua.
    difference = x - y / math.tan(yaw/2)
    lead, tail = (difference, 0.) if difference*direction >= 0 else (0., -difference)
    span = x - lead - tail*math.cos(yaw)
    if span*direction <= 1e-6:
        return PlanResult("NO_PATH", "Tiếp tuyến vượt quá đích")
    k = math.sin(yaw)/span
    if abs(k) > 1/cfg.min_turn_radius + 1e-9:
        return PlanResult("NO_PATH", "Cung đơn vượt độ cong của xe")
    k = math.copysign(min(abs(k), 1/cfg.min_turn_radius), k)
    parts = [(lead, 0.), (yaw/k, k), (tail, 0.)]
    result = _checked_entry(start, goal, cfg, obstacles, bounds, params,
                            [(0., parts)], clearance=cfg.width/4)
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = True
    return result


@controlled_plan(.5)
def plan_tangent_bend(start, goal, cfg, obstacles, bounds, params):
    """Một lần vào cua, không đổi chiều, kiểm cả hai đầu nhô và vùng trả lái."""
    result = _checked_entry(start, goal, cfg, obstacles, bounds, params,
                            _tangent_bends(start, goal, cfg, params), clearance=cfg.width/4)
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = True
    return result


@controlled_plan(.5)
def plan_bend_with_setup(start, goal, cfg, obstacles, bounds, params):
    """Tịnh tiến điểm đổi chiều để một cung có đủ tiếp tuyến ở cả hai đầu."""
    candidates = _tangent_bends(start, goal, cfg, params, setup=True)
    result = _checked_entry(start, goal, cfg, obstacles, bounds, params, candidates,
                            clearance=cfg.width/4)
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = True
    return result


def _rolling_connections(start, goal, cfg, reserve, *, max_cusps=None, takeoff=0.):
    """Lấy chỗ dọc trục xe rồi nối hai cung đối nhau tới đúng hướng đích."""
    from autopark.control.lidar_throttle import LidarThrottle
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    s, c = math.sin(yaw), math.cos(yaw)
    # Dành chỗ trả lái và giảm ga sau cung. Khoảng lùi lấy đà tính
    # theo bề rộng xe, không phụ thuộc tên bài hoặc vị trí hai hộp.
    room = reserve + .06
    step = cfg.width / 4
    for direction in (1, -1):
        if direction*x <= 0:
            continue
        # Sau đổi chiều cũng phải khởi hành lại. Trừ phần lấy đà khỏi
        # hình chiếu dọc trước khi giải hai cung để giữ nguyên đích.
        launch = direction*takeoff
        for i in range(1 + math.ceil(3*cfg.length/step)):
            checkpoint()
            lead = -direction * (room + (i-1)*step) if i else 0.
            if max_cusps is not None and int(bool(lead)) > max_cusps:
                break
            # Khi không đủ chỗ lùi lấy đà, thử dùng phần trống ở đầu
            # kia của ô. Đoạn trả thẳng và đoạn lùi chỉnh đều được
            # kiểm vùng quét, như hai cung chính.
            returns = (-step*j for j in range(1+math.ceil(2*cfg.length/step)))
            for tail in (room, cfg.length, 2*reserve, *returns):
                if max_cusps is not None and int(bool(lead)) + int(tail <= 0) > max_cusps:
                    continue
                u, v = x-lead-launch-direction*tail*c, y-direction*tail*s
                square = u*u + v*v
                if square < reserve**2:
                    continue
                # Hai nghiệm độ cong cho cùng tư thế. Loại cung chạy
                # ngược chiều hoặc cần hết lái, giữ phần dư để bộ bám sửa.
                limit = min(cfg.max_steer, math.radians(16))
                for pair in _opposed_pair(u, v, yaw, cfg.wheelbase, limit):
                    if any(direction*distance < -1e-8 for distance, _ in pair):
                        continue
                    steer = math.atan(abs(pair[0][1])*cfg.wheelbase)
                    parts = [(lead, 0.), (launch, 0.), *pair]
                    if tail > 0:
                        parts.append((direction*tail, 0.))
                    else:
                        parts.extend([(direction*room, 0.), (direction*(tail-room), 0.)])
                    # Trên đường lùi chữ S, ưu tiên cung rộng có bù tải
                    # khi còn chỗ lấy đà. Nếu bị chặn vẫn xét các bán kính khác.
                    narrow = direction < 0 and not LidarThrottle.wide_nominal(steer)
                    length = sum(abs(dist) for dist, _ in parts)
                    # Chừa góc để bộ bám hiệu chỉnh khi có thể mở cung
                    # bằng một đoạn lấy chỗ ngắn, tránh đi vòng quá xa.
                    cost = length + (cfg.width * max(0., math.degrees(steer)-13.) if launch else 0.)
                    yield (narrow, cost), parts


def _curved_setup_connections(start, goal, cfg, params):
    """Xoay một phần ở chặng lấy chỗ để chặng vào ô khởi hành thẳng."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    direction = params.entry_direction or (1 if x > 0 else -1)
    reserve = params.min_leg_m
    if (direction*x <= 0 or reserve <= 0 or params.max_cusps == 0
            or abs(y) < cfg.width or abs(yaw) > math.pi/2):
        return
    launch = cfg.width/2
    limit = min(cfg.max_steer, math.radians(13))
    maximum = math.tan(limit)/cfg.wheelbase
    for n in range(1, math.ceil(2*cfg.length/launch)+1):
        checkpoint()
        length = -direction*n*launch
        for fraction in (.25, -.25, .5, -.5, .75, -.75, .95, -.95, 1., -1.):
            k = fraction*maximum
            turn = length*k
            c, s = math.cos(turn), math.sin(turn)
            # Trên tiếp tuyến, đoạn trả lái và đoạn khởi hành ngược
            # chiều nhau. Trừ đúng hình chiếu trước khi giải cặp cung.
            tangent = direction*(launch-reserve)
            ox = -direction*launch + s/k + tangent*c
            oy = (1-c)/k + tangent*s
            for extension in (launch/4, .75*launch, 1.25*launch, 2*launch):
                tail = direction*(reserve+extension)
                dx = x - ox - tail*math.cos(yaw)
                dy = y - oy - tail*math.sin(yaw)
                for ratio in (1., .75, 1.5):
                    for pair in _opposed_pair(c*dx+s*dy, c*dy-s*dx, yaw-turn,
                                              cfg.wheelbase, limit, ratio=ratio):
                        if any(direction*d <= 0 for d, _ in pair):
                            continue
                        parts = [(-direction*launch, 0.), (length, k), (-direction*reserve, 0.),
                                 (direction*launch, 0.), *pair, (tail, 0.)]
                        yield sum(abs(d) for d, _ in parts), parts


@controlled_plan(.6)
def plan_rolling_connection(start, goal, cfg, obstacles, bounds, params):
    """Đích tự do có khoảng lấy đà, giữ nguyên tọa độ và hướng khi thả chuột."""
    # Cả cung lùi kéo tay cũng cần đoạn thẳng khởi hành như ô do C1 nhận ra.
    preferred = cfg.width/4
    for lead in (cfg.width/2, 0.):
        choices = list(_rolling_connections(start, goal, cfg, params.min_leg_m,
                                            max_cusps=params.max_cusps, takeoff=lead))
        if params.entry_direction is not None:
            choices = [(cost, arcs) for cost, arcs in choices if arcs[-1][0]*params.entry_direction > 0]
        result = _checked_entry(start, goal, cfg, obstacles, bounds, params, choices,
                                clearance=preferred)
        if not result.ok and lead:
            # Chỉ thử khi lấy chỗ thẳng không đủ. Kiểm cả phần mũi
            # quét ra bên ngoài, giữ nguyên góc đích và chiều vào ô.
            result = _checked_entry(start, goal, cfg, obstacles, bounds, params,
                                    _curved_setup_connections(start, goal, cfg, params),
                                    clearance=preferred)
        if not result.ok and params.entry_direction is None:
            # Khi kéo tay, chỉ quay về lề tìm kiếm cũ sau khi đã
            # xét cách xoay sớm để giữ khoảng cách tới vật cản.
            result = _checked_entry(start, goal, cfg, obstacles, bounds, params, choices)
        if result.ok:
            break
    if result.ok:
        result.trajectory.reverse_corner_reserve_m = params.min_leg_m
        result.trajectory.rolling_turns = bool(lead)
    return result


def _head_in_candidates(start, goal, cfg, reserve, *, runout=0., straighten=False):
    """Tiến xoay mũi, trả thẳng trước khi lùi chỉnh hướng, rồi tiến thẳng vào ô."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    side = math.copysign(1., yaw)
    angle, y = abs(yaw), side*y
    s, c = math.sin(angle), math.cos(angle)
    # Mở rộng bán kính trước khi hết phần bù tải. Hình chiếu của đoạn
    # cuối thay cho cùng một góc trên cung lùi, giữ đúng cả vị trí và hướng.
    soft = cfg.wheelbase / math.tan(math.radians(8))
    transition = angle if straighten else angle - runout/soft
    ds, dc = s - math.sin(transition), math.cos(transition) - c
    angles = (13, 14, 15, 16, 17) if runout else (15, 17, 19, 21, 23)
    if cfg.max_steer < math.radians(angles[0]):
        angles = (math.degrees(cfg.max_steer), 12., 11.)
    radii = [cfg.wheelbase / math.tan(min(math.radians(a), cfg.max_steer)) for a in angles
             if math.radians(a) <= cfg.max_steer + 1e-9]
    for split in range(6, 16):
        checkpoint()
        turn = angle * split / 20
        u, v = math.sin(turn), math.cos(turn)
        for rf in radii:
            for rr in radii:
                backward = rr * (transition - turn)
                if backward < reserve:
                    continue
                for straight in ([.10, .12, .16, .20] if runout else [.08, .12, .16]):
                    # Trừ hình chiếu của hai cung và đoạn trả lái. Giải hai
                    # ẩn còn lại dọc trục xe ban đầu và trục xe đích.
                    dx = runout*c if straighten else (soft-rr)*ds
                    dy = runout*s if straighten else (soft-rr)*dc
                    tail = (y - rf*(1-v) + rr*(v-c) + dy - straight*u) / s
                    lead = x - rf*u + rr*(s-u) + dx - straight*v - tail*c
                    if lead < 0 or tail < cfg.length or lead + rf*turn + straight < reserve:
                        continue
                    arcs = [(lead, 0.), (rf*turn, side/rf), (straight, 0.),
                            (-backward, -side/rr), (-runout, 0. if straighten else -side/soft), (tail, 0.)]
                    # Ưu tiên góc lái nhỏ, cùng góc thì lấy đường ngắn hơn.
                    yield (-min(rf, rr), -rf if runout else 0., sum(abs(d) for d, _ in arcs)), arcs


@controlled_plan(.8)
def plan_rolling_corner(start, goal, cfg, obstacles, bounds, params):
    """Chia góc lớn cho hai cung, đổi chiều trên tiếp tuyến thẳng, giữ đúng đích."""
    x, y = start.to_body(goal.x, goal.y)
    yaw = start.heading_error_to(goal)
    if (abs(abs(yaw)-math.pi/2) > math.radians(10) or x*y*yaw <= 0
            or params.min_leg_m <= 0 or (params.max_cusps is not None and params.max_cusps < 2)):
        return PlanResult("NO_PATH", "Không phải góc cần đổi chiều trên tiếp tuyến")
    sign = 1 if x > 0 else -1
    # Phản chiếu trục dọc để dùng chung nghiệm tiến và lùi. Đảo dấu
    # quãng đường sẽ đảo dấu góc quay, giữ nguyên độ cong và tọa độ ngang.
    mirrored = type(goal)(*start.to_world(abs(x), y), start.yaw + sign*yaw)
    reserve = params.min_leg_m
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=.012)
    candidates = _head_in_candidates(start, mirrored, cfg, reserve+.04,
                                     runout=reserve+.025, straighten=True)
    for _, parts in sorted(candidates, key=lambda item: (item[0][0], item[0][2])):
        checkpoint()
        lead, first, (straight, _), second, exit_line, finish = parts
        if lead[0] < .065:
            continue
        # Đi thêm rồi trở lại đúng đoạn thẳng đó để có đà trước cung hai.
        before = max(.075, cfg.width-straight)
        arcs = [lead, first, (straight+before, 0.), (-before, 0.), second, exit_line, finish]
        path = _connect(start, goal, cfg, obstacles, bounds,
                        [(sign*d, k) for d, k in arcs], fast_check=fast)
        if path is not None and path.n_cusps == 2:
            path.reverse_corner_reserve_m = reserve
            path.rolling_turns = True
            return PlanResult("OK", "Đổi chiều trên tiếp tuyến giữa hai cung", path)
    return PlanResult("NO_PATH", "Không đủ khoảng trống cho hai cung có đoạn thẳng")


def _turning_points_clear(goal, arcs, cfg, obstacles, bounds, fast, clearance):
    """Loại sớm đường cắt sát vật ở điểm nối cung, đi từ miệng ô trở ra."""
    pose = goal
    for distance, k in reversed(arcs):
        if abs(distance) < 1e-8:
            continue
        pose = integrate_bicycle(pose, -distance, math.atan(k*cfg.wheelbase), 1., cfg.wheelbase)
        if not fast.pose_obj_ok(pose) or check_pose(cfg, pose, obstacles, bounds).min_clearance < clearance:
            return False
    return True


def _checked_entry(start, goal, cfg, obstacles, bounds, params, candidates, *, clearance=0.):
    if clearance:
        # Mọi ứng viên đều đi qua hai đầu. Đừng dựng cả họ cung khi
        # một đầu đã thiếu khoảng hở. Chừa sai số nối vị trí và góc
        # của _connect. Kiểm vùng quét cuối vẫn dùng đủ lề yêu cầu.
        radius = math.hypot(max(cfg.rear_overhang, cfg.wheelbase+cfg.front_overhang), cfg.width/2)
        slack = 1e-5*(1.+radius)
        for endpoint in (goal, start):
            checkpoint()
            if check_pose(cfg, endpoint, obstacles, bounds).min_clearance + slack < clearance:
                return PlanResult("NO_PATH", "Không đủ khoảng hở yêu cầu ở đầu hoặc cuối đường")
    fast = FastCollisionChecker(cfg, obstacles, bounds, margin=clearance/math.sqrt(2))
    for _, arcs in sorted(candidates, key=lambda candidate: candidate[0]):
        checkpoint()
        if clearance and not _turning_points_clear(goal, arcs, cfg, obstacles, bounds, fast, clearance):
            continue
        trajectory = _connect(start, goal, cfg, obstacles, bounds, arcs, fast_check=fast,
                              clearance=clearance, bend_reserve_m=params.min_leg_m)
        if trajectory is not None:
            p = trajectory.points
            if all(p[b].s - p[a].s > params.min_leg_m for a, b in trajectory.segments):
                return PlanResult("OK", "Đường vào khe đủ chỗ bù khởi hành từng chặng", trajectory)
    return PlanResult("NO_PATH", "Chưa có cung vào khe với đủ chỗ khởi hành")


@controlled_plan(.6)
def plan_parking_arcs(start, goal, cfg, obstacles, bounds, params):
    """Thử nhiều bán kính để tìm đường vào ô có đủ chỗ khởi hành ở mỗi chặng."""
    return _checked_entry(start, goal, cfg, obstacles, bounds, params,
                          _parking_candidates(start, goal, cfg, params))


def _tangent_reverse_setups(x, y, yaw, cfg, reserve, *, correction=0.):
    """Chia góc vuông giữa tiến và lùi, có đoạn thẳng trước cả hai cung."""
    angle = abs(yaw-correction)
    sign = math.copysign(1., yaw)
    s, c = math.sin(angle), math.cos(angle)
    # Nếu trục vào ô vướng một bên, nối thêm cung nhẹ và trả thẳng
    # đúng hướng đã chọn. Tính dây cung theo hướng ở giữa hai đầu.
    half = correction/2
    scale = math.sin(half)/half if half else 1.
    tx, ty = scale*math.cos(yaw-half), scale*math.sin(yaw-half)
    if abs(ty) < .5:
        return
    runout = cfg.width/2 if correction else 0.
    x, y = x + runout*math.cos(yaw), y + runout*math.sin(yaw)
    minimum = cfg.min_turn_radius
    radii = [minimum * ratio for ratio in (1., 1.05, 1.15, 1.30)]
    splits = range(16, 64, 4) if correction else range(15, 76)
    for rf in radii:
        for rr in radii:
            for percent in splits:
                checkpoint()
                turn = angle*percent/100
                u, v = math.sin(turn), math.cos(turn)
                for exit_line in (reserve, reserve + cfg.width/4):
                    for launch in (cfg.width/2, .75*cfg.width):
                        # Trả thẳng lúc tiến rồi lùi một đoạn trên cùng
                        # tiếp tuyến. Chiếu hai cung và phần tiếp tuyến
                        # còn lại để giải chính xác hai đoạn thẳng ở hai đầu.
                        net = exit_line - launch
                        tail = (sign*(rf*(1-v) + net*u - rr*(v-c)) - y)/ty
                        lead = x - rf*u - net*v + rr*(s-u) + tail*tx
                        if lead < cfg.width/2 or tail < max(cfg.length, reserve+cfg.width/2):
                            continue
                        if abs(math.atan(cfg.wheelbase*correction/tail)) > math.radians(8):
                            continue
                        parts = [(lead, 0.), (rf*turn, sign/rf), (exit_line, 0.),
                                 (-launch, 0.), (-rr*(angle-turn), -sign/rr), (-tail, -correction/tail)]
                        if runout:
                            parts.append((-runout, 0.))
                        yield sum(abs(d) for d, _ in parts), parts


@controlled_plan(.6)
def plan_perpendicular(start, goal, cfg, obstacles, bounds, params):
    """Xe tới miệng ô theo hướng gần vuông góc. Giữ nguyên tư thế đích."""
    yaw = abs(start.heading_error_to(goal))
    if params.entry_direction not in (-1, 1) or abs(yaw - math.pi/2) > math.radians(15):
        return PlanResult("NO_PATH", "Thiếu chiều vào ô hoặc hai hướng chưa vuông góc")
    # Chừa 1 cm cho sai số dọc khi kiểm từng chặng. Đoạn trả lái lấy
    # đúng quãng dự phòng của bộ ga để hình học và bộ bám dùng chung mốc.
    checked = replace(params, min_leg_m=params.min_leg_m + .01)
    if params.entry_direction == 1:
        # Chừa chỗ sau đuôi tại điểm đổi chiều thứ hai. Kiểm các vật
        # và vùng khuất trên toàn đường vẫn do _connect thực hiện.
        stop = FastCollisionChecker(cfg, obstacles, bounds, margin=cfg.rear_overhang + .02)
        eased = _head_in_candidates(start, goal, cfg, checked.min_leg_m + .03,
                                    runout=params.min_leg_m + .025)
        # Khi phải bù đáp ứng mạnh, góc đặt có thể lớn hơn nhiều so
        # với góc đường. Ưu tiên cung lùi mà bộ điều khiển có thể bù tải.
        candidates = (((abs(math.atan(parts[3][1]*cfg.wheelbase)) < params.min_curve - 1e-9, score), parts)
                      for score, parts in eased
                      if stop.pose_obj_ok(type(goal)(*goal.to_world(-parts[-1][0], 0.), goal.yaw)))
        result = _checked_entry(start, goal, cfg, obstacles, bounds, checked, candidates)
        if result.ok:
            result.trajectory.reverse_corner_reserve_m = params.min_leg_m
            return result
        return _checked_entry(start, goal, cfg, obstacles, bounds, checked,
                              _head_in_candidates(start, goal, cfg, checked.min_leg_m + .03))
    x, y = start.to_body(goal.x, goal.y)
    turn = start.heading_error_to(goal)
    if y * turn < 0 and params.min_leg_m > 0:
        if cfg.max_steer < params.min_curve:
            # Bán kính đã đo lớn hơn bán kính danh nghĩa. Các cung
            # cố định 15° sẽ không vừa, nên dùng bán kính của đúng xe.
            candidates = (((abs(deg), length), parts)
                          for deg in (0., 6., -6., 9., -9., 12., -12.)
                          for length, parts in _tangent_reverse_setups(
                              x, y, turn, cfg, params.min_leg_m, correction=math.radians(deg)))
            # Chừa ít nhất lề ô 3 cm và thêm 5 mm cho sai số rời rạc
            # khi nối cung. Không mở ô chưa có phản hồi C1 để làm lối đi.
            result = _checked_entry(start, goal, cfg, obstacles, bounds, checked, candidates,
                                    clearance=.035)
            if result.ok:
                result.trajectory.reverse_corner_reserve_m = params.min_leg_m
                result.trajectory.rolling_turns = True
                return result
        fast = FastCollisionChecker(cfg, obstacles, bounds, margin=.01)
        for arcs in _forward_setups(x, y, turn, cfg, params.min_leg_m, align_early=True):
            path = _connect(start, goal, cfg, obstacles, bounds, arcs, fast_check=fast)
            if path is not None and path.n_cusps == 1 and all(
                    path.points[b].s - path.points[a].s > checked.min_leg_m for a, b in path.segments):
                path.reverse_corner_reserve_m = params.min_leg_m
                return PlanResult("OK", "Tiến chỉnh hướng rồi lùi thẳng qua miệng ô", path)
    for straight in (2*cfg.length, cfg.length):
        result = _checked_entry(start, goal, cfg, obstacles, bounds, checked,
                                _parking_candidates(start, goal, cfg, checked, straight))
        if result.ok:
            return result
    return PlanResult("NO_PATH", "Chưa đủ chỗ trả thẳng trước khi lùi vào ô")
