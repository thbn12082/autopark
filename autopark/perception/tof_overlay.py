"""Display-only VL53L1X observations in the vehicle frame.

A scalar ToF range does not locate a point or certify a free ray.  The
visible mark is therefore an arc of possible returns at that distance,
restricted to the assumed field of view and mounting geometry from
``configs/tof_mounts_v1.json``.  Pitch, height and actual mounting positions
have not been calibrated: the arc and its optional 3-D display plane are
schematic, not metric obstacle geometry.  Neither this module nor its
consumers supply measurements to any fusion, planner or safety guard.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

from autopark.fusion.layers import TofMountConfig

if TYPE_CHECKING:
    from autopark.application.sensor_monitor import Reading


TOF_LAYOUT_PATH = Path(__file__).resolve().parents[2] / "configs" / "tof_mounts_v1.json"
TOF_DISPLAY_Z_M = 0.045  # illustrative plane only; not measured obstacle height
TOF_MAX_AGE_S = 0.5
TOF_ARC_POINTS = 13
TOF_LABELS = ("Trước", "Giữa đuôi", "Góc đuôi trái", "Góc đuôi phải")
TOF_SENSOR_IDS = ("tof_front", "tof_rear", "tof_rear_left", "tof_rear_right")
_DISPLAY_LIMIT_MM = (40.0, 1300.0)  # short-range firmware usable interval [min,max)


@dataclass(frozen=True)
class TofOverlayReading:
    index: int
    label: str
    origin_xy: tuple[float, float]
    arc_xy: tuple[tuple[float, float], ...]
    distance_mm: float | None
    valid: bool
    health: bool | None
    status: str
    sensor_id: str
    heading_rad: float
    fov_deg: float

    @property
    def readout(self) -> str:
        """Human-readable range; invalid numeric values are explicitly raw."""
        if self.distance_mm is None:
            return f"— · {self.status}"
        prefix = "" if self.valid else "Thô "
        return f"{prefix}{self.distance_mm:.0f} mm · {self.status}"


@dataclass(frozen=True)
class TofOverlayFrame:
    readings: tuple[TofOverlayReading, ...]
    source: str
    firmware: str
    fresh: bool
    status: str
    age_s: float | None = None

    @property
    def valid_count(self) -> int:
        return sum(r.valid for r in self.readings)

    @property
    def summary(self) -> str:
        """Compact source/validity caption. Per-channel labels/readouts are separate."""
        parts = [f"ToF · {self.source}" if self.source else "ToF"]
        if self.firmware:
            parts.append(f"FW {self.firmware}")
        if self.fresh:
            parts.append(f"{self.valid_count}/4 hợp lệ")
            if any(r.health is None for r in self.readings):
                parts.append("chưa rõ health một số kênh")
        else:
            parts.append("chưa có dữ liệu mới")
        if self.status:
            parts.append(self.status)
        parts.append("gá ước lượng; chỉ xem, không xác nhận khoảng trống")
        return " · ".join(parts)


@lru_cache(maxsize=1)
def _default_layout() -> TofMountConfig:
    return TofMountConfig.load(TOF_LAYOUT_PATH)


def _get_layout(layout) -> TofMountConfig:
    if layout is None:
        layout = _default_layout()
    elif isinstance(layout, (str, Path)):
        layout = TofMountConfig.load(layout)
    if not isinstance(layout, TofMountConfig):
        raise TypeError("cấu hình phải là TofMountConfig")
    ids = tuple(s.sensor_id for s in sorted(layout.sensors, key=lambda s: s.index))
    indices = tuple(sorted(s.index for s in layout.sensors))
    if indices != (0, 1, 2, 3) or ids != TOF_SENSOR_IDS:
        # The historical v0 layout uses left/right flanks; do not silently
        # reinterpret that geometry as the two rear corners.
        raise ValueError("không khớp 4 hướng ToF v1 hiện tại")
    return layout


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except (OverflowError, TypeError, ValueError):
        return None


def _arc(origin: tuple[float, float], heading: float, fov_deg: float, distance_mm: float):
    # At the measured slant range, draw a horizontal approximation across the
    # assumed FOV.  Do not fill any sector from the sensor to the return.
    x, y = origin
    radius = distance_mm / 1000.0
    half_fov = math.radians(fov_deg) / 2.0
    return tuple((x + radius * math.cos(heading + offset),
                  y + radius * math.sin(heading + offset))
                 for offset in (half_fov * (2.0 * i / (TOF_ARC_POINTS - 1) - 1.0)
                                for i in range(TOF_ARC_POINTS)))


def build_tof_overlay(readings: Sequence[Reading] | None, *, source: str,
                      firmware: str = "", fresh: bool = True,
                      status: str = "", layout: TofMountConfig | Path | str | None = None,
                      age_s: float | None = None) -> TofOverlayFrame:
    """Convert four ESP32 display readings into non-authoritative range arcs.

    Every range is gated by freshness, unit, validity, finite range, and
    reported sensor health. Firmware 1.0/ASCII may not report health: a
    fresh valid range is still drawn, but labelled ``chưa rõ health``.
    No radius/geometry is inferred for stale, unavailable, unhealthy or
    out-of-range readings. A broken configuration fails closed.
    """
    age = _number(age_s)
    if age_s is not None and (age is None or age < 0):
        fresh, age = False, None
        status = status or "Thời gian nhận ToF không hợp lệ"
    elif age is not None and age > TOF_MAX_AGE_S:
        fresh = False
        status = status or "Dữ liệu ToF quá hạn"
    try:
        config = _get_layout(layout)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return TofOverlayFrame((), source, firmware, False, f"Cấu hình ToF không dùng được: {exc}", age)

    if fresh is not True:
        fresh = False
    try:
        inputs = tuple(readings) if readings is not None and fresh else ()
    except TypeError:
        inputs = ()
        fresh = False
        status = status or "Khung ToF không hợp lệ"
    result = []
    for sensor in sorted(config.sensors, key=lambda s: s.index):
        origin = (sensor.mount.x, sensor.mount.y)
        i, heading, fov = sensor.index, sensor.mount.yaw, sensor.mount.fov_deg
        raw = inputs[i] if i < len(inputs) else None
        raw_health = getattr(raw, "health", None)
        health_ok = raw_health is None or type(raw_health) is bool
        health = raw_health if type(raw_health) is bool else None
        unit_ok = getattr(raw, "unit", None) == "mm"
        value = _number(getattr(raw, "value", None)) if unit_ok else None
        low = max(_DISPLAY_LIMIT_MM[0], sensor.min_range_m * 1000)
        high = min(_DISPLAY_LIMIT_MM[1], sensor.max_range_m * 1000)
        in_range = value is not None and low <= value < high
        valid = (bool(fresh) and unit_ok and health_ok and getattr(raw, "valid", False) is True and
                 health is not False and in_range)

        if not fresh:
            value = None
            health = None
            note = "Chưa có dữ liệu mới"
        elif health is False:
            note = "Lỗi cảm biến / không có phản hồi mới"
        elif not health_ok:
            note = "Trạng thái health không hợp lệ"
        elif raw is not None and not unit_ok:
            note = "Sai đơn vị đo"
        elif value is not None and not in_range:
            note = f"Ngoài vùng dùng {low:.0f}–{high:.0f} mm"
        elif valid:
            note = "Hợp lệ" if health is True else "Chưa rõ health"
        else:
            detail = getattr(raw, "detail", "")
            note = detail if isinstance(detail, str) and detail else "Không có số đo / ngoài tầm"
            if health is None:
                note += " · chưa rõ health"

        result.append(TofOverlayReading(
            index=i, label=TOF_LABELS[i], origin_xy=origin,
            arc_xy=_arc(origin, heading, fov, value) if valid else (),
            distance_mm=value, valid=bool(valid), health=health, status=note,
            sensor_id=sensor.sensor_id, heading_rad=heading, fov_deg=fov,
        ))
    if not fresh and not status:
        status = "Chưa có dữ liệu ToF mới"
    return TofOverlayFrame(tuple(result), source, firmware, bool(fresh), status, age)


def empty_tof_overlay(status: str = "Chưa có dữ liệu ToF",
                      layout: TofMountConfig | Path | str | None = None) -> TofOverlayFrame:
    """No live information, but keep named mounts available for the legend."""
    return build_tof_overlay(None, source="", fresh=False, status=status, layout=layout)
