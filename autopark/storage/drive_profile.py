"""Ghi nguyên tử bảng ga sau lượt hiệu chuẩn thành công, tách khỏi nhật ký mô phỏng."""

from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
from uuid import uuid4

from autopark.control.drive_profile import CalibrationFit, DrivePoint, DriveProfile, fit_calibration


def vehicle_key(cfg, target, firmware):
    """Chỉ dùng lại khi cùng đầu kết nối, phiên bản bo và cấu hình cơ khí."""
    data = json.dumps([str(target), firmware, cfg.to_dict()], sort_keys=True, allow_nan=False)
    return sha256(data.encode("utf8")).hexdigest()


def _path(root):
    return Path(root) / "hieu_chuan" / "bang_ga.json"


def _turning_data(key):
    """Chỉ dùng số đo đã lưu khi khớp xe, cấu hình và firmware."""
    from autopark.storage.scenario_store import CONFIGS_DIR
    if not key:
        return None
    try:
        data = json.loads((CONFIGS_DIR / "fsd_turning_radius.json").read_text(encoding="utf8"))
        if not isinstance(data, dict) or data.get("version") != 1 or data.get("vehicle_key") != key:
            return None
        return data
    except (OSError, ValueError, OverflowError):
        return None


def _gains(key, field, minimum):
    data = _turning_data(key)
    values = data.get(field) if data else None
    if isinstance(values, dict):
        pair = (values.get("left"), values.get("right"))
        if all(type(v) in (float, int) and minimum <= v <= 1. for v in pair):
            return pair
    return None


def reverse_gains(key):
    """Hệ số đáp ứng độ cong lùi ban đầu theo thứ tự trái, phải."""
    return _gains(key, "reverse_gain", .55)


def forward_gains(key):
    """Hệ số đáp ứng độ cong tiến của đúng xe theo thứ tự trái, phải."""
    return _gains(key, "forward_gain", .45)


def planning_radius(key, *, reverse_left=False):
    """Giới hạn hình học của đúng xe. Không dùng làm bảng ga hoặc góc servo."""
    data = _turning_data(key)
    if data:
        radius = data.get("min_planning_radius_m")
        if type(radius) in (float, int) and math.isfinite(radius) and radius > 0:
            larger = data.get("reverse_left_radius_m")
            if reverse_left and type(larger) in (float, int) and math.isfinite(larger):
                return max(radius, larger)
            return radius
    return None


def load_rolling(key):
    """Chỉ đọc trước START. Mỗi bản ghi thuộc một xe và một nhóm góc."""
    from math import isfinite, radians
    from autopark.control.drive_profile import RollingMap
    from autopark.storage.scenario_store import CONFIGS_DIR
    try:
        data = json.loads((CONFIGS_DIR/"rolling_measured.json").read_text("utf8"))
        if not key or data["version"] != 1 or data["vehicle_key"] != key:
            return None
        points = tuple(DrivePoint(**row) for row in data["points"])
        coast = tuple((row["file"],row["speed_mps"],radians(row["steer_deg"]),
                       .01*row["applied_pct"],row["travel_m"]) for row in data["coast"])
        if (not 0 < len(points) <= 128 or len(coast)>512
                or any(not isinstance(name,str) or not all(map(isfinite,(v,a,u,x)))
                       or not (0.<abs(v)<=.24 and abs(a)<=radians(26) and 0.<u<=.70 and 0.<x<.50)
                       for name,v,a,u,x in coast)):
            return None
        return RollingMap(points,coast)
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return None


def load_profile(root, key):
    """Đọc một lần trước START. Dữ liệu cũ hoặc hỏng giữ nguyên bộ điều khiển gốc."""
    try:
        data = json.loads(_path(root).read_text(encoding="utf8"))
        if (not isinstance(data, dict) or data.get("version") != 1
                or data.get("vehicle") != key or data.get("source") != "SshSerialPort"):
            return None
        return DriveProfile(tuple(DrivePoint(**row) for row in data["points"]), data.get("steering_gain"))
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return None


def record_profile(trial_path, data):
    """Trả số điểm cho các công cụ chỉ cần kiểm số lượng."""
    return len(save_measured_profile(trial_path, data).points)


def save_measured_profile(trial_path, data) -> DriveProfile:
    return save_calibration(trial_path, data).profile


def save_calibration(trial_path, data) -> CalibrationFit:
    """Chỉ công bố sau khi nhật ký đã lưu, bo xác nhận ga 0 và C1 tới đúng đích."""
    ack = data.get("disarm_evidence", {})
    end = data.get("final_estimate") or {}
    last_stop = data.get("end_stop_seq")
    moves = [row for row in data.get("commands", ()) if row["kind"] == "TRACK" and row.get("sent")]
    directions = []
    for row in moves:
        speed = row.get("target_speed_mps", 0)
        if speed and (not directions or speed * directions[-1] < 0):
            directions.append(1 if speed > 0 else -1)
    if (not data.get("calibration_course") or data.get("transport") != "SshSerialPort"
            or data.get("firmware") != "1.13" or not data.get("esp32_via_pi")
            or not data.get("vehicle_key") or data.get("outcome") != "COMPLETED"
            or not end.get("within_goal_and_stopped") or data.get("profile_loaded")
            or tuple(data.get("leg_directions", ())) not in ((1, -1), (-1, 1))
            or not data.get("neutral_confirmed") or not data.get("disarm_ack")
            or type(last_stop) is not int or not ack.get("ack")
            or not ack.get("sequences") or ack["sequences"][0] != (last_stop + 1) % 65536
            or ack.get("ack_seq") not in ack["sequences"]
            or ack.get("board_state") != "DISARMED" or ack.get("effort") != 0 or ack.get("fault") != 0
            or not ack.get("ack_t", 0) < ack.get("telemetry_t", -1) <= ack.get("deadline", -1)
            or directions != list(data["leg_directions"]) or any(row.get("pose_simulated") != 0 for row in moves)):
        raise ValueError("Thiếu xác nhận kết thúc bài hiệu chuẩn trên xe")
    result = fit_calibration(data["localization"], data["motor_feedback"], data.get("control_trace", ()),
                             wheelbase_m=data.get("wheelbase_m"))
    profile = result.profile
    doc = dict(version=1, source=data["transport"], vehicle=data["vehicle_key"],
               trial=trial_path.name, points=[asdict(p) for p in profile.points],
               steering_gain=profile.steering_gain, steering_delay_ms=result.steering_delay_ms,
               steering_issue=result.steering_issue)
    path = _path(trial_path.parent)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix("." + uuid4().hex + ".partial")
    try:
        tmp.write_text(json.dumps(doc, indent=2, allow_nan=False), encoding="utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return result
