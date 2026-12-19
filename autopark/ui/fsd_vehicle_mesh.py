"""Mẫu coupe dùng chung. Gốc ở trục sau, x hướng trước, y sang trái, z lên trên.

Kích thước trên sàn và vị trí hai trục theo cấu hình xe. Đường cong thân,
mui và bánh chỉ dùng để hiển thị. Các mặt ghép sát, không có đường viền.
"""
from dataclasses import dataclass

import numpy as np


PEARL = "#f3f5f7"


@dataclass(frozen=True)
class VehicleMesh:
    faces: np.ndarray
    normals: np.ndarray
    rgb: np.ndarray
    materials: tuple[str, ...]


def _paint_rgb(paint: str) -> np.ndarray:
    if not isinstance(paint, str):
        raise ValueError("Màu xe cần có dạng RGB hex")
    value = paint.removeprefix("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        raise ValueError("Màu xe cần 3 hoặc 6 chữ số hex")
    return np.array([int(value[i:i + 2], 16) / 255. for i in (0, 2, 4)])


# Tọa độ từ đuôi đến mũi, bề ngang tương đối, độ cao nắp xe và đỉnh mui.
# Mũi thấp, vòm mui lùi về trục sau, vai xe nở ở hai vòm bánh.
_PROFILE = np.array([
    [0.,   .58, .158, .158],
    [.012, .77, .190, .190],
    [.042, .91, .207, .207],
    [.090, .98, .214, .214],
    [.160, 1.,  .217, .217],
    [.185, .999,.217, .217],
    [.215, .996,.216, .234],
    [.265, .987,.214, .278],
    [.315, .977,.213, .308],
    [.370, .968,.211, .320],
    [.425, .963,.210, .324],
    [.480, .964,.210, .320],
    [.520, .967,.209, .310],
    [.565, .971,.209, .290],
    [.610, .976,.208, .250],
    [.665, .983,.207, .207],
    [.730, .960,.205, .205],
    [.810, .916,.197, .197],
    [.875, .856,.192, .192],
    [.920, .790,.173, .173],
    [.960, .667,.139, .139],
    [.985, .485,.113, .113],
    [1.,   .216,.088, .088],
])


def _surface(u):
    """Nội suy Hermite đơn điệu, không vượt biên ở vai xe và đỉnh mui."""
    x, data = _PROFILE[:, 0], _PROFILE[:, 1:]
    slopes = np.diff(data, axis=0) / np.diff(x)[:, None]
    a, b = slopes[:-1], slopes[1:]
    tangent = np.zeros_like(data)
    tangent[0], tangent[-1] = slopes[0], slopes[-1]
    np.divide(2*a*b, a+b, out=tangent[1:-1], where=a*b > 0)
    i = np.clip(np.searchsorted(x, u, side="right") - 1, 0, len(x)-2)
    dx = (x[i+1] - x[i])[:, None]
    t = (u - x[i])[:, None] / dx
    return (data[i] + t*t*(3-2*t)*(data[i+1]-data[i])
            + dx*t*(1-t)*((1-t)*tangent[i]-t*tangent[i+1])).T


_LENS_LEVELS = (-.97, -.70, -.42, -.10, .25, .62, .96)


def _lens_marks(front):
    return (.95 if front else .03) + .02*np.asarray(_LENS_LEVELS)


# Mỗi lát từ chóp trong ra vè gồm ba cặp tọa độ (dọc, ngang) trên vỏ xe
# cho mép trên, tim LED và mép dưới. Mũi thu hẹp nhanh nên phải chỉnh cả hai trục.
_FRONT_LENS = {
    .450: ((.974, .390), (.975, .390), (.976, .390)),
    .535: ((.964, .460), (.971, .490), (.978, .535)),
    .600: ((.953, .542), (.967, .586), (.980, .676)),
    .680: ((.942, .620), (.962, .670), (.981, .787)),
    .750: ((.932, .690), (.958, .740), (.981, .846)),
    .790: ((.926, .752), (.955, .803), (.979, .890)),
    .890: ((.923, .805), (.952, .858), (.974, .934)),
    .955: ((.923, .838), (.949, .905), (.967, .966)),
}
# Bo đầu ngoài bằng bảy đỉnh tương ứng với các ranh giới vật liệu.
_FRONT_CAP = ((.926, .870), (.929, .896), (.933, .924), (.938, .946),
              (.944, .962), (.950, .973), (.958, .978))


def _on_shell(lines, longitudinal, lateral, u, v):
    """Nội suy song tuyến tính để cả hốc đèn nằm trên bề mặt cong của xe."""
    def interval(axis, values):
        i = (np.searchsorted(axis, values) - 1).clip(0, len(axis) - 2)
        return i, ((values - axis[i]) / (axis[i+1] - axis[i]))[:, None]

    i, s = interval(lateral, v)
    j, t = interval(longitudinal, u)
    a = lines[i, j]*(1-t) + lines[i, j+1]*t
    b = lines[i+1, j]*(1-t) + lines[i+1, j+1]*t
    return a*(1-s) + b*s


def _headlamp(lines, longitudinal, lateral, side, strip, compact):
    """Ghép hốc đèn trước vào vè. Dải LED dừng trước mép ngoài."""
    marks = _lens_marks(True)
    lo, hi = longitudinal[0], longitudinal[-1]
    band = np.searchsorted(marks, (longitudinal[1:] + longitudinal[:-1])*.5)
    previous = lines[0]
    for span, line in zip(lateral[1:], lines[1:]):
        if span < .45 or span == lateral[-1]:
            strip(previous, line, reverse=side > 0)
            previous = line
            continue

        # Bản nhìn xa có ít lát cắt hơn, vẫn dành lát ngoài cùng cho viền đen.
        cap = span == lateral[-2]
        if cap:
            anchors = _FRONT_CAP
        else:
            top, led, bottom = np.asarray(_FRONT_LENS[span])
            width = min(.0038 if compact else .0028, .31*(bottom[0]-led[0]), .31*(led[0]-top[0]))
            anchors = (top, .93*top+.07*led, led-[width, 0.], led,
                       led+[width, 0.], .93*bottom+.07*led, bottom)
        uv = np.array([(lo, span), *anchors, (hi, span)])
        u, v = (np.interp(longitudinal, [lo, *marks, hi], values) for values in uv.T)
        current = _on_shell(lines, longitudinal, lateral, u, v)
        light = "housing" if cap else "headlamp"
        layers = ("paint", "rim", "reflector", light, light, "housing", "rim", "paint")
        names = "paint" if span == .45 else np.asarray(layers)[band].tolist()
        strip(previous, current, names, reverse=side > 0)
        previous = current


def _taillamp(lines, longitudinal, lateral, side, strip, compact):
    """Dải đèn hậu liền từ đường tâm tới vè, tích hợp hai đèn lùi."""
    marks = _lens_marks(False)
    lo, hi = longitudinal[0], longitudinal[-1]
    mid = ((longitudinal[:-1]+longitudinal[1:])*.5)
    band = np.searchsorted(marks, mid)

    def row_at(line, span):
        if span > .954:
            return line
        t = span/.955
        center = .015+.008*t*t
        radius = .006 * np.interp(span, [0.,.27,.45,.78,.89,.955], [.9,.90,1.,1.,.8,.23])
        # Tránh mất nét khi cụm đèn chỉ còn chưa đến một pixel trong chế độ nhìn xa.
        if compact:
            radius = min(radius*2.15, (center-lo)*.96, (hi-center)*.96)
        u = np.interp(longitudinal, [lo, *marks, hi], [lo, *(center+np.asarray(_LENS_LEVELS)*radius), hi])
        return np.column_stack([np.interp(u, longitudinal, p) for p in line.T])

    previous = row_at(lines[0], 0.)
    for i, line in enumerate(lines[1:]):
        span = (lateral[i]+lateral[i+1])*.5
        current = row_at(line, lateral[i+1])
        colors = ["ruby", "taillamp", "taillamp", "red_lens", "red_lens", "ruby"]
        if .28 < span < .54:
            colors[1:5] = ["reverse"]*4
        if span > .89:
            colors = ["paint"]*6
        material = np.asarray(["paint", *colors, "paint"])[band].tolist()
        strip(previous, current, material, reverse=side > 0)
        previous = current


def build_vehicle_mesh(body, wheelbase: float, paint: str = PEARL, *, compact=False) -> VehicleMesh:
    """Ghép từng dải tứ giác, hướng pháp tuyến ra ngoài, lưu hình học chỉ đọc."""
    x0, x1, y0, y1, wb = np.asarray(
        [body.x_min, body.x_max, body.y_min, body.y_max, wheelbase], dtype=float)
    if not np.isfinite([x0, x1, y0, y1, wb]).all() or not (x0 < 0 < wb < x1 and y0 < y1):
        raise ValueError("Hai trục phải nằm trong thân xe và bề rộng phải dương")
    length, half, cy = x1 - x0, (y1 - y0)/2, (y1 + y0)/2
    scale = min(length, 3.1 * half)
    radius = min(.084 * scale, min(-x0, x1-wb)*.81, wb*.16)
    arch = 1.095 * radius
    tyre = min(.057 * scale, half * .28)
    parts, names = [], []

    def strip(a, b, material="paint", reverse=False):
        # Mỗi hàng gồm hai đường đồng số đỉnh. Cạnh chung dùng đúng cùng tọa độ.
        quads = np.stack((a[:-1], b[:-1], b[1:], a[1:]), axis=1)
        parts.append(quads[:, ::-1] if reverse else quads)
        names.extend([material]*len(quads) if isinstance(material, str) else material)

    # Thêm lát cắt ngay hai đầu vòm và trên cung bánh để phần hông ôm lốp.
    arc_x = np.r_[-1.012, np.sin(np.linspace(-np.pi/2, np.pi/2, 5 if compact else 11)), 1.012]
    # Ở xa, dùng ít lát cắt hơn nhưng vẫn lấy cùng đường cong và tâm hai trục.
    samples = _PROFILE[:, 0]
    if compact:
        samples = samples[[0, 2, 4, 5, 7, 8, 10, 12, 14, 15, 17, 20, 22]]
    else:
        samples = np.r_[samples, .022, .063, .237, .294, .344, .45, .501, .54, .587, .641, .945, .976, .995]
    # Mép đèn dùng chung đỉnh với vỏ xe, tránh dán hình phẳng đè lên vè.
    rear_cut, front_cut = (.003, .070), (.863, .997)
    lamps = np.r_[rear_cut[0], _lens_marks(False), rear_cut[1], front_cut[0], _lens_marks(True), front_cut[1]]
    stations = np.r_[samples, lamps, (arch*arc_x - x0)/length, (wb + arch*arc_x - x0)/length]
    u = np.unique(np.round(stations, 8))
    # Tránh hai lát cắt gần trùng khi tỷ lệ trục trong cấu hình khác xe mẫu.
    u = u[np.r_[np.diff(u) > 1e-5, True]]
    x = x0 + length*u
    shape_w, deck, peak = _surface(u)
    w = half * shape_w
    deck, rise = deck*scale, 1.18*(peak-deck)*scale
    dist = np.minimum(np.abs(x), np.abs(x-wb))
    sill = scale*np.interp(u, [0, .05, .26, .48, .72, .95, 1], [.054,.032,.030,.034,.03,.034,.047])
    floor = sill - .003*scale
    opening = dist <= arch + length*1e-8
    sill[opening] = radius + np.sqrt(np.maximum(0., arch**2 - dist[opening]**2))
    # Vai trên bánh trước cong độc lập với độ dốc nắp ca-pô.
    flare = np.exp(-np.square(dist/(arch*1.38)))
    shoulder = np.maximum(deck - .014*scale + .016*scale*flare, sill + .017*scale)
    width_factor = np.interp(u, [.10, .18, .32, .46, .57, .67, .79], [1., .83, .99, 1., .97, .80, 1.])
    top = []
    for span, height in ((0.,1.), (.27,.986), (.45,.947), (.535,.885),
                         (.60,.765), (.68,.49), (.75,.17), (.79,0.)):
        y = span * w * width_factor
        z = deck - .009*scale*span**2 + height*rise
        top.append((y, z))
    top_z = top[-1][1]
    front_track, rear_track = .827, .971
    wheel_edge = half * np.where(x < wb/2, rear_track, front_track)
    outer = [
        (.89*w, .42*top_z+.58*shoulder),
        (.955*w, shoulder-.003*scale),
        (.991*w, .83*shoulder+.17*sill),
        (w, .60*shoulder+.40*sill),
        (.992*w, .20*shoulder+.80*sill),
        (.97*w, sill),
        (np.minimum(.82*w, wheel_edge-tyre-.004*scale), sill-.002*scale),
        (.58*w, floor),
        (0.*w, floor),
    ]
    profile = top + outer
    indices = (0, 1, 2, 3, 4, 6, 7, 8, 9, 11, 13, 14, 16) if compact else range(len(profile))
    mid = (u[1:]+u[:-1])*.5
    cuts = [tuple(int(np.argmin(abs(u-x))) for x in ends) for ends in (rear_cut, front_cut)]
    # Sau vai xe, tham số ngang tiếp tục tăng dọc xuống hông.
    lateral = np.array([0., .27, .45, .535, .60, .68, .75, .79, .89, .955, 1.02, 1.16])
    tail = [i for i in indices if i <= 9]
    nose = [i for i in indices if i <= 11]
    for side in (-1, 1):
        lines = []
        for i in indices:
            y, z = profile[i]
            # Uốn chân kính theo chiều ngang mà không làm biến dạng hốc bánh.
            bend = (.428-u)*length*.13*(y/half)**2 * np.interp(
                u, [.13, .185, .665, .72], [0., 1., 1., 0.]) if i < 8 else 0.
            line = np.column_stack((x + bend, cy+side*y, z))
            lines.append(line)
        for j, a, b in zip(indices, lines, lines[1:]):
            material = "paint"
            if j < 7:
                # Kính sáng màu, mui sơn cùng màu thân. Không thêm đường nẹp hay vân lưới.
                if j < 3:
                    glass = ((mid > .185) & (mid < .315)) | ((mid > .52) & (mid < .665))
                else:
                    glass = (mid > .215) & (mid < .61) & (j >= 4)
                material = np.where(glass, "glass", "paint").tolist()
            elif j >= 13:
                material = "well"
            if j < 9:
                for start, end in ((0, cuts[0][0]), (cuts[0][1], cuts[1][0]), (cuts[1][1], len(u)-1)):
                    patch = material if isinstance(material, str) else material[start:end]
                    strip(a[start:end+1], b[start:end+1], patch, reverse=side > 0)
            elif j < 11:
                start, end = cuts[1]
                strip(a[:start+1], b[:start+1], "paint", reverse=side > 0)
                strip(a[end:], b[end:], "paint", reverse=side > 0)
            else:
                strip(a, b, material, reverse=side > 0)
        start, end = cuts[0]
        patch = np.array([line[start:end+1] for line in lines[:len(tail)]])
        _taillamp(patch, u[start:end+1], lateral[tail], side, strip, compact)
        start, end = cuts[1]
        patch = np.array([line[start:end+1] for line in lines[:len(nose)]])
        _headlamp(patch, u[start:end+1], lateral[nose], side, strip, compact)
        # Bịt hai đầu. Tâm mỗi nửa ở trong thân, không tạo khe ở mặt trước và sau.
        for i, front in ((0, False), (-1, True)):
            ring = np.array([line[i] for line in lines])
            center = np.array([x[i], cy, (ring[0, 2]+ring[-1, 2])/2])
            strip(ring, np.tile(center, (len(ring), 1)), reverse=front == (side < 0))

    # Lốp liền màu với hốc mâm nông như mẫu đất sét, không nan hoa.
    a = np.linspace(0, 2*np.pi, 13 if compact else 41)
    circle = np.column_stack((np.cos(a), np.zeros_like(a), np.sin(a)))
    for axle in (0., wb):
        for side in (-1, 1):
            rings = []
            outside = half * (rear_track if axle == 0 else front_track)
            for r, inset in ((0., 1.), (.93,1.), (1.,.82), (1.,.13), (.96,.04),
                             (.90,.018), (.706,.018), (.665,.05), (.64,.16), (0.,.16)):
                rings.append(r*radius*circle + [axle, cy + side*(outside-inset*tyre), radius])
            names_for_wheel = ("well", "tread", "tread", "rubber", "rubber", "rubber", "metal", "well", "metal")
            if compact:
                rings = [rings[i] for i in (0, 2, 3, 6, 8, 9)]
                names_for_wheel = ("well", "tread", "rubber", "well", "metal")
            for p, q, name in zip(rings, rings[1:], names_for_wheel):
                # Chia bề rộng mặt lốp để thứ tự vẽ theo độ sâu không lấn lên nắp xe.
                if name == "tread" and not compact and abs(q[0, 1]-p[0, 1]) > tyre*.5:
                    strip(p, (p+q)*.5, name, reverse=side < 0)
                    strip((p+q)*.5, q, name, reverse=side < 0)
                else:
                    strip(p, q, name, reverse=side < 0)

    faces = np.concatenate(parts)
    cross = np.cross(faces[:, 2]-faces[:, 0], faces[:, 3]-faces[:, 1])
    size = np.linalg.norm(cross, axis=1)
    if np.any(size <= 1e-13*scale**2):
        raise ValueError("Mặt xe suy biến")
    normals = cross / size[:, None]
    pearl = _paint_rgb(paint)
    colors = {"paint": pearl, "glass": pearl * [.84,.87,.89], "well": [.36,.38,.41],
              "tread": [.74,.76,.78], "rubber": [.98,.99,1.], "metal": [.80,.82,.84],
              "rim": [.115,.125,.16], "reflector": [.073,.093,.115],
              "housing": [.031,.043,.065], "headlamp": [.66,.79,.86],
              "ruby": [.44,.095,.155], "taillamp": [.86,.22,.26],
              "red_lens": [.65,.10,.17], "reverse": [.65,.13,.18]}
    rgb = np.array([colors[k] for k in names])
    for data in (faces, normals, rgb):
        data.setflags(write=False)
    return VehicleMesh(faces, normals, rgb, tuple(names))
