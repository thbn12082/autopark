"""MT6701 (30/11/2026): chế độ "chỉ đo" của lõi firmware, quãng đường cộng phía laptop, và lớp dán Arduino đọc cảm
biến. Bộ ước lượng tốc độ C++ (src/core/speed_estimator.cpp) được test trong test/host (test_transport_firmware_host)."""
from __future__ import annotations

import configparser
from dataclasses import replace
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import pytest

from autopark.transport.firmware_model import FirmwareConfig, FirmwareInputs, FirmwareModel
from autopark.transport.odometer import MeasuredOdometer
from autopark.transport.protocol import FrameParser, TelemetryFlag, TelemetryMsg, DEVICE_TO_HOST, State
from autopark.transport.vectors import SESSION_A, VECTOR_CONFIG, _cmd, _hello, _req
from autopark.transport.protocol import Action

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "esp32_vehicle"


def run(config: FirmwareConfig, inputs: FirmwareInputs) -> tuple[list[int], list[TelemetryMsg], FirmwareModel]:
    fw = FirmwareModel(config, now_ms=0, boot_id=7)
    parser = FrameParser(accept_types=DEVICE_TO_HOST)
    t, seq, efforts, tele = 0, 3, [], []

    def tick(rx=b""):
        nonlocal t
        t += 10
        if rx:
            fw.receive(rx, t)
        out = fw.step(t, inputs)
        tele.extend(m for m in parser.feed(fw.take_tx()) if isinstance(m, TelemetryMsg))
        return out

    tick(_hello(SESSION_A, 1))
    for _ in range(12):
        tick()
    tick(_req(SESSION_A, 2, Action.ARM))
    for _ in range(40):
        efforts.append(tick(_cmd(SESSION_A, seq, 200, 0)).effort_permille)
        seq += 1
    return efforts, tele, fw


def test_measure_only_reports_speed_but_drives_like_open_loop():
    cfg = replace(VECTOR_CONFIG, max_accel_mm_s2=3000, stall_timeout_ms=200)
    stuck = FirmwareInputs(speed_valid=True, speed_mm_s=0)                  # bánh không quay: vòng kín sẽ STALL
    open_efforts, _, _ = run(cfg, FirmwareInputs())
    measured_efforts, tele, fw = run(replace(cfg, close_speed_loop=False), stuck)
    assert max(open_efforts) > 0                                            # đã ARM và có ga
    assert measured_efforts == open_efforts and fw.state == State.RUNNING
    last = tele[-1]
    assert last.flags & TelemetryFlag.SPEED_VALID and not last.flags & TelemetryFlag.SPEED_LOOP_CLOSED
    _, _, closed = run(cfg, stuck)
    assert closed.state == State.FAULT                                      # cùng số đo, vòng kín: STALL như cũ


def test_close_speed_loop_must_be_bool():
    with pytest.raises(ValueError, match="close_speed_loop"):
        FirmwareConfig(close_speed_loop=1)


def tele(seq, t_ms, speed):
    return SimpleNamespace(sequence=seq, device_time_ms=t_ms, speed_mps=speed)


def test_odometer_integrates_on_board_clock_and_skips_gaps_and_repeats():
    odo = MeasuredOdometer()
    for k in range(11):                                                     # 0,1 m/s trong 1 s, khung 100 ms
        odo.update(tele(k, 1000 + 100 * k, 0.1))
        odo.update(tele(k, 1000 + 100 * k, 0.1))                            # cùng khung đọc lại: không cộng
    assert odo.distance_m == pytest.approx(0.1)
    odo.update(tele(20, 3000, 0.1))                                         # mất khung 1,9 s: không cộng
    assert odo.gaps == 1 and odo.distance_m == pytest.approx(0.1)
    odo.update(tele(21, 3100, -0.2))                                        # lùi: trừ, nhưng "đã đi" vẫn tăng
    odo.update(tele(22, 3200, -0.2))
    assert odo.distance_m == pytest.approx(0.1 - 0.005 - 0.02)
    # During the +0.1 -> -0.2 m/s interval, the two triangles total 1/120 m.
    assert odo.travelled_m == pytest.approx(0.1 + 1 / 120 + 0.02)
    odo.update(tele(23, 3300, None))                                        # mất số đo
    odo.update(tele(24, 3400, 0.1))
    assert odo.distance_m == pytest.approx(0.075)
    odo.update(tele(25, (2 ** 32 - 50) & 0xFFFFFFFF, 0.1))                  # đồng hồ bo quay vòng: không lỗi
    odo.reset()
    assert odo.distance_m == odo.travelled_m == 0.0 and odo.gaps == 0


def _code(path: Path) -> str:
    return re.sub(r"//[^\n]*", "", path.read_text(encoding="utf-8"))


def test_main_consumes_fresh_acquisition_and_sets_loop_mode():
    code = _code(FIRMWARE / "src" / "main.cpp")
    inputs = code[code.index("ap::Inputs read_inputs(uint32_t now)"):]
    inputs = inputs[:inputs.index("\n}\n")]
    assert "sample=g_mt_sample" in inputs and "g_speed.update(sample.sample_ms, ok, sample.raw)" in inputs
    assert "sample.errors==g_mt_seen_errors" in inputs and "now_us-sample.received_us<=3000" in inputs
    assert 'xTaskCreatePinnedToCore(mt6701_task,"ap_mt"' in code
    assert "config.max_failures=0" in code
    assert "in.speed_valid = g_speed.valid()" in inputs
    assert "g_core.step(now, read_inputs(now))" in code
    assert "config.close_speed_loop = AP_CLOSE_SPEED_LOOP != 0" in code
    assert "Wire1" in code and "setTimeOut(" in code                          # bus I²C riêng, không treo vòng 10 ms


def test_car_env_reads_mt6701_but_keeps_loop_open_until_checked():
    ini = configparser.ConfigParser(inline_comment_prefixes=(";",), interpolation=None)
    ini.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    car = ini["env:esp32s3_16mb_pwm"]["build_flags"].split()
    assert {"-DAP_MT6701_ENABLE=1", "-DAP_MT6701_SDA=8", "-DAP_MT6701_SCL=9", "-DAP_CLOSE_SPEED_LOOP=0"} <= set(car)
    for env in ("esp32s3", "esp32s3_qemu"):                                 # bản không có cảm biến: không đổi
        assert not any("MT6701" in flag for flag in ini[f"env:{env}"]["build_flags"].split())


def test_bench_tool_odometer_matches_laptop_odometer():
    sys.path.insert(0, str(FIRMWARE / "tools"))
    pytest.importorskip("serial")
    import thu_mt6701 as tool
    odo = tool.Odometer()
    for k in range(11):
        odo.update(SimpleNamespace(sequence=k, sample_time_ms=100 * k, speed_measured_mm_s=100,
                                   flags=int(TelemetryFlag.SPEED_VALID)))
    assert odo.distance_m == pytest.approx(0.1) and odo.valid_frames == 11
