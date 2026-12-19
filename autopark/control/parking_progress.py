"""Đo tiến độ dọc cung từ C1, độc lập tư thế dự báo của bộ lái."""
import math


def on_return_straight(pose, path, segment, reserve):
    """Hai chặng đi trùng một đoạn thẳng, xe đã dừng ngay trên đoạn quay lại."""
    if not 0 <= segment < path.n_cusps:
        return False
    pts = path.points
    first, last = path.segments[segment]
    a, b = path.segments[segment+1]
    origin = pts[last].pose
    d = pts[a].direction
    if d not in (-1, 1) or d != -pts[last].direction or a >= b or last <= first:
        return False
    dx, dy = origin.to_body(pose.x, pose.y)
    along = d*dx
    if not (0. < along <= .10 and abs(dy) <= .005
            and abs(origin.heading_error_to(pose)) <= math.radians(1.)
            and pts[b].s-pts[a].s-along > reserve):
        return False
    # Kiểm cả hai đoạn tới tận vị trí dừng, không nhảy qua cung,
    # đường tự cắt hoặc chặng ngắn hơn khoảng dự phòng.
    for start, end, step in ((last, first, -1), (a, b, 1)):
        for i in range(start, end+step, step):
            pt = pts[i]
            length = step*(pt.s-pts[start].s)
            x,y = origin.to_body(pt.pose.x, pt.pose.y)
            if not (pt.direction == d*step and abs(pt.steer) <= 1e-6
                    and abs(d*x-length) <= 1e-5 and abs(y) <= 1e-5
                    and abs(origin.heading_error_to(pt.pose)) <= 1e-5):
                return False
            if length >= along:
                break
        else:
            return False
    return True


def can_join_next_leg(pose, path, segment, cfg, gains, reserve):
    """Đánh giá sai số nhỏ tại nút bằng phần đường còn lại của chặng tiếp.

    Chỉ kiểm hình học của đường đã duyệt. Liên kết xe vẫn phải xác nhận
    ga 0, chiều, khoảng hãm và hành lang C1 trước khi đưa lực trở lại.
    """
    if not 0 <= segment < path.n_cusps or not gains or len(gains) != 2:
        return False
    pts = path.points
    last = pts[path.segments[segment][1]]
    a, b = path.segments[segment+1]
    start = pts[a]
    d = start.direction
    if (d not in (-1, 1) or d != -last.direction or not a < b
            or last.pose.distance_to(start.pose) > 1e-6
            or abs(last.pose.heading_error_to(start.pose)) > 1e-6):
        return False
    x, y = start.pose.to_body(pose.x, pose.y)
    angle = start.pose.heading_error_to(pose)
    if not (math.hypot(x, y) <= .05 and abs(y) <= .025 and abs(angle) <= math.radians(8)):
        return False
    # Tính phần cung đã nằm sau trục xe nếu xe đã dừng ngắn hơn dự kiến.
    s = start.s + max(0., d*x)
    # Khi có đủ đường, chừa một chiều dài cơ sở để trả lái thay vì
    # dùng hết hai chiều dài cơ sở cho sửa hướng. Kiểm lại cả độ cong
    # trên đoạn sửa ngắn hơn, không đổi giới hạn sai số hay lực lái.
    available = pts[b].s - s
    room = available - cfg.wheelbase
    keep_tail = room > max(cfg.wheelbase, reserve)
    length = min(2*cfg.wheelbase, room if keep_tail else available)
    end_s = s + length
    if length <= reserve:
        return False
    first = min(range(a, b+1), key=lambda i: abs(pts[i].s-s))
    anchor = pts[first].pose
    _, lateral = anchor.to_body(pose.x, pose.y)
    error = anchor.heading_error_to(pose)
    if abs(error) > math.radians(10):
        return False
    # Sai số hướng giảm tuyến tính trên đoạn sửa. Kiểm từng độ cong
    # theo đáp ứng trái/phải đã đo, không cộng bù vào đường gốc.
    for i in range(first+1, b+1):
        p = pts[i]
        if p.direction != d or p.segment != segment+1:
            return False
        k = math.tan(p.steer)/cfg.wheelbase - d*error/length
        gain = gains[0 if k > 0. else 1]
        if not (0 < gain <= 1. and abs(k)*cfg.wheelbase <= gain*math.tan(cfg.max_steer)):
            return False
        if p.s >= end_s:
            break
    predicted = lateral + d * length * math.sin(error) * .5
    # Đoạn sửa có thể kết thúc giữa cung. Không áp dung sai dừng ở đó.
    # Nếu còn ít nhất một trục cơ sở, phần bám ngang vẫn có chỗ trả về.
    allowance = .05 if keep_tail else .03
    return abs(predicted) <= allowance


def raw_remaining(points, index, segment, end_s, pose):
    """Chiếu trong lân cận của điểm bám, không nối tắt qua điểm đổi chiều."""
    if (type(index) is not int or not 0 <= index < len(points) or pose is None
            or not all(map(math.isfinite,(pose.x, pose.y, pose.yaw, end_s)))):
        return None
    p = points[index]
    if p.segment != segment or p.direction not in (-1, 1):
        return None
    # Chỉ xét vùng xe đi được trong tuổi mẫu tối đa và lân cận
    # điểm chiếu. Không nhảy nhánh nếu quỹ đạo tự cắt.
    best = math.inf
    left = None
    for j in range(max(0,index-8), min(len(points),index+4)):
        item = points[j]
        if (item.segment != segment or item.direction != p.direction
                or abs(item.s-p.s) > .10 or not 0 <= item.s <= end_s):
            continue
        dx, dy = item.pose.to_body(pose.x,pose.y)
        distance = math.hypot(dx,dy)
        if distance < best:
            best = distance
            left = max(0.,end_s-item.s-p.direction*dx)
    return left if best <= .12 else None
