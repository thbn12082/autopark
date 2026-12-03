"""4 × VL53L1X (30/11/2026): thứ tự đổi địa chỉ trong main.cpp, cấu hình env nạp xe, hiển thị ở tab Lái tay.
Phần lõi (src/core/tof_bank.cpp: mặt nạ hợp lệ, tuổi số đo) được test trong test/host (test_transport_firmware_host)."""
from __future__ import annotations

import configparser
from pathlib import Path
import re

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "esp32_vehicle"


def _code() -> str:
    return re.sub(r"//[^\n]*", "", (FIRMWARE / "src" / "main.cpp").read_text(encoding="utf-8"))


def test_right_sensor_moves_off_0x29_before_any_other_sensor_is_released():
    """#4 (XSHUT nối 3V3) phải rời 0x29 trước khi thả #1–#3, không thì lệnh đổi địa chỉ tới cả hai con."""
    code = _code()
    setup = code[code.index("void setup_tof()"):]
    setup = setup[:setup.index("\n}\n")]
    low = setup.index("tof_hold_shutdown(k)")
    right = setup.index("tof_start(3)")
    front = setup.index("tof_start_front(&front_alias)")
    release = setup.index("digitalWrite(static_cast<uint8_t>(kTofXshut[k]), HIGH)")
    assert low < right < front < release
    assert "tof_move_address(kTofAddr[3], kTofDefaultAddr)" in setup[:right]         # ESP32 reset, #4 còn ở 0x33
    assert re.search(r"kTofAddr\[ap::kNumTof\]\s*=\s*\{0x30, 0x31, 0x32, 0x33\}", code)
    assert re.search(r"kTofXshut\[ap::kNumTof\]\s*=\s*\{AP_TOF_XSHUT_FRONT, AP_TOF_XSHUT_REAR, AP_TOF_XSHUT_LEFT, -1\}", code)


def test_front_retries_verified_low_and_hiz_before_waking_rear_left():
    code = _code()
    start = code[code.index("bool tof_start_front(bool* alias)"):]
    start = start[:start.index("\n}\n")]
    hold = code[code.index("void tof_hold_shutdown(int k)"):]
    hold = hold[:hold.index("\n}\n")]
    assert "k == 0 ? OUTPUT_OPEN_DRAIN : OUTPUT" in hold
    assert "digitalWrite(pin, LOW)" in hold
    assert start.index("tof_hold_shutdown(0)") < start.index("delay(60)") < start.index("pinMode(front_pin, INPUT)")
    assert "{20, 50, 100, 200}" in start and "attempt < 4" in start
    assert "g_tof_sensor[0] = VL53L1X()" in start and "if (tof_start(0))" in start
    assert "if (!i2c_answers(kTofDefaultAddr)) return true" in start and "*alias = true" in start
    assert "HIGH" not in start
    assert start.rindex("tof_hold_shutdown(0)") > start.rindex("tof_start(0)")
    # If the failed front channel still ACKs when LOW, never wake rear/left into an ambiguous address.
    setup = code[code.index("void setup_tof()"):]
    setup = setup[:setup.index("\n}\n")]
    assert re.search(r"if \(front_alias \|\| \(!front_ok && \(i2c_answers\(kTofDefaultAddr\) \|\| i2c_answers\(kTofAddr\[0\]\)\)\)\) \{\s*tof_isolation_fault\(\);\s*return;", setup)


def test_diagnostic_has_same_mapping_and_front_release_policy():
    folder = FIRMWARE.parent / "sensor_check"
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.read(folder / "platformio.ini", encoding="utf-8")
    assert ini["platformio"]["default_envs"] == "diag"
    assert not ini.has_section("env:diag_gpio2")
    flags = ini["env:diag"]["build_flags"].split()
    assert "-DAP_TOF_XSHUT_FRONT=21" in flags and "-DAP_TOF_XSHUT_REAR=2" in flags
    code = re.sub(r"//[^\n]*", "", (folder / "src/main.cpp").read_text(encoding="utf-8"))
    assert all(text in code for text in ("{AP_TOF_XSHUT_FRONT, AP_TOF_XSHUT_REAR, 18}",
                                        "pinMode(p, INPUT)", "pinMode(p, OUTPUT_OPEN_DRAIN)", "delay(60)",
                                        "{20, 50, 100, 200}", "attempt <= 4"))
    setup = code[code.index("static void setupTof()"):]
    setup = setup[:setup.index("\n}\n")]
    assert setup.index("initTof(3)") < setup.index("startFront(&front_alias)") < setup.index("driveXshut(k, true)")
    assert "if (front_alias || (!tof_ok[0] && (present(0x29) || present(0x30)))) { isolationFault(); return; }" in setup


def test_tof_is_polled_without_blocking_and_fills_telemetry():
    code = _code()
    poll = code[code.index("void poll_tof(uint32_t now)"):]
    poll = poll[:poll.index("\n}\n")]
    assert "tof_data_ready(k, &ready)" in poll and "read(false)" in poll and "read(true)" not in poll
    assert "g_tof_retry_at[k] = now + kTofErrorRetryMs" in poll
    assert "Wire.requestFrom(static_cast<uint16_t>(addr), static_cast<uint8_t>(1), true) != 1" in code
    assert "Wire.requestFrom(static_cast<uint16_t>(addr), static_cast<uint8_t>(17), true) != 17" in code
    assert "mm == expected_mm && status == expected_status" in poll
    assert "g_tof_next_index = (k + 1) % ap::kNumTof" in poll and "break;" in poll
    assert "VL53L1X::RangeValid" in poll
    assert "g_tof.fill(now, &in)" in code


def test_tof_init_isolates_missing_or_failed_sensor_before_next_address():
    code = _code()
    assert "#define AP_TOF_I2C_HZ 100000" in code
    assert "#define AP_TOF_PERIOD_MS 50" in code
    assert "#define AP_TOF_TIMING_BUDGET_US 33000" in code
    assert "if (!i2c_answers(kTofDefaultAddr))" in code
    setup = code[code.index("void setup_tof()"):]
    setup = setup[:setup.index("\n}\n")]
    assert "if (i2c_answers(kTofDefaultAddr))" in setup
    assert re.search(r"if \(!ok\)\s*\{\s*tof_hold_shutdown\(k\)", code)


def test_car_env_enables_tof_with_pinned_library():
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    car = ini["env:esp32s3_16mb_pwm"]
    assert {"-DAP_TOF_ENABLE=1", "-DAP_TOF_SDA=6", "-DAP_TOF_SCL=7", "-DAP_TOF_XSHUT_FRONT=21",
            "-DAP_TOF_XSHUT_REAR=2", "-DAP_TOF_XSHUT_LEFT=18"} <= set(car["build_flags"].split())
    assert "pololu/VL53L1X @ 1.3.1" in [line.strip() for line in car["lib_deps"].splitlines()]
    for env in ("esp32s3", "esp32s3_qemu"):
        assert not any("TOF" in flag for flag in ini[f"env:{env}"]["build_flags"].split())


def test_manual_drive_tof_text_never_shows_missing_as_free():
    from autopark.ui.manual_drive import tof_text
    assert tof_text((None, None, None, None)) == "chưa có cảm biến"
    assert tof_text(()) == "chưa có cảm biến"
    assert tof_text((0.234, None, 0.05, None)) == "trước 23 cm · sau — · góc sau trái 5 cm · góc sau phải —"
