"""BNO085 (30/11/2026): thư viện chỉ được gọi ở tác vụ riêng (không chặn vòng điều khiển), cấu hình env nạp xe,
hiển thị ở tab Lái tay, công cụ thử bàn. Lõi đổi trục (src/core/imu_bank.cpp) được test trong test/host."""
from __future__ import annotations

import configparser
import math
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import pytest

from autopark.transport.protocol import TelemetryFlag

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "esp32_vehicle"


def _code() -> str:
    return re.sub(r"//[^\n]*", "", (FIRMWARE / "src" / "main.cpp").read_text(encoding="utf-8"))


def _body(code: str, signature: str) -> str:
    start = code.index(signature)
    return code[start:code.index("\n}\n", start)]


def test_library_calls_stay_out_of_the_control_loop():
    """Thư viện Adafruit chờ INT tới 500 ms: chỉ được gọi trong imu_task (lõi 0), không trong read_inputs/loop."""
    code = _code()
    task = _body(code, "void imu_task(void*)")
    for name in ("read_inputs(uint32_t now)", "void loop()"):
        body = _body(code, name)
        assert "bno." not in body and "getSensorEvent" not in body and "begin_SPI" not in body, name
    assert "begin_SPI" in task and "getSensorEvent" in task and "wasReset()" in task
    guard = task.index("digitalRead(AP_IMU_INT) == LOW")
    assert guard < task.index("getSensorEvent")                       # chỉ đọc khi đã có dữ liệu
    assert "vTaskDelay(1)" in task                                    # luôn nhường CPU (watchdog lõi 0)
    assert re.search(r"xTaskCreatePinnedToCore\(imu_task, \"ap_imu\", \d+, nullptr, 1, nullptr, 0\)", code)
    inputs = _body(code, "ap::Inputs read_inputs(uint32_t now)")
    assert re.search(r"portENTER_CRITICAL\(&g_imu_mux\);\s*g_imu\.fill\(now, &in\);", inputs)


def test_car_env_enables_the_imu_with_pinned_libraries():
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    car = ini["env:esp32s3_16mb_pwm"]
    assert "-DAP_IMU_ENABLE=1" in car["build_flags"].split()
    deps = [line.strip() for line in car["lib_deps"].splitlines() if line.strip()]
    assert {"adafruit/Adafruit BNO08x @ 1.2.7", "adafruit/Adafruit BusIO @ 1.17.4",
            "adafruit/Adafruit Unified Sensor @ 1.1.15"} <= set(deps)
    for env in ("esp32s3", "esp32s3_qemu"):
        assert not any("IMU" in flag for flag in ini[f"env:{env}"]["build_flags"].split())


def test_manual_drive_imu_text():
    from autopark.transport.vehicle_io import ImuSample
    from autopark.ui.manual_drive import imu_text
    assert imu_text(None) == "chưa có cảm biến"
    assert imu_text(ImuSample(math.radians(30), 0.25, -0.1)) == "quay +30°/s · tiến +0.25 m/s² · ngang -0.10 m/s²"


def _tele(seq, t_ms, rate_mrad_s):
    flags = int(TelemetryFlag.IMU_VALID) if rate_mrad_s is not None else 0
    return SimpleNamespace(sequence=seq, sample_time_ms=t_ms, gyro_z_mrad_s=rate_mrad_s or 0, flags=flags)


def test_bench_tool_integrates_yaw_and_explains_the_result():
    pytest.importorskip("serial")
    sys.path.insert(0, str(FIRMWARE / "tools"))
    import thu_bno085 as tool
    yaw = tool.YawIntegrator()
    rate = round(math.radians(90) / 2.0 * 1000)                       # 90° trong 2 s
    for k in range(41):
        yaw.update(_tele(k, 50 * k, rate))
        yaw.update(_tele(k, 50 * k, rate))                            # khung đọc lại: không cộng
    assert math.degrees(yaw.angle_rad) == pytest.approx(90.0, abs=0.5)
    yaw.update(_tele(100, 5000, rate))                                # khoảng hở 3 s: không cộng
    assert math.degrees(yaw.angle_rad) == pytest.approx(90.0, abs=0.5) and yaw.valid == 42
    assert "đúng chiều" in tool.verdict(88.0)
    assert "AP_IMU_UP_SIGN=-1" in tool.verdict(-91.0)
    assert "AP_IMU_UP_AXIS" in tool.verdict(5.0)
