"""Kiểm độ ổn định đồng thời 4 camera, C1 và ESP32, chỉ đọc qua Pi.

Không ARM, không mở thiết bị nếu có phiên khác giữ cổng (probe chỉ đọc). Không ghi ảnh;
có thể lưu bản quét C1 nếu yêu cầu. Số mẫu không thay cho nghiệm thu hiệu chuẩn hoặc xe thật.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import statistics
import subprocess
import time

from autopark.application.sensor_monitor import SensorMonitor, sensor_keys
from autopark.transport.vehicle_io import SPEED_SOURCE_UNKNOWN
from autopark.perception.paths import atomic_write_json
from autopark.rig.remote_view_link import RemoteSensorLink, _host_name


PROBE_SOURCE = '''
import glob,json,os,subprocess
from serial.tools import list_ports
ports = list(list_ports.comports())
def matching(v,p):
    return [d.device for d in ports if (d.vid,d.pid)==(v,p)]
esp=matching(0x303a,0x1001); lidar=matching(0x10c4,0xea60)
video=sorted(glob.glob('/dev/video*'))
busy={}
for path in esp+lidar+video:
    result=subprocess.run(['fuser',path],capture_output=True,text=True)
    if result.returncode == 0: busy[path]=result.stdout.strip() or 'busy'
    elif result.returncode != 1 or result.stderr.strip():
        raise RuntimeError('fuser could not verify '+path+': '+result.stderr.strip())
power=subprocess.check_output(['vcgencmd','get_throttled'],text=True).strip()
kernel=subprocess.run(['dmesg'],capture_output=True,text=True)
health={'available':kernel.returncode==0}
if health['available']:
    lines=kernel.stdout.splitlines()
    health.update(boot_id=open('/proc/sys/kernel/random/boot_id').read().strip(),
        undervoltage_events=sum('Undervoltage detected' in s for s in lines),
        usb_overcurrent_events=sum('over-current change' in s for s in lines),
        usb_disconnect_events=sum('USB disconnect' in s for s in lines),
        recent=[s for s in lines if any(word in s for word in
            ('Undervoltage detected','Voltage normalised','over-current change','USB disconnect'))][-12:])
print(json.dumps({'hostname':os.uname().nodename,'esp32':esp,'lidar':lidar,'video_nodes':video,
                  'busy':busy,'power_flags':int(power.split('=')[1],16),'kernel_health':health}),flush=True)
'''


def probe_pi(host: str) -> dict:
    """Chỉ đọc tên thiết bị/phần tải nguồn/cổng đang dùng. Không quét mạng hay mở cảm biến."""
    host = _host_name(host)
    command = ["ssh", "-T", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", "-o", "HostKeyAlias=10.12.194.1",
               "-o", "StrictHostKeyChecking=yes", f"xe@{host}", "python3", "-u", "-"]
    try:
        p = subprocess.run(command, input=PROBE_SOURCE, text=True, capture_output=True, timeout=12)
        if p.returncode:
            raise OSError(p.stderr.strip() or f"SSH probe failed ({p.returncode})")
        data = json.loads(p.stdout)
        if not isinstance(data, dict):
            raise ValueError("Probe không trả đối tượng JSON")
        data["ok"] = True
        return data
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"ok": False, "error": str(exc)}


def probe_problems(data: dict) -> list[str]:
    if not data.get("ok"):
        return [data.get("error", "Chưa kết nối Pi")]
    problems = []
    if len(data.get("esp32", [])) != 1 or len(data.get("lidar", [])) != 1:
        problems.append("Cần đúng một ESP32 và một C1 theo USB ID")
    if not data.get("video_nodes"):
        problems.append("Không có nút camera; chưa mở thử thiết bị")
    if data.get("busy"):
        problems.append("Có thiết bị đang được dùng; không mở lại/không đóng phiên khác")
    power = data.get("power_flags")
    if type(power) is not int or power & 0xffff:
        problems.append("Nguồn Pi thiếu áp/throttle hiện tại hoặc chưa biết")
    return problems


def _streams_ready(metrics: dict, sensor, camera_count=4) -> bool:
    return (metrics["status"] == "live" and len(metrics["sources"]) == camera_count + 1 and
            all(v["count"] > 0 for v in metrics["sources"].values()) and sensor.total > 0 and not sensor.error)


def power_observation(before: dict, after: dict) -> dict:
    """Detect a transient power/USB failure even when the final voltage has recovered.

    Existing history bits alone do not fail a new observation. Kernel event counters
    detect recurrence when the historical bits were already set before the run.
    """
    result = {"ok": True, "problems": [], "kernel_compared": False}
    old, new = before.get("power_flags"), after.get("power_flags")
    if not after.get("ok") or type(old) is not int or type(new) is not int:
        result["problems"].append("Không xác minh được nguồn Pi sau lượt đo")
    else:
        result["new_history_flags"] = (new & ~old) & 0xffff0000
        if new & 0xffff:
            result["problems"].append(f"Pi đang báo lỗi nguồn/throttle: {new:#x}")
        if result["new_history_flags"]:
            result["problems"].append(f"Phát sinh cờ nguồn/throttle trong lượt đo: {result['new_history_flags']:#x}")
    a, b = before.get("kernel_health", {}), after.get("kernel_health", {})
    if a.get("available") and b.get("available"):
        if not a.get("boot_id") or a["boot_id"] != b.get("boot_id"):
            result["problems"].append("Pi đã khởi động lại hoặc không xác minh được boot ID")
        else:
            result["kernel_compared"] = True
            result["new_events"] = {}
            for key in ("undervoltage_events", "usb_overcurrent_events", "usb_disconnect_events"):
                delta = b.get(key, 0) - a.get(key, 0)
                result["new_events"][key] = delta
                if delta > 0:
                    result["problems"].append(f"Kernel ghi thêm {delta} sự kiện {key}")
                elif delta < 0:
                    result["problems"].append(f"Nhật ký kernel thay đổi; không xác minh được {key}")
    result["ok"] = not result["problems"]
    return result


def _sample_speed_source(samples) -> str:
    sources = {getattr(s, "speed_source", SPEED_SOURCE_UNKNOWN) for s in samples}
    return next(iter(sources)) if len(sources) == 1 else SPEED_SOURCE_UNKNOWN


def _readings(samples) -> dict:
    result = {}
    for i, name in enumerate(sensor_keys(_sample_speed_source(samples))):
        rows = [s.readings[i] for s in samples]
        values = [r.value for r in rows if r.value is not None and math.isfinite(r.value)]
        known = [r for r in rows if r.health is not None]
        reported = sum((r.value is not None and math.isfinite(r.value)) or r.health is True for r in rows)
        result[name] = {"records": len(rows), "numeric": len(values), "valid": sum(r.valid for r in rows),
                        "min": min(values) if values else None, "max": max(values) if values else None,
                        "std": statistics.pstdev(values) if values else None,
                        "unit": rows[-1].unit if rows else "", "health_known": len(known),
                        "healthy": sum(r.health is True for r in known), "reported": reported,
                        "reported_fraction": reported/len(rows) if rows else 0.0}
    return result


def run_soak(host: str, out: Path, *, duration_s=120.0, record_lidar=False, camera_count=4,
             probe=probe_pi, link_factory=RemoteSensorLink, monitor_factory=SensorMonitor,
             clock=time.monotonic, sleep=time.sleep, startup_s=25.0) -> dict:
    if not math.isfinite(duration_s) or not 2 <= duration_s <= 300:
        raise ValueError("Thời gian đo 2–300 giây")
    if type(camera_count) is not int or camera_count not in (1, 4):
        raise ValueError("Chỉ hỗ trợ đo 1 hoặc 4 camera")
    out = Path(out)
    if out.exists():
        raise ValueError(f"Không ghi đè thư mục {out}")
    out.mkdir(parents=True)
    pre = probe(host)
    report = {"kind": "read_only_system_soak", "host": host, "requested_s": duration_s,
              "camera_count": camera_count, "probe_before": pre,
              "completed": False, "observation_ok": False, "actuation": False,
              "note": "Không ARM; không ghi ảnh; kiểm liên lạc/nguồn, không xác nhận gá hoặc khả năng chạy xe."}
    problems = probe_problems(pre)
    if problems:
        report.update(blocked=True, problems=problems)
        atomic_write_json(out / "system_soak.json", report)
        return report
    link = link_factory(host, camera_count=camera_count, check_esp32=False, duration_s=duration_s+startup_s+5)
    monitor = monitor_factory(host, "main")
    start = None
    start_streams = None
    start_sensor = None
    samples = ()
    end_streams = end_sensor = None
    recording = None
    error = ""
    try:
        link.start()
        monitor.start()
        deadline = clock()+startup_s
        while clock() < deadline:
            metrics, telemetry = link.measurements(), monitor.snapshot()
            if metrics["status"] in ("error", "ended", "stopped") or telemetry.error:
                error = metrics["detail"] if metrics["status"] in ("error", "ended", "stopped") else telemetry.error
                break
            if _streams_ready(metrics, telemetry, camera_count):
                start = clock()
                start_streams, start_sensor = metrics, telemetry
                break
            sleep(.1)
        if start is None and not error:
            error = f"Không đủ {camera_count} camera, C1 và ESP32 cùng sẵn trong thời gian chờ"
        if start is not None:
            if record_lidar:
                recording = link.start_lidar_recording(out / "lidar_overlap.npz",
                    meta={"soak_read_only": True, "stationary_not_independently_verified": True}, cameras=False)
            deadline = start + duration_s
            while clock() < deadline:
                metrics, telemetry = link.measurements(), monitor.snapshot()
                if metrics["status"] != "live" or telemetry.error or not monitor.running:
                    error = f"Mất luồng: {metrics['detail']} / {telemetry.error}"
                    break
                sleep(min(.2, max(0, deadline-clock())))
            end = clock()
            end_streams, end_sensor = link.measurements(), monitor.snapshot()
            samples = tuple(s for s in monitor.samples_since(start) if s.at <= end)
            report["overlap_s"] = end-start
            report["completed"] = (not error and end-start >= duration_s-.05 and end_streams["status"] == "live" and
                                   not end_sensor.error)
    except Exception as exc:
        error = str(exc) or type(exc).__name__
    finally:
        if record_lidar:
            try:
                link.stop_lidar_recording()
            except (OSError, ValueError) as exc:
                error = error or str(exc)
        monitor.stop()
        monitor.join(6)
        link.close()
    if start_streams is not None and end_streams is not None:
        report["streams"] = {}
        for name, current in end_streams["sources"].items():
            before = start_streams["sources"][name]
            n = current["count"]-before["count"]
            report["streams"][name] = {**current, "overlap_count": n,
                "overlap_rate_hz": n/report["overlap_s"] if report["overlap_s"] else None,
                "overlap_sequence_gaps": current["sequence_gaps"]-before["sequence_gaps"]}
        report["stream_metadata"] = {"start": end_streams.get("start"), "end": end_streams.get("end")}
        report["esp32"] = {"overlap_count": len(samples), "rate_hz": len(samples)/report["overlap_s"] if report["overlap_s"] else None,
            "missed": end_sensor.missed-start_sensor.missed, "malformed": end_sensor.malformed-start_sensor.malformed,
            "resets": end_sensor.resets-start_sensor.resets, "board": end_sensor.board,
            "speed_source": _sample_speed_source(samples),
            "age_s": end_sensor.age, "max_gap_s": max((b.at-a.at for a,b in zip(samples,samples[1:])), default=0),
            "readings": _readings(samples)}
        report["lidar_recording"] = str(recording) if recording is not None else None
        report["criteria"] = {"camera_min_hz": 5, "lidar_min_hz": 8, "esp32_min_hz": 15,
                              "camera_lidar_max_gap_s": .5, "esp32_max_gap_s": .3,
                              "sensor_reported_fraction_min": .95,
                              "note": "Gap camera/C1 tính từ lúc stream bắt đầu tới cuối, gồm warmup sau mẫu đầu; có thể bảo thủ. Số hoặc health khỏe không thay cho gá/hiệu chuẩn."}
        streams_ok = all(v["overlap_rate_hz"] is not None and v["overlap_rate_hz"] >= (8 if name == "lidar" else 5)
                         and v["max_receive_gap_s"] <= .5
                         and v["age_since_receive_s"] is not None and v["age_since_receive_s"] <= .5
                         for name,v in report["streams"].items())
        esp = report["esp32"]
        report["all_sensors_reported"] = all(r["reported"] > 0 for r in esp["readings"].values())
        report["all_sensors_continuous"] = all(r["reported_fraction"] >= .95 for r in esp["readings"].values())
        # Criteria are for observation only, never permission to drive.
        report["observation_ok"] = (report["completed"] and not error and all(v["overlap_count"] > 0 and
            v["age_since_receive_s"] is not None and v["age_since_receive_s"] <= 0.5 for v in report["streams"].values()) and
            streams_ok and esp["rate_hz"] is not None and esp["rate_hz"] >= 15 and esp["max_gap_s"] <= .3 and
            end_sensor.age is not None and end_sensor.age <= 0.5 and
            esp["missed"] == esp["malformed"] == esp["resets"] == 0 and report["all_sensors_continuous"] and
            all(s.state == "DISARMED / NONE" for s in samples))
    report["error"] = error
    report["probe_after"] = probe(host)
    report["power_observation"] = power_observation(pre, report["probe_after"])
    if not report["power_observation"]["ok"]:
        report["observation_ok"] = False
    atomic_write_json(out / "system_soak.json", report)
    return report


def main(argv=None):
    from autopark.power_throttling import apply_ecoqos_policy, ecoqos_state
    apply_ecoqos_policy("application.system_soak")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pi", required=True)
    parser.add_argument("--giay", type=float, default=120)
    parser.add_argument("--ghi-lidar", action="store_true")
    parser.add_argument("--camera-count", type=int, choices=(1, 4), default=4,
                        help="4: cả cụm; 1: tách kiểm camera trước cùng C1/ESP32")
    parser.add_argument("--out", type=Path, default=None)
    a = parser.parse_args(argv)
    out = a.out or Path("runs") / ("system_soak_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    report = run_soak(a.pi, out, duration_s=a.giay, record_lidar=a.ghi_lidar, camera_count=a.camera_count)
    report["ecoqos"] = ecoqos_state()
    atomic_write_json(out / "system_soak.json", report)
    print(out, "Đã đo đủ" if report["completed"] else "Chưa đo đủ", "Quan sát đạt" if report["observation_ok"] else "Chưa đạt/không kết luận")
    return 0 if report["observation_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
