"""Thử BNO085 qua firmware AutoPark env esp32s3_16mb_pwm, chạy trên Pi nối USB với ESP32 (thêm 30/11/2026).

    python3 thu_bno085.py doc --giay 20      # không ARM: xem tốc độ quay và gia tốc
    python3 thu_bno085.py quay_90            # không ARM: xoay bo (hoặc xe) đúng 90° NGƯỢC chiều kim đồng hồ rồi Ctrl+C

`quay_90` cộng tốc độ quay quanh trục lên của xe theo đồng hồ bo: quay trái 90° phải ra khoảng +90°. Ra âm thì trục lên
ngược dấu (AP_IMU_UP_SIGN=-1); ra gần 0 thì bo gá nghiêng, trục lên của xe là trục khác của bo (AP_IMU_UP_AXIS). Kiểm
gia tốc: đẩy xe tới, gia tốc tiến phải dương lúc bắt đầu đẩy. Không ARM nên ESC luôn ở trung tính.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thu_ban_pwm import P, PERIOD_S, Link  # noqa: E402


class YawIntegrator:
    """Cộng tốc độ quay (mrad/s) theo đồng hồ bo; bỏ khoảng hở quá 0,3 s hoặc khung thiếu số đo."""

    def __init__(self):
        self.angle_rad = 0.0
        self.last: tuple[int, int, float | None] | None = None     # (seq, sample_time_ms, rad/s hoặc None)
        self.frames = self.valid = 0

    def update(self, t) -> None:
        if t is None or (self.last is not None and t.sequence == self.last[0]):
            return
        self.frames += 1
        rate = t.gyro_z_mrad_s / 1000.0 if t.flags & P.TelemetryFlag.IMU_VALID else None
        if rate is not None:
            self.valid += 1
            if self.last is not None and self.last[2] is not None:
                dt = ((t.sample_time_ms - self.last[1]) & 0xFFFFFFFF) / 1000.0
                if 0 < dt <= 0.3:
                    self.angle_rad += 0.5 * (rate + self.last[2]) * dt
        self.last = (t.sequence, t.sample_time_ms, rate)


def verdict(angle_deg: float, expected_deg: float = 90.0) -> str:
    if abs(angle_deg) < 0.3 * expected_deg:
        return "gần như không quay: trục lên của xe là trục khác của bo, đổi AP_IMU_UP_AXIS"
    if angle_deg < 0:
        return "ngược dấu: đặt AP_IMU_UP_SIGN=-1"
    error = angle_deg - expected_deg
    return f"đúng chiều; lệch {error:+.1f}° so với {expected_deg:.0f}° (do tay xoay chưa đúng góc, hoặc tỉ lệ)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("buoc", choices=["doc", "quay_90"])
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--giay", type=float, default=20.0)
    a = ap.parse_args()
    link = Link(a.port)
    link.hello()
    yaw = YawIntegrator()
    end = time.monotonic() + (a.giay if a.buoc == "doc" else 3600.0)
    last_ping = last_print = 0.0
    if a.buoc == "quay_90":
        print("Đặt bo (hoặc xe) đứng yên, rồi xoay đúng 90° ngược chiều kim đồng hồ nhìn từ trên, rồi Ctrl+C.")
    try:
        while time.monotonic() < end:
            now = time.monotonic()
            if now - last_ping > 0.2:
                link.request(P.Action.PING)
                last_ping = now
            link.pump(PERIOD_S)
            t = link.tele
            yaw.update(t)
            if t is not None and now - last_print > 0.2:
                last_print = now
                if t.flags & P.TelemetryFlag.IMU_VALID:
                    print(f"  quay {math.degrees(t.gyro_z_mrad_s / 1000.0):+7.1f}°/s  góc cộng dồn "
                          f"{math.degrees(yaw.angle_rad):+7.1f}°  tiến {t.accel_x_mm_s2 / 1000.0:+6.2f} m/s²  "
                          f"ngang {t.accel_y_mm_s2 / 1000.0:+6.2f} m/s²")
                else:
                    print("  IMU KHÔNG HỢP LỆ")
    except KeyboardInterrupt:
        pass
    finally:
        link.ser.close()
    if yaw.frames and not yaw.valid:
        print("\n  Bo không báo IMU. Kiểm firmware (AP_IMU_ENABLE=1), dây SPI SCK 12, MISO 13, MOSI/ADO 11, CS 10, INT 14,"
              " RST 15, PS0 16, PS1 → 3V3.")
    elif a.buoc == "quay_90":
        angle = math.degrees(yaw.angle_rad)
        print(f"\n  Góc cộng dồn: {angle:+.1f}° → {verdict(angle)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
