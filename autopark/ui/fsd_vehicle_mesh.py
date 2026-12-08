"""Opaque, metre-scale compact crossover geometry for FSD map renderers.

Coordinates: rear axle x=0, x forward, y left, z up.  XY dimensions come
from the measured footprint; height and styling are illustrative.
Only NumPy is required; geometry is cached by the renderer.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class VehicleMesh:
    faces: np.ndarray
    normals: np.ndarray
    rgb: np.ndarray
    materials: tuple[str, ...]


def _paint_rgb(paint: str) -> np.ndarray:
    if not isinstance(paint, str):
        raise ValueError("paint must be a hexadecimal RGB string")
    value = paint.removeprefix("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    if len(value) != 6:
        raise ValueError("paint must contain three or six hexadecimal digits")
    try:
        return np.array([int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])
    except ValueError as exc:
        raise ValueError("paint must contain hexadecimal digits") from exc


def build_vehicle_mesh(body, wheelbase: float, paint: str = "#e1e9f2") -> VehicleMesh:
    """Return independent opaque quads with outward unit face normals.

    A triangle repeats its last vertex.  Wheels are closed on both lateral
    faces.  Their centers remain at x=0 and x=wheelbase.  No final model
    clamping, graphics context, external assets, or renderer state is used.
    Returned arrays are read-only and safe for renderer-side caching.
    """
    bounds = np.asarray(
        [body.x_min, body.x_max, body.y_min, body.y_max], dtype=float
    )
    wheelbase = float(wheelbase)
    if not np.isfinite(bounds).all() or not np.isfinite(wheelbase):
        raise ValueError("body bounds and wheelbase must be finite")
    x_min, x_max, y_min, y_max = bounds
    length, width = x_max - x_min, y_max - y_min
    if length <= 0 or width <= 0 or wheelbase <= 0:
        raise ValueError("body dimensions and wheelbase must be positive")
    clearance = min(-x_min, x_max - wheelbase)
    if clearance <= 0:
        raise ValueError("both axle centers must lie inside the footprint")

    pearl = _paint_rgb(paint)
    scale = min(length / .294, width / .160)
    cy = (y_min + y_max) / 2
    half_width = width / 2
    radius = min(.0265 * scale, clearance * .82, wheelbase * .16)
    axle_z = radius + .0015 * scale
    tire_width = min(.017 * scale, width * .16)
    arch_radius = radius + min(.003 * scale, (clearance - radius) * .45)
    skin = .0012 * scale
    palette = {
        "paint": pearl,
        "glass": np.array([.085, .130, .170]),
        "rubber": np.array([.070, .078, .087]),
        "metal": np.array([.60, .65, .70]),
        "headlamp": np.array([.88, .96, 1.00]),
        "taillamp": np.array([.94, .045, .065]),
        "trim": np.array([.105, .125, .145]),
    }
    faces, normals, colors, materials = [], [], [], []

    def add(vertices, material, outward=None, color=None):
        points = np.asarray(vertices, dtype=float)
        if points.shape == (3, 3):
            points = np.vstack((points, points[-1]))
        if points.shape != (4, 3):
            raise ValueError("a surface must have three or four vertices")
        normal = (
            np.cross(points[1] - points[0], points[2] - points[0])
            + np.cross(points[2] - points[0], points[3] - points[0])
        )
        magnitude = np.linalg.norm(normal)
        if not np.isfinite(magnitude) or magnitude <= 1e-14 * scale**2:
            raise ValueError("vehicle dimensions produce a degenerate surface")
        if outward is not None and np.dot(normal, outward) < 0:
            if np.array_equal(points[2], points[3]):
                points = points[[2, 1, 0, 0]]
            else:
                points = points[::-1]
            normal = -normal
        faces.append(points)
        normals.append(normal / magnitude)
        colors.append(palette[material] if color is None else color)
        materials.append(material)

    def loft(rings, material_for_edge, color_for_edge=None):
        for first, second in zip(rings[:-1], rings[1:]):
            for j in range(len(first) - 1):
                color = None if color_for_edge is None else color_for_edge(j)
                add(
                    [first[j], second[j], second[j + 1], first[j + 1]],
                    material_for_edge(j), color=color,
                )

    def cap(profile, direction, material):
        center = np.mean(profile, axis=0)
        for j in range(len(profile)):
            add(
                [center, profile[j], profile[(j + 1) % len(profile)]],
                material, (direction, 0, 0),
            )

    def crown_at(x):
        return scale * np.interp(
            (x - x_min) / length,
            [0, .16, .45, .69, .86, 1],
            [.064, .069, .072, .070, .067, .056],
        )

    def width_at(x):
        return half_width * np.interp(
            (x - x_min) / length,
            [0, .045, .12, .25, .56, .80, .90, .97, 1],
            [.77, .94, 1, 1, .97, .99, 1, .88, .76],
        )

    # Rounded longitudinal sections, with the lower outer edge raised into
    # real arch openings.  The central underfloor remains below the wheels.
    stations = [
        x_min + skin, x_min + .032 * length,
        x_min + .400 * length, x_min + .655 * length,
        x_max - .032 * length, x_max - skin,
    ]
    canopy_start, canopy_end = x_min + .08 * length, x_min + .705 * length
    stations.extend((canopy_start, canopy_end))
    arch_samples = np.array([-1, -.8660254038, -.5, 0, .5, .8660254038, 1])
    for axle in (0., wheelbase):
        stations.extend(axle + arch_radius * arch_samples)
    stations = np.array(sorted({
        float(x) for x in stations if x_min + skin <= x <= x_max - skin
    }))
    if len(stations) < 2:
        raise ValueError("footprint is too small for the vehicle body")
    body_rings = []
    for x in stations:
        w, top = width_at(x), crown_at(x)
        bottom = .027 * scale
        for axle in (0., wheelbase):
            distance = abs(x - axle)
            if distance <= arch_radius * (1 + 1e-12):
                rise = np.sqrt(max(0., arch_radius**2 - distance**2))
                bottom = max(bottom, axle_z + rise)
        belt = max(.047 * scale, bottom + .002 * scale)
        shoulder = max(top - .006 * scale, belt + .0012 * scale)
        top = max(top, shoulder + .004 * scale)
        yz = [
            (0, top), (.66 * w, top - .0015 * scale),
            (.94 * w, shoulder), (w, belt), (.965 * w, bottom),
            (.68 * w, .024 * scale), (0, .022 * scale),
            (-.68 * w, .024 * scale), (-.965 * w, bottom),
            (-w, belt), (-.94 * w, shoulder),
            (-.66 * w, top - .0015 * scale),
        ]
        ring = np.array([(x, cy + y, z) for y, z in yz])
        body_rings.append(np.vstack((ring, ring[0])))
    for first, second in zip(body_rings[:-1], body_rings[1:]):
        beneath_canopy = first[0, 0] >= canopy_start - 1e-10 and second[0, 0] <= canopy_end + 1e-10
        for j in range(12):
            # The closed canopy replaces the hidden deck, instead of leaving
            # intersecting opaque panels for a painter's depth sort to fight.
            if beneath_canopy and j in (0, 11):
                continue
            a, b, c, d = first[j], second[j], second[j+1], first[j+1]
            if beneath_canopy and j == 1:
                a, b = a + (d-a) * (4/7), b + (c-b) * (4/7)
            elif beneath_canopy and j == 10:
                d, c = a + (d-a) * (3/7), b + (c-b) * (3/7)
            add([a, b, c, d], "paint", color=pearl * (.92 if j in (4, 5, 6, 7) else 1.))
    cap(body_rings[0][:-1], -1, "paint")
    cap(body_rings[-1][:-1], 1, "paint")

    def section_at(x):
        hi = int(np.searchsorted(stations, x, side="right"))
        hi = min(max(hi, 1), len(stations) - 1)
        t = (x - stations[hi - 1]) / (stations[hi] - stations[hi - 1])
        return body_rings[hi - 1][:-1] * (1 - t) + body_rings[hi][:-1] * t

    def deck_height(section, y):
        return np.interp(abs(y - cy), section[:4, 1] - cy, section[:4, 2])

    # The canopy terminates directly on the curved body deck.  Its rear
    # hatch and windshield flow into a crowned panoramic roof with slim
    # painted rails; there is no independent roof slab or vertical end box.
    cabin_rings = []
    cabin_positions = [.08, .245, .335, .515, .575, .705]
    roof_heights = [None, .107, .112, .111, .104, None]
    roof_widths = [None, .055, .053, .051, .049, None]
    for u, height, roof_width in zip(cabin_positions, roof_heights, roof_widths):
        x = x_min + length * u
        section = section_at(x)
        base_w = (section[3, 1] - cy) * .82
        base_z = deck_height(section, cy + base_w) + .00035 * scale
        roof_w = roof_width * scale if roof_width is not None else base_w * .94
        offsets = np.array([
            -base_w, -roof_w * 1.045, -roof_w, -roof_w * .62,
            0, roof_w * .62, roof_w, roof_w * 1.045, base_w,
        ])
        if height is None:
            heights = [deck_height(section, cy + y) + .00035 * scale for y in offsets]
        else:
            roof_z = height * scale
            edge_z = base_z + (roof_z - base_z) * .88
            heights = [
                base_z, edge_z, roof_z, roof_z + .001 * scale,
                roof_z + .0016 * scale, roof_z + .001 * scale,
                roof_z, edge_z, base_z,
            ]
        cabin_rings.append(np.array([
            (x, cy + y, z) for y, z in zip(offsets, heights)
        ]))
    loft(cabin_rings, lambda j: "paint" if j in (1, 6) else "glass")

    # Subtle sill lines and B pillars keep the glazing legible at map size.
    for side, edge, upper in [(-1, 0, 1), (1, 8, 7)]:
        offset = np.array([0, side * .00025 * scale, .0001 * scale])
        for a, b in [(0, 2), (2, 5)]:
            first, second = cabin_rings[a], cabin_rings[b]
            low_a, low_b = first[edge], second[edge]
            high_a = low_a + (first[upper] - low_a) * .035
            high_b = low_b + (second[upper] - low_b) * .035
            add(
                [low_a + offset, low_b + offset, high_b + offset, high_a + offset],
                "trim", (0, side, 0),
            )
        first, second = cabin_rings[2], cabin_rings[3]
        pillar = []
        for t, index in [(.415, edge), (.505, edge), (.505, upper), (.415, upper)]:
            pillar.append(first[index] * (1 - t) + second[index] * t + offset)
        add(pillar, "trim", (0, side, 0))

    # Each tire has a closed tread, two sidewalls, two alloy rim rings,
    # and two completely filled hub disks.  Spokes are opaque overlays.
    angles = np.arange(12) * (2 * np.pi / 12)
    spoke_color = np.array([.77, .81, .85])
    barrel_color = np.array([.13, .155, .18])
    for axle in (0., wheelbase):
        for side in (-1, 1):
            outer_y = cy + side * (half_width - .001 * scale)
            inner_y = outer_y - side * tire_width

            def circle(r, y):
                return np.column_stack((
                    axle + r * np.cos(angles), np.full(12, y),
                    axle_z + r * np.sin(angles),
                ))

            inside = circle(radius, inner_y + side * .0016 * scale)
            outside = circle(radius, outer_y - side * .0016 * scale)
            for j in range(12):
                k = (j + 1) % 12
                mid = angles[j] + np.pi / 12
                add(
                    [inside[j], outside[j], outside[k], inside[k]],
                    "rubber", (np.cos(mid), 0, np.sin(mid)),
                )
            for sign, plane_y, shoulder_ring in [
                (-side, inner_y, inside), (side, outer_y, outside),
            ]:
                rim_outer = circle(radius * .65, plane_y)
                rim_inner = circle(radius * .51, plane_y + sign * .00018 * scale)
                center = np.array([axle, plane_y + sign * .00018 * scale, axle_z])
                for j in range(12):
                    k = (j + 1) % 12
                    add(
                        [shoulder_ring[j], rim_outer[j], rim_outer[k], shoulder_ring[k]],
                        "rubber", (0, sign, 0),
                    )
                    add(
                        [rim_outer[j], rim_inner[j], rim_inner[k], rim_outer[k]],
                        "metal", (0, sign, 0),
                    )
                for j in range(0, 12, 2):
                    add(
                        [center, rim_inner[j], rim_inner[(j + 1) % 12], rim_inner[(j + 2) % 12]],
                        "trim", (0, sign, 0), barrel_color,
                    )
                for j in range(5):
                    angle = j * 2 * np.pi / 5 + .12
                    spoke = []
                    for r, a in [
                        (.13 * radius, angle - .40), (.56 * radius, angle - .11),
                        (.56 * radius, angle + .11), (.13 * radius, angle + .40),
                    ]:
                        spoke.append([
                            axle + r * np.cos(a), plane_y + sign * .00036 * scale,
                            axle_z + r * np.sin(a),
                        ])
                    add(spoke, "metal", (0, sign, 0), spoke_color)
                if sign == side:
                    hub_y = plane_y + sign * .00048 * scale
                    hub = circle(radius * .18, hub_y)[::2]
                    hub_center = np.array([axle, hub_y, axle_z])
                    for j in (0, 2, 4):
                        add(
                            [hub_center, hub[j], hub[(j + 1) % 6], hub[(j + 2) % 6]],
                            "metal", (0, sign, 0), spoke_color,
                        )

    # Slim frontal LEDs and upswept red rear lamps sit on the reserved skin.
    # Separate corner strips follow the shoulder surface around each end.
    front_x, rear_x = x_max - .0003 * scale, x_min + .0003 * scale
    for side in (-1, 1):
        fy = cy + side * half_width * np.array([.34, .70])
        ry = cy + side * half_width * np.array([.38, .72])
        add([
            (front_x, fy[0], .0480 * scale), (front_x, fy[1], .0445 * scale),
            (front_x, fy[1], .0500 * scale), (front_x, fy[0], .0535 * scale),
        ], "headlamp", (1, 0, 0))
        add([
            (rear_x, ry[0], .0500 * scale), (rear_x, ry[1], .0520 * scale),
            (rear_x, ry[1], .0565 * scale), (rear_x, ry[0], .0545 * scale),
        ], "taillamp", (-1, 0, 0))

        def shoulder_point(x, t):
            section = section_at(x)
            point = section[2] * (1 - t) + section[3] * t
            point[1] = cy + side * (point[1] - cy)
            return point + np.array([0, side * .00015 * scale, .00008 * scale])

        for a, b, material, direction in [
            (x_max - .020 * scale, x_max - .005 * scale, "headlamp", 1),
            (x_min + .005 * scale, x_min + .020 * scale, "taillamp", -1),
        ]:
            add([
                shoulder_point(a, .22), shoulder_point(b, .22),
                shoulder_point(b, .52), shoulder_point(a, .52),
            ], material, (direction * .2, side, .2))

    # A recessed-looking intake, thin lower lip, rear valance and plate
    # recess provide end detail without adding large rectangular bumpers.
    for x, direction, low, high, span in [
        (front_x, 1, .0300, .0395, .44),
        (front_x, 1, .0255, .0280, .57),
        (rear_x, -1, .0255, .0320, .56),
        (rear_x, -1, .0365, .0465, .18),
    ]:
        add([
            (x, cy - half_width * span, low * scale),
            (x, cy + half_width * span, low * scale),
            (x, cy + half_width * span, high * scale),
            (x, cy - half_width * span, high * scale),
        ], "trim", (direction, 0, 0))

    result = VehicleMesh(
        np.asarray(faces, dtype=float), np.asarray(normals, dtype=float),
        np.asarray(colors, dtype=float), tuple(materials),
    )
    for array in (result.faces, result.normals, result.rgb):
        if not np.isfinite(array).all():
            raise ValueError("vehicle dimensions produced non-finite geometry")
        array.setflags(write=False)
    return result
