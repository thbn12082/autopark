"""Read-only calibration capture and offline measurement reports.

Capture sends only HELLO/PING through MonitorPort. Analysis never changes
firmware, mounts or readiness; proposed constants need independent repeats.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import statistics
import time

from autopark.transport.protocol import State


def number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}: cần số hữu hạn")
    if positive and value <= 0:
        raise ValueError(f"{name}: phải > 0")
    return float(value)


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")


def validate_rows(rows):
    """Strict board-clock series. No interpolation across gaps/reset/bad state."""
    unique, times, previous = [], [], None
    for row in rows:
        seq, ms = row.get("sequence"), row.get("device_time_ms")
        if (type(seq) is not int or not 0 <= seq <= 65535
                or type(ms) is not int or not 0 <= ms <= 0xffffffff):
            raise ValueError("Số thứ tự/đồng hồ bo không hợp lệ")
        if previous is not None and seq == previous["sequence"]:
            if row != previous:
                raise ValueError("Khung trùng số thứ tự nhưng nội dung khác")
            continue
        if row.get("state") != int(State.DISARMED) or row.get("fault") != 0:
            raise ValueError("Hiệu chuẩn đẩy tay cần DISARMED, không lỗi bo")
        for field in ("speed_ref_mps", "effort"):
            if number(row.get(field), field) != 0:
                raise ValueError("Có ga/tham chiếu tốc độ trong lượt đo chỉ đọc")
        stamp = row.get("stamp", {})
        if stamp.get("valid") is not True:
            raise ValueError("Dấu thời gian khung không hợp lệ")
        number(stamp.get("t"), "stamp.t")
        if previous is None:
            times.append(0.)
        else:
            delta_seq = (seq-previous["sequence"]) & 0xffff
            dt = ((ms-previous["device_time_ms"]) & 0xffffffff)/1000.
            if not 0 < delta_seq < 0x8000 or not 0 < dt <= .3:
                raise ValueError("Mất mẫu, đảo thứ tự hoặc bo reset; đo lại")
            times.append(times[-1]+dt)
        unique.append(row)
        previous = row
    if len(unique) < 10 or times[-1] < .5:
        raise ValueError("Chưa đủ mẫu/thời gian đo")
    return unique, times


def integrate(values, times):
    signed = total = 0.
    for a, b, ta, tb in zip(values, values[1:], times, times[1:]):
        dt = tb-ta
        signed += .5*(a+b)*dt
        # Integrate |v| across a zero crossing, rather than cancelling travel.
        total += (.5*(a*a+b*b)/(abs(a)+abs(b))*dt if a*b < 0 else .5*(abs(a)+abs(b))*dt)
    return signed, total


def wheel_report(rows, *, signed_distance_m, um_per_rev, direction):
    reference = number(signed_distance_m, "signed_distance_m")
    if abs(reference) < .2:
        raise ValueError("Dùng mốc đo ít nhất 0,20 m; ưu tiên 1 m")
    if type(um_per_rev) is not int or um_per_rev <= 0 or type(direction) is not int or direction not in (-1, 1):
        raise ValueError("Cần UM_PER_REV dương và DIRECTION ±1 đang nạp trên bo")
    rows, times = validate_rows(rows)
    speeds = [number(r.get("speed_mps"), "speed_mps") for r in rows]
    # Require visible standstill before/after the push; exclude clipped runs.
    edge = [v for v, t in zip(speeds, times) if t <= .2 or t >= times[-1]-.2]
    if any(abs(v) > .005 for v in edge):
        raise ValueError("Thiếu đoạn đứng yên trước/sau phép đẩy; đo lại đủ hành trình")
    signed, travelled = integrate(speeds, times)
    if abs(signed) < .05:
        raise ValueError("Chưa đo đủ chuyển động MT6701")
    if travelled > abs(signed)*1.05:
        raise ValueError("Có đổi chiều trong phép đo; tách lượt tiến và lùi")
    scale = abs(reference/signed)
    return dict(kind="wheel_distance", measurement_valid=True, ready=False,
                measured_signed_m=signed, measured_travel_m=travelled, reference_signed_m=reference,
                scale_factor=scale, proposed_um_per_rev=round(um_per_rev*scale),
                proposed_direction=direction if reference*signed > 0 else -direction,
                frames=len(rows), duration_s=times[-1],
                note="Đề xuất từ một lượt; đối chiếu ≥3 lượt mỗi chiều và lượt kiểm độc lập. Không tự áp dụng.")


def tof_report(rows, *, index, reference_mm):
    reference = number(reference_mm, "reference_mm", positive=True)
    if type(index) is not int or not 0 <= index <= 3:
        raise ValueError("Chỉ số ToF phải 0..3")
    rows, times = validate_rows(rows)
    values = []
    for row in rows:
        health, ranges = row.get("tof_healthy"), row.get("tof_m")
        if not isinstance(health, (list, tuple)) or len(health) != 4 or health[index] is not True:
            raise ValueError("ToF chưa có health khỏe ở mọi mẫu")
        if not isinstance(ranges, (list, tuple)) or len(ranges) != 4:
            raise ValueError("Thiếu bốn kênh ToF")
        mm = number(ranges[index], "tof_m")*1000
        if not 40 <= mm < 1300:
            raise ValueError("Có mẫu ngoài vùng đo 40–1300 mm")
        values.append(mm)
    mean = statistics.fmean(values)
    return dict(kind="tof_distance", measurement_valid=True, ready=False, index=index,
                reference_mm=reference, mean_mm=mean, bias_mm=mean-reference,
                stddev_mm=statistics.pstdev(values), min_mm=min(values), max_mm=max(values),
                frames=len(values), duration_s=times[-1],
                note="Mốc đo từ mắt cảm biến. Đối chiếu nhiều khoảng cách; không suy tọa độ/hướng gá từ phép này.")


def imu_report(rows, *, signed_angle_deg):
    reference = number(signed_angle_deg, "signed_angle_deg")
    if abs(reference) < 30:
        raise ValueError("Dùng góc chuẩn ít nhất 30°, ưu tiên ±90°")
    rows, times = validate_rows(rows)
    rates = [number((r.get("imu") or {}).get("gyro_z_rad_s"), "gyro_z_rad_s") for r in rows]
    boundary = [v for v, t in zip(rates, times) if t <= .2 or t >= times[-1]-.2]
    if any(abs(v) > math.radians(3) for v in boundary):
        raise ValueError("Thiếu đoạn đứng yên trước/sau góc quay chuẩn")
    integrated, travel = integrate(rates, times)
    measured = math.degrees(integrated)
    return dict(kind="imu_rotation", measurement_valid=True, ready=False,
                reference_deg=reference, measured_deg=measured, error_deg=measured-reference,
                sign_matches=reference*measured > 0, angular_travel_deg=math.degrees(travel),
                frames=len(rows), duration_s=times[-1],
                note="Tích phân gyro Z chỉ đối chiếu trục/dấu; không tự chỉnh hệ số hoặc xác nhận yaw tuyệt đối.")


def collect_readonly(io, seconds, emit, *, clock=time.monotonic, sleep=time.sleep):
    """Caller supplies a wire-filtered SensorTelemetryIO, never an armed link."""
    seconds = number(seconds, "seconds", positive=True)
    if seconds > 120:
        raise ValueError("Mỗi lượt chỉ đọc tối đa 120 s")
    hello = io.connect(timeout_s=4.)
    if hello.state != State.DISARMED or hello.speed_source != "mt6701":
        raise ValueError("Cần firmware MT6701 ở DISARMED")
    # Khung dở lúc mở cổng có thể tạo CRC trước HELLO; giữ tổng đó để truy vết,
    # chỉ tính phần tăng thêm vào cửa sổ thu. Các lỗi phiên/mất số vẫn giữ toàn bộ.
    startup_parser_errors = io.parser.stats.errors
    start, latest, count = clock(), clock(), 0
    while clock()-start < seconds:
        if io.now()-io.last_tx_time >= .2:
            io.ping()
        for frame in io.poll(block=False):
            row = asdict(frame)
            emit(row)
            count += 1
            latest = clock()
            if frame.state != State.DISARMED or frame.fault != 0 or frame.speed_ref_mps != 0 or frame.effort != 0:
                raise ValueError("Bo không còn ở trạng thái đo chỉ đọc; dừng thu")
        if clock()-latest > 1.:
            raise ValueError("Quá 1 s không có telemetry mới")
        sleep(.005)
    if count < 10:
        raise ValueError("Chưa đủ 10 mẫu")
    return dict(hello=asdict(hello), speed_source=hello.speed_source, frames=count,
                parser_errors=io.parser.stats.errors-startup_parser_errors,
                parser_errors_total=io.parser.stats.errors, startup_parser_errors=startup_parser_errors,
                parser_errors_scope='after_handshake', bad_values=io.stats.bad_values,
                link_errors=io.stats.link_errors, missed_messages=io.stats.device_messages_missed)


def capture(args):
    from autopark.application.sensor_monitor import MonitorPort, SensorMonitor, SensorTelemetryIO
    from autopark.transport.tof_channels import IDENTITY_ORDER, load_channel_order
    seconds = number(args.seconds, "seconds", positive=True)
    if seconds > 120:
        raise ValueError("Mỗi lượt tối đa 120 s")
    args.out.mkdir(parents=True, exist_ok=False)
    meta = dict(schema_version=1, complete=False, physical_capture=True,
                commands_allowed=["HELLO", "PING"], ready=False, error="", seconds=seconds)
    io = port = None
    try:
        if args.pi:
            port = SensorMonitor._open_pi(args.pi)
            port.wait_ready()
        else:
            import serial
            port = serial.Serial(args.port, 115200, timeout=.005, write_timeout=.1)
        order = IDENTITY_ORDER if getattr(args, 'raw_tof', False) else load_channel_order()
        io = SensorTelemetryIO(MonitorPort(port, binary=True), telemetry_timeout_s=.5, tof_channel_order=order,
                               telemetry_period_ms=getattr(args, 'telemetry_period_ms', 50))
        meta.update(tof_logical_to_wire=list(order), tof_order='wire' if getattr(args, 'raw_tof', False) else 'canonical')
        time.sleep(3.)  # USB may reset ESP32; leave it time to boot before HELLO.
        with (args.out/"telemetry.jsonl").open("x", encoding="utf-8") as stream:
            meta.update(collect_readonly(io, seconds,
                lambda row: stream.write(json.dumps(row, allow_nan=False)+"\n")))
        meta["complete"] = True
    except BaseException as exc:
        meta["error"] = str(exc) or type(exc).__name__
        raise
    finally:
        try:
            if io is not None:
                io.close()  # close transport only; no ARM/COMMAND/DISARM
            elif port is not None:
                port.close()
        finally:
            raw = args.out/"telemetry.jsonl"
            if raw.exists():
                meta["telemetry_sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
            write_json(args.out/"capture.json", meta)


def analyse(folder, measurement):
    folder = Path(folder)
    meta = json.loads((folder/"capture.json").read_text(encoding="utf-8"))
    raw = folder/"telemetry.jsonl"
    if meta.get("complete") is not True or meta.get("physical_capture") is not True or meta.get("error"):
        raise ValueError("Lượt thu chưa hoàn tất hoặc không phải dữ liệu vật lý")
    if meta.get("speed_source") != "mt6701":
        raise ValueError("Nguồn đo không phải MT6701")
    if 'parser_errors_scope' in meta:
        values = [meta.get(k) for k in ('parser_errors_total','startup_parser_errors','parser_errors')]
        if (meta['parser_errors_scope'] != 'after_handshake' or
                any(type(v) is not int or v < 0 for v in values) or values[0]-values[1] != values[2]):
            raise ValueError('Bộ đếm lỗi khởi tạo/thu không nhất quán')
    if any(meta.get(key) != 0 for key in ("parser_errors", "bad_values", "link_errors", "missed_messages")):
        raise ValueError("Lượt thu có lỗi/mất khung; không suy hệ số hiệu chuẩn")
    if hashlib.sha256(raw.read_bytes()).hexdigest() != meta.get("telemetry_sha256"):
        raise ValueError("Hash telemetry không khớp lượt thu")
    rows = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines()]
    if len(rows) != meta.get("frames"):
        raise ValueError("Số mẫu không khớp metadata")
    kind = measurement.get("kind")
    if kind == "wheel_distance":
        result = wheel_report(rows, signed_distance_m=measurement.get("signed_distance_m"),
                              um_per_rev=measurement.get("current_um_per_rev"), direction=measurement.get("current_direction"))
    elif kind == "tof_distance":
        result = tof_report(rows, index=measurement.get("index"), reference_mm=measurement.get("reference_mm"))
    elif kind == "imu_rotation":
        result = imu_report(rows, signed_angle_deg=measurement.get("signed_angle_deg"))
    else:
        raise ValueError("kind phải wheel_distance, tof_distance hoặc imu_rotation")
    if not isinstance(measurement.get("reference_evidence"), str) or not measurement["reference_evidence"].strip():
        raise ValueError("Thiếu mô tả mốc đo thực: reference_evidence")
    result.update(capture_sha256=meta["telemetry_sha256"], reference_evidence=measurement["reference_evidence"],
                  firmware_version=meta.get("hello", {}).get("firmware_version"))
    return result


def main(argv=None):
    from autopark.power_throttling import apply_ecoqos_policy
    apply_ecoqos_policy("application.calibration")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    record = sub.add_parser("capture")
    source = record.add_mutually_exclusive_group(required=True)
    source.add_argument("--pi")
    source.add_argument("--port")
    record.add_argument("--seconds", type=float, default=20.)
    record.add_argument("--out", type=Path, required=True)
    record.add_argument("--raw-tof", action="store_true", help="Giữ nguyên thứ tự kênh trên dây để dò vị trí ToF")
    record.add_argument('--telemetry-period-ms', type=int, choices=(20,50), default=50,
                        help='Nhịp yêu cầu trong HELLO; vẫn chỉ gửi HELLO/PING')
    report = sub.add_parser("analyse")
    report.add_argument("capture", type=Path)
    report.add_argument("measurement", type=Path)
    report.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "capture":
            capture(args)
        else:
            result = analyse(args.capture, json.loads(args.measurement.read_text(encoding="utf-8")))
            write_json(args.out, result)
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"Chưa có kết quả hiệu chuẩn: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
