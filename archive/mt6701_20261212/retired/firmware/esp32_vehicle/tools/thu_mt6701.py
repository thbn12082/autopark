"""Thử MT6701 (tốc độ, quãng đường) qua firmware AutoPark env esp32s3_16mb_pwm, chạy trên Pi nối USB với ESP32.

    python3 thu_mt6701.py doc --giay 30                 # không ARM: quay bánh bằng tay, xem tốc độ và quãng đường
    python3 thu_mt6701.py ti_le --quang-duong 1.0       # không ARM: đẩy xe đúng 1 m rồi Ctrl+C → gợi ý UM_PER_REV
    python3 thu_mt6701.py tien --toc-do 0.05 --giay 2   # BÁNH NHẤC KHỎI SÀN: chạy tiến, kiểm dấu tốc độ đo

`doc` và `ti_le` không ARM nên ESC luôn ở trung tính. Kết quả cần sửa thì đổi trong platformio.ini (env
esp32s3_16mb_pwm): AP_MT6701_DIRECTION (dấu), AP_MT6701_UM_PER_REV (tỉ lệ), rồi nạp lại. Cần `thu_ban_pwm.py` và
`protocol.py` cùng thư mục (hoặc chạy trong repo).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from thu_ban_pwm import P, PERIOD_S, Link, arm, neutral, validate_motion  # noqa: E402

DEFAULT_UM_PER_REV = 220980  # Hệ số trên xe sau hiệu chuẩn mốc 1 m ngày 11/12/2026.


class Odometer:
    """Cộng tốc độ theo đồng hồ bo (như autopark/transport/odometer.py)."""

    def __init__(self):
        self.distance_m = 0.0
        self.last: tuple[int, int, float] | None = None     # (seq, sample_time_ms, speed m/s)
        self.valid_frames = self.frames = 0

    def update(self, t: P.TelemetryMsg | None) -> None:
        if t is None or (self.last is not None and t.sequence == self.last[0]):
            return
        self.frames += 1
        valid = bool(t.flags & P.TelemetryFlag.SPEED_VALID)
        speed = t.speed_measured_mm_s / 1000.0 if valid else None
        if valid:
            self.valid_frames += 1
        if speed is not None and self.last is not None and self.last[2] is not None:
            dt = ((t.sample_time_ms - self.last[1]) & 0xFFFFFFFF) / 1000.0
            if 0 < dt <= 0.3:
                self.distance_m += 0.5 * (speed + self.last[2]) * dt
        self.last = (t.sequence, t.sample_time_ms, speed)


def line(label: str, t: P.TelemetryMsg, odo: Odometer) -> str:
    valid = bool(t.flags & P.TelemetryFlag.SPEED_VALID)
    closed = bool(t.flags & P.TelemetryFlag.SPEED_LOOP_CLOSED)
    measured = f"{t.speed_measured_mm_s:>5} mm/s" if valid else "  KHÔNG CÓ SỐ ĐO"
    return (f"  {label:<8} {P.State(t.state).name:<9} đo={measured}  quãng={odo.distance_m * 100:+7.1f} cm  "
            f"ref={t.speed_ref_mm_s:>4} mm/s effort={t.effort_permille:>4}‰ {'vòng kín' if closed else 'mạch hở'}")


def watch(link: Link, odo: Odometer, seconds: float, label: str) -> None:
    """Không ARM: PING giữ liên lạc, in số đo 5 lần/giây."""
    end, last_ping, last_print = time.monotonic() + seconds, 0.0, 0.0
    while time.monotonic() < end:
        now = time.monotonic()
        if now - last_ping > 0.2:
            link.request(P.Action.PING)
            last_ping = now
        link.pump(PERIOD_S)
        odo.update(link.tele)
        if link.tele is not None and now - last_print > 0.2:
            print(line(label, link.tele, odo))
            last_print = now


def no_sensor_hint(odo: Odometer) -> None:
    if odo.frames and not odo.valid_frames:
        print("\n  Bo không có số đo tốc độ. Kiểm: firmware env esp32s3_16mb_pwm mới (có AP_MT6701_ENABLE=1); dây SDA →"
              " GPIO8, SCL → GPIO9, VDD → 3V3, GND chung; nam châm cách mặt IC 0,5–2 mm.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("buoc", choices=["doc", "ti_le", "tien"])
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--giay", type=float, default=30.0)
    ap.add_argument("--toc-do", type=float, default=0.05)
    ap.add_argument("--quang-duong", type=float, default=1.0, help="m đã đẩy xe thật (bước ti_le)")
    ap.add_argument("--um-per-rev", type=int, default=DEFAULT_UM_PER_REV, help="giá trị đang nạp trong firmware")
    a = ap.parse_args()
    if not 0 < a.toc_do <= 0.3:
        ap.error("--toc-do phải trong (0, 0.3]")
    if a.buoc == "tien":
        try:
            validate_motion(a.giay, a.toc_do, 0.)
        except ValueError as exc:
            ap.error(str(exc))

    link = Link(a.port)
    ha = link.hello()
    print(f"HELLO_ACK: fw {ha.fw_major}.{ha.fw_minor} state={P.State(ha.state).name}")
    odo = Odometer()
    try:
        if a.buoc == "doc":
            print("Quay bánh (hoặc trục gắn nam châm) bằng tay. Xe tiến phải ra tốc độ DƯƠNG.")
            watch(link, odo, a.giay, "đọc")
        elif a.buoc == "ti_le":
            print(f"Đẩy xe thẳng đúng {a.quang_duong:.2f} m rồi bấm Ctrl+C.")
            try:
                watch(link, odo, 3600.0, "đẩy")
            except KeyboardInterrupt:
                pass
            measured = odo.distance_m
            print(f"\n  Bo đo được {measured * 100:+.1f} cm cho {a.quang_duong * 100:.1f} cm thật.")
            if measured < 0:
                print("  Dấu ngược: đặt AP_MT6701_DIRECTION=-1 (hoặc đổi dấu hiện tại) rồi nạp lại.")
            if abs(measured) > 0.05:
                suggest = round(a.um_per_rev * a.quang_duong / abs(measured))
                print(f"  Gợi ý AP_MT6701_UM_PER_REV={suggest} (đang {a.um_per_rev}). Lặp lại 3 lần, lấy trung bình.")
        else:
            print("BÁNH PHẢI NHẤC KHỎI SÀN.")
            arm(link)
            neutral(link, 1.0)
            end = time.monotonic() + a.giay
            samples = []
            while time.monotonic() < end:
                t0 = time.monotonic()
                link.command(a.toc_do, 0.0)
                link.pump(0.0)
                odo.update(link.tele)
                if link.tele is not None:
                    samples.append(link.tele.speed_measured_mm_s if link.tele.flags & P.TelemetryFlag.SPEED_VALID
                                   else None)
                    if len(samples) % 10 == 0:
                        print(line("tiến", link.tele, odo))
                time.sleep(max(0.0, PERIOD_S - (time.monotonic() - t0)))
            neutral(link, 1.5, "dừng")
            good = [s for s in samples[len(samples) // 2:] if s is not None]
            if good:
                mean = sum(good) / len(good)
                verdict = "đúng chiều" if mean > 0 else "NGƯỢC CHIỀU: đặt AP_MT6701_DIRECTION=-1"
                print(f"\n  Tốc độ đo trung bình nửa sau: {mean:.0f} mm/s ({verdict}).")
    except KeyboardInterrupt:
        print("\n  Ctrl+C")
    finally:
        try:
            link.command(0.0, 0.0, enable=False)
            link.request(P.Action.DISARM)
            link.pump(0.2)
        finally:
            link.ser.close()
    no_sensor_hint(odo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
