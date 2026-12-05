r"""Kiểm tra trước khi chạy xe thật (thêm 30/11/2026): một lệnh, một bảng ĐẠT / CHƯA / CẢNH BÁO.

    .venv\Scripts\python.exe -X utf8 -m autopark.application.preflight --pi 10.12.194.1 --ban-do runs\lidar_maps\<ngay>_<ten>
    .venv\Scripts\python.exe -X utf8 -m autopark.application.preflight --port COM5
    .venv\Scripts\python.exe -X utf8 -m autopark.application.preflight --mo-phong          # thử công cụ, không cần xe

Xe đứng yên, bánh trên sàn hoặc nhấc lên, KHÔNG ARM (công cụ chỉ HELLO và PING, không gửi lệnh chạy). Kiểm:

- bo: liên lạc, trạng thái, khoảng hở telemetry (Wi-Fi), giới hạn bo so với cấu hình xe;
- cảm biến: nguồn tốc độ MT6701 hoặc encoder quang (và chế độ chỉ đo / vòng kín), góc lái, IMU BNO085, từng VL53L1X;
- định vị: các chốt của configs/dinh_vi_lidar_v0.json (hướng gá C1, p04, DV-2, DV-1), bản đồ sa bàn.

Mã thoát 0 khi không còn mục CHƯA (cảnh báo vẫn có thể còn), 1 khi còn, 2 khi không kết nối được.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
from pathlib import Path
import sys
import time

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_VEHICLE = PROJECT / "configs" / "vehicle_measured.json"
OK, MISSING, WARN = "ĐẠT", "CHƯA", "CẢNH BÁO"
from autopark.safety.tof_guard import NAMES as TOF_NAMES   # #3, #4 ở hai góc đuôi (configs/tof_mounts_v1.json)
MIN_FRAMES = 10
STILL_SPEED_MPS = 0.02
STILL_GYRO_RAD_S = math.radians(3.0)
MAX_GAP_S = 0.30                  # bằng ngưỡng telemetry cũ của LinkParams.for_pi


@dataclass(frozen=True)
class Check:
    group: str
    name: str
    status: str
    detail: str


def _share(frames, predicate) -> float:
    return sum(1 for f in frames if predicate(f)) / len(frames) if frames else 0.0


def board_checks(hello, frames: list, limits=None, *, require_tof_health=False, expected_speed_source=None) -> list[Check]:
    """`hello`: HelloInfo hoặc None; `frames`: VehicleTelemetry đã nhận lúc xe đứng yên; `limits`: LimitsCheck."""
    from autopark.transport.protocol import Fault, State, TelemetryFlag
    from autopark.application.sensor_monitor import SENSOR_NAMES, speed_source_mismatch, tof_reading
    from autopark.transport.vehicle_io import SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL, SPEED_SOURCE_UNKNOWN

    out: list[Check] = []
    if hello is None or len(frames) < MIN_FRAMES:
        out.append(Check("Bo", "Liên lạc", MISSING,
                         "không nhận được HELLO_ACK" if hello is None else f"chỉ {len(frames)} khung telemetry"))
        return out
    out.append(Check("Bo", "Liên lạc", OK, f"firmware {hello.firmware_version}, {len(frames)} khung telemetry"))
    if getattr(hello, "sensor_only", False):
        out.append(Check("Bo", "Chế độ firmware", MISSING, "Firmware optical 1.2 chỉ đo, không PWM; chưa cho ARM/START"))
    last = frames[-1]
    if last.state == State.FAULT:
        out.append(Check("Bo", "Trạng thái", MISSING, f"FAULT {Fault(last.fault).name}: xóa lỗi trước khi chạy"))
    else:
        out.append(Check("Bo", "Trạng thái", OK, State(last.state).name))
    gaps = [b.stamp.t - a.stamp.t for a, b in zip(frames, frames[1:])]
    worst = max(gaps) if gaps else 0.0
    out.append(Check("Bo", "Khoảng hở telemetry", OK if worst <= MAX_GAP_S else WARN,
                     f"lớn nhất {worst * 1000:.0f} ms" + ("" if worst <= MAX_GAP_S else
                                                          f" > {MAX_GAP_S * 1000:.0f} ms: Wi-Fi yếu, xe sẽ dừng giữa chừng")))
    if limits is not None:
        if limits.risky:
            out.append(Check("Bo", "Giới hạn", MISSING, limits.describe()))
        elif not limits.ok:
            out.append(Check("Bo", "Giới hạn", WARN, limits.describe()))
        else:
            out.append(Check("Bo", "Giới hạn", OK, f"khớp cấu hình xe {limits.vehicle_name}"))

    actual = getattr(hello, "speed_source", SPEED_SOURCE_UNKNOWN)
    if expected_speed_source is not None:
        mismatch = speed_source_mismatch(hello, expected_speed_source)
        out.append(Check("Cảm biến", "Nguồn đo tốc độ", MISSING if mismatch else OK,
                         mismatch or SENSOR_NAMES[expected_speed_source]))
    speed_name = f"Tốc độ ({SENSOR_NAMES[actual]})" if actual in (SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL) else "Tốc độ (nguồn chưa rõ)"
    speed_help = ("kiểm kênh A/B GPIO41/42, gá vòng sọc, quay bánh thử dấu/tỉ lệ" if actual == SPEED_SOURCE_OPTICAL else
                  "lắp, nối I²C 1 (GPIO8/9), kiểm bằng thu_mt6701.py doc" if actual == SPEED_SOURCE_MT6701 else
                  "chưa nhận diện nguồn đo từ HELLO_ACK")
    speeds = [f.speed_mps for f in frames if f.speed_mps is not None and math.isfinite(f.speed_mps)]
    speed_share = len(speeds) / len(frames)
    if speed_share < 0.9 or actual not in (SPEED_SOURCE_MT6701, SPEED_SOURCE_OPTICAL):
        out.append(Check("Cảm biến", speed_name, MISSING, f"có số đo ở {speed_share:.0%} khung: {speed_help}"))
    else:
        closed = bool(last.flags & TelemetryFlag.SPEED_LOOP_CLOSED)
        moving = [v for v in speeds if abs(v) > STILL_SPEED_MPS]
        mean_abs = sum(abs(v) for v in speeds) / len(speeds)
        mode = "vòng kín" if closed else "chỉ đo (chưa đóng vòng tốc độ)"
        if actual == SPEED_SOURCE_OPTICAL:
            mode += "; 0 mm/s không chứng minh dây A/B còn tốt; cần nghiệm thu riêng"
        if mean_abs > STILL_SPEED_MPS or any(f.speed_ref_mps != 0.0 for f in frames):
            out.append(Check("Cảm biến", speed_name, MISSING,
                             f"chưa xác nhận đứng yên: trung bình |v| {mean_abs * 1000:.0f} mm/s hoặc đang có tham chiếu tốc độ; {mode}"))
        elif moving:
            out.append(Check("Cảm biến", speed_name, WARN,
                             f"xe đứng yên mà đo {max(moving, key=abs) * 1000:+.0f} mm/s: nhiễu hay gá lỏng; {mode}"))
        else:
            out.append(Check("Cảm biến", speed_name, OK if closed and not getattr(hello, "sensor_only", False) else WARN, mode))
    steer_share = _share(frames, lambda f: f.steer_rad is not None)
    out.append(Check("Cảm biến", "Góc lái", OK if steer_share >= 0.9 else MISSING,
                     "suy từ xung servo" if steer_share >= 0.9 else "bo không báo: nạp firmware có AP_STEER_FROM_SERVO=1"))
    imu_share = _share(frames, lambda f: f.imu is not None)
    if imu_share < 0.9:
        out.append(Check("Cảm biến", "IMU (BNO085)", WARN,
                         f"có số đo ở {imu_share:.0%} khung (không bắt buộc cho lượt đỗ đầu): kiểm SPI, thu_bno085.py"))
    else:
        spin = max(abs(f.imu.gyro_z_rad_s) for f in frames if f.imu is not None)
        out.append(Check("Cảm biến", "IMU (BNO085)", OK if spin <= STILL_GYRO_RAD_S else WARN,
                         f"quay lớn nhất {math.degrees(spin):.1f}°/s lúc đứng yên"
                         + ("" if spin <= STILL_GYRO_RAD_S else ": chưa hiệu chỉnh xong hay xe bị chạm")))
    for k, name in enumerate(TOF_NAMES):
        raw = [f.tof_m[k] for f in frames if len(f.tof_m) > k and f.tof_m[k] is not None]
        values = [v for v in raw if tof_reading(v * 1000).valid]
        share = len(values) / len(frames)
        if share >= 0.9:
            out.append(Check("Cảm biến", f"VL53L1X {name}", OK, f"{min(values) * 100:.0f} cm"))
        else:
            detail = (f"có số thô {len(raw)/len(frames):.0%} khung, " if raw else "không có số đo, ")
            out.append(Check("Cảm biến", f"VL53L1X {name}", WARN,
                             f"{detail}hợp lệ {share:.0%} khung: ngoài tầm 40–1300 mm hoặc chưa nối; không coi là trống"))
    if require_tof_health or any(getattr(f, "tof_healthy", None) is not None for f in frames):
        if not getattr(hello, "tof_health_supported", False):
            out.append(Check("Cảm biến", "Health ToF", MISSING,
                             "Firmware 1.0 không phân biệt ngoài tầm với mất cảm biến; cần firmware 1.1 và nghiệm thu"))
        else:
            for k, name in enumerate(TOF_NAMES):
                good = _share(frames, lambda f, k=k: getattr(f, "tof_healthy", None) is not None and
                              len(f.tof_healthy) > k and f.tof_healthy[k] is True)
                out.append(Check("Cảm biến", f"Health ToF {name}", OK if good == 1.0 else MISSING,
                                 f"khỏe {good:.0%} khung (độc lập khoảng cách hợp lệ)"))
    return out


def localization_checks(config, map_path=None) -> list[Check]:
    """Chốt của nguồn tư thế LiDAR (`LidarPoseConfig.unmet()`) và bản đồ sa bàn."""
    out = [Check("Định vị", "Chốt bo thật", MISSING, problem) for problem in config.unmet()]
    if not out:
        out.append(Check("Định vị", "Chốt bo thật", OK, "gá đo và đủ bằng chứng p04, DV-2, DV-1"))
    if map_path is None:
        out.append(Check("Định vị", "Bản đồ sa bàn", MISSING, "chưa chỉ bản đồ (--ban-do): dựng bằng lidar.map_builder"))
    else:
        problem = map_problem(map_path)
        out.append(Check("Định vị", "Bản đồ sa bàn", MISSING if problem else OK, problem or str(map_path)))
    return out


def map_problem(path) -> str:
    """Rỗng khi bản đồ dùng được cho phiên đỗ (map_builder, hệ sa bàn, session_ready); không thì lý do."""
    from autopark.lidar.map_builder import SA_BAN_FRAME, read_map_build

    path = Path(path)
    costmap = path / "costmap.json" if path.is_dir() else path
    if not costmap.is_file():
        return f"không có costmap.json ở {path}"
    try:
        block = read_map_build(costmap)
    except (OSError, ValueError) as exc:
        return f"không đọc được: {exc}"
    if not block:
        return "không do lidar.map_builder dựng"
    if block.get("frame") != SA_BAN_FRAME or not block.get("session_ready"):
        return f"hệ {block.get('frame')!r}, chưa neo vào sa bàn (dựng lại với --anchor)"
    return ""


def collect(io, seconds: float, *, step: float = 0.05) -> tuple[object, list]:
    """HELLO rồi nhận telemetry `seconds` giây, PING giữ liên lạc. Không ARM, không gửi lệnh chạy."""
    from autopark.transport.vehicle_io import SimVehicleIO

    hello = io.connect(timeout_s=3.0)
    frames: list = []
    end = io.now() + seconds
    simulated = isinstance(io, SimVehicleIO)
    while io.now() < end:
        io.ping()
        if simulated:
            frames.extend(io.advance(step))
        else:
            deadline = time.perf_counter() + step
            while time.perf_counter() < deadline:
                frames.extend(io.poll(block=False))
                time.sleep(0.005)
    return hello, frames


def render(checks: list[Check]) -> str:
    width = max(len(c.name) for c in checks)
    lines, group = [], None
    for c in checks:
        if c.group != group:
            group = c.group
            lines.append(f"\n{group}")
        lines.append(f"  {c.status:<9} {c.name:<{width}}  {c.detail}")
    missing = sum(c.status == MISSING for c in checks)
    warn = sum(c.status == WARN for c in checks)
    lines.append(f"\n{'SẴN SÀNG' if not missing else 'CHƯA SẴN SÀNG'}: {missing} mục chưa đạt, {warn} cảnh báo.")
    return "\n".join(lines)


def car_like_sim_config():
    """Bo mô phỏng cấu hình như env nạp xe esp32s3_16mb_pwm: góc lái 450 mrad, dốc 1500 mm/s², chỉ đo tốc độ (MT6701),
    góc lái suy từ servo, IMU, chưa có ToF."""
    from dataclasses import replace

    from autopark.transport.vehicle_io import SIM_FIRMWARE_DEFAULT, SimIOConfig, SimSensorConfig
    firmware = replace(SIM_FIRMWARE_DEFAULT, max_steer_mrad=450, max_accel_mm_s2=1500, max_decel_mm_s2=1500,
                       stop_decel_mm_s2=1500, max_effort_permille=250, close_speed_loop=False)
    return SimIOConfig(firmware=firmware, sensors=SimSensorConfig(speed_model="mt6701"))


def main(argv=None) -> int:
    from autopark.power_throttling import apply_ecoqos_policy
    apply_ecoqos_policy("application.preflight")            # trước mọi việc khác (power_throttling.py)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--pi", help="IP hoặc tên Pi (ESP32 cắm USB vào Pi, qua SSH)")
    where.add_argument("--port", help="cổng COM của ESP32 cắm thẳng vào laptop")
    where.add_argument("--mo-phong", action="store_true", help="bo mô phỏng (thử công cụ)")
    parser.add_argument("--ban-do", type=Path, default=None, help="thư mục bản đồ sa bàn (lidar.map_builder)")
    parser.add_argument("--xe", type=Path, default=DEFAULT_VEHICLE, help="cấu hình xe để so giới hạn bo")
    parser.add_argument("--dinh-vi", type=Path, default=None, help="mặc định configs/dinh_vi_lidar_v0.json")
    parser.add_argument("--giay", type=float, default=3.0)
    args = parser.parse_args(argv)

    from autopark.lidar.pose_config import load_lidar_pose_config
    from autopark.storage.scenario_store import load_vehicle_config
    from autopark.transport.vehicle_io import SerialVehicleIO, SimVehicleIO, VehicleIOError

    vehicle = load_vehicle_config(args.xe)
    if args.mo_phong:
        io = SimVehicleIO(vehicle, car_like_sim_config())
    else:
        url = f"ssh://xe@{args.pi}" if args.pi else args.port
        print("Đang kết nối" + (" (gõ mật khẩu Pi nếu được hỏi)" if args.pi else "") + "…", flush=True)
        try:
            io = SerialVehicleIO.open(url, telemetry_timeout_s=0.5)
        except (OSError, ValueError) as exc:
            print(f"Không mở được {url}: {exc}", file=sys.stderr)
            return 2
    try:
        try:
            hello, frames = collect(io, args.giay)
            limits = io.check_limits(vehicle, emit_event=False)
        except VehicleIOError as exc:
            hello, frames, limits = None, [], None
            print(f"Lỗi liên lạc: {exc}", file=sys.stderr)
    finally:
        io.close()
    from autopark.application.sensor_monitor import configured_speed_source, load_readiness, SENSOR_NAMES
    selected_speed = None if args.mo_phong else configured_speed_source()
    checks = board_checks(hello, frames, limits, require_tof_health=not args.mo_phong,
                          expected_speed_source=selected_speed)
    if not args.mo_phong:
        for key, readiness in load_readiness(speed_source=selected_speed).items():
            checks.append(Check("Gá và hiệu chuẩn", SENSOR_NAMES[key], OK if readiness.ready else MISSING,
                                readiness.reason))
    checks += localization_checks(load_lidar_pose_config(args.dinh_vi), args.ban_do)
    print(render(checks))
    return 0 if not any(c.status == MISSING for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
