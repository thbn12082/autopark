"""Đo quãng dừng và bản đồ ga trên xe thật (chặng 3), chạy trên Pi nối USB với ESP32. Cần MT6701 đã chạy
(`thu_mt6701.py doc` ra tốc độ đúng chiều) vì mọi số đo lấy từ tốc độ bo báo.

    python3 thu_quang_dung.py quang_dung --cach ngung_gui --toc-do 0.15 --lan 5 --chay-that
    python3 thu_quang_dung.py quang_dung --cach lenh_0 --toc-do 0.15 --lan 5 --chay-that
    python3 thu_quang_dung.py quang_dung --cach disarm --toc-do 0.15 --lan 5 --chay-that
    python3 thu_quang_dung.py ban_do_ga --chay-that                 # firmware ở chế độ chỉ đo (AP_CLOSE_SPEED_LOOP=0)

Cách dừng:
- `ngung_gui`: ngừng gửi lệnh, như khi laptop lái qua Wi-Fi và mất Wi-Fi. Lệnh cuối hết hạn (200 ms) rồi bo tự dừng.
- `lenh_0`: gửi lệnh tốc độ 0 (dừng bình thường).
- `disarm`: gửi DISARM (nút DỪNG / Esc của tab Lái tay).

Mỗi lượt: tăng tốc tới `--toc-do`, giữ 1,5 s, kích hoạt cách dừng, đo theo đồng hồ bo: tốc độ lúc dừng, thời gian tới khi
dưới 10 mm/s, quãng đường trượt. Ghi CSV vào `--ra` (mặc định quang_dung_<giờ>.csv).

CHẠY TRÊN SÀN: cần khoảng trống phía trước ≥ 1,5 m, người đứng sẵn để chặn xe. Thêm --chay-that để xác nhận. Ctrl+C:
DISARM rồi thoát.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
import math
from pathlib import Path
import statistics
import sys
import time

STANDSTILL_MPS = 0.010
HOLD_S = 1.5
AFTER_S = 2.0
PERIOD_S = 0.02
METHODS = ("ngung_gui", "lenh_0", "disarm")


@dataclass(frozen=True)
class Sample:
    t_ms: int                     # đồng hồ bo
    speed_mps: float | None       # None: không có số đo
    effort: float                 # −1..1
    loop_closed: bool


@dataclass
class StopResult:
    method: str
    target_mps: float
    speed_at_event_mps: float | None
    stop_time_s: float | None     # từ lúc kích hoạt tới khi dưới STANDSTILL_MPS (None: chưa dừng trong cửa sổ đo)
    stop_distance_m: float | None
    missing_samples: int          # khung thiếu số đo trong đoạn dừng


def analyse_stop(samples: list[Sample], event_ms: int, method: str, target: float) -> StopResult:
    """Đoạn sau `event_ms` (đồng hồ bo): tốc độ lúc kích hoạt, thời gian và quãng đường tới khi đứng yên."""
    before = [s for s in samples if _i32(s.t_ms - event_ms) <= 0 and s.speed_mps is not None]
    after = [s for s in samples if _i32(s.t_ms - event_ms) > 0]
    v0 = before[-1].speed_mps if before else None
    missing = sum(1 for s in after if s.speed_mps is None)
    distance, prev, stop_t = 0.0, before[-1] if before else None, None
    for s in after:
        if s.speed_mps is None:
            continue
        if prev is not None:
            dt = _i32(s.t_ms - prev.t_ms) / 1000.0
            if 0 < dt <= 0.3:
                distance += 0.5 * (abs(s.speed_mps) + abs(prev.speed_mps)) * dt
        prev = s
        if abs(s.speed_mps) < STANDSTILL_MPS:
            stop_t = _i32(s.t_ms - event_ms) / 1000.0
            break
    return StopResult(method, target, v0, stop_t, distance if stop_t is not None else None, missing)


def fit_throttle_map(points: list[tuple[float, float]]) -> tuple[float, float] | None:
    """Điểm (effort ‰, tốc độ m/s xác lập) → (vùng chết ‰, ‰ cho mỗi m/s) theo effort = vùng chết + k × v. Chỉ dùng điểm
    xe đã chạy (v > 0,02 m/s). Cần ≥ 2 điểm khác nhau."""
    moving, last = [], None
    for e, v in sorted(points):                      # ga chạm trần (mọi mức cao cho cùng một ga): chỉ giữ điểm đầu
        if v > 0.02 and (last is None or e - last >= 5.0):
            moving.append((e, v))
            last = e
    if len(moving) < 2 or len({round(v, 4) for _, v in moving}) < 2:
        return None
    vs = [v for _, v in moving]
    es = [e for e, _ in moving]
    mv, me = statistics.fmean(vs), statistics.fmean(es)
    sxx = sum((v - mv) ** 2 for v in vs)
    k = sum((v - mv) * (e - me) for v, e in zip(vs, es)) / sxx
    return me - k * mv, k


def summarize(results: list[StopResult]) -> str:
    good = [r for r in results if r.stop_time_s is not None]
    lines = [f"  {r.method:<10} v={_f(r.speed_at_event_mps, 3)} m/s  dừng sau {_f(r.stop_time_s, 2)} s  "
             f"trượt {_f(None if r.stop_distance_m is None else r.stop_distance_m * 100, 1)} cm"
             + (f"  ({r.missing_samples} khung thiếu số đo)" if r.missing_samples else "") for r in results]
    if good:
        times = [r.stop_time_s for r in good]
        dists = [r.stop_distance_m * 100 for r in good]
        lines.append(f"  → {len(good)}/{len(results)} lượt dừng: thời gian TB {statistics.fmean(times):.2f} s, lớn nhất "
                     f"{max(times):.2f} s; quãng TB {statistics.fmean(dists):.1f} cm, lớn nhất {max(dists):.1f} cm")
    if len(good) < len(results):
        lines.append("  ! Có lượt không về đứng yên trong cửa sổ đo: kiểm lại trước khi tin số khác.")
    return "\n".join(lines)


def _f(value, digits: int) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _i32(x: int) -> int:
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


# ------------------------------------------------------------------------------------------------ chạy trên bo
class Runner:
    """Điều khiển một bo qua `board`: cần command(v, steer, enable), request(action), pump(seconds) → mẫu mới,
    arm(). Bản thật bọc `thu_ban_pwm.Link`; test bọc xe mô phỏng."""

    def __init__(self, board):
        self.board = board
        self.samples: list[Sample] = []

    def drive(self, speed: float, seconds: float, *, send: bool = True) -> None:
        end = self.board.now() + seconds
        while self.board.now() < end:
            if send:
                self.board.command(speed, 0.0)
            self.samples.extend(self.board.pump(PERIOD_S))

    def latest_ms(self) -> int:
        return self.samples[-1].t_ms if self.samples else 0

    def stop_run(self, method: str, target: float) -> StopResult:
        self.samples.clear()
        self.board.arm()
        self.drive(0.0, 0.5)
        self.drive(target, HOLD_S)
        event = self.latest_ms()
        if method == "ngung_gui":
            self.drive(0.0, AFTER_S, send=False)
        elif method == "lenh_0":
            self.drive(0.0, AFTER_S)
        elif method == "disarm":
            self.board.disarm()
            self.drive(0.0, AFTER_S, send=False)
        else:
            raise ValueError(method)
        self.board.disarm()
        return analyse_stop(self.samples, event, method, target)

    def throttle_map(self, speeds) -> list[tuple[float, float, bool]]:
        """(effort ‰ trung bình, tốc độ đo trung bình, vòng kín?) ở 0,7 s cuối của mỗi mức giữ 2 s."""
        out = []
        self.board.arm()
        for v in speeds:
            self.samples.clear()
            self.drive(v, 2.0)
            cut = self.latest_ms() - 700
            tail = [s for s in self.samples if _i32(s.t_ms - cut) > 0 and s.speed_mps is not None]
            if tail:
                out.append((statistics.fmean(s.effort for s in tail) * 1000, statistics.fmean(s.speed_mps for s in tail),
                            any(s.loop_closed for s in tail)))
        self.drive(0.0, 1.0)
        self.board.disarm()
        return out


class SerialBoard:
    def __init__(self, port: str):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from thu_ban_pwm import P, Link, arm
        self.P, self._arm = P, arm
        self.link = Link(port)
        self.link.hello()
        self._seen = None

    def now(self) -> float:
        return time.monotonic()

    def command(self, speed: float, steer: float) -> None:
        self.link.command(speed, steer)

    def arm(self) -> None:
        self._arm(self.link)

    def disarm(self) -> None:
        self.link.request(self.P.Action.DISARM)

    def pump(self, seconds: float) -> list[Sample]:
        P = self.P
        out = []
        for m in self.link.pump(seconds):
            if isinstance(m, P.TelemetryMsg) and m.sequence != self._seen:
                self._seen = m.sequence
                valid = bool(m.flags & P.TelemetryFlag.SPEED_VALID)
                out.append(Sample(m.sample_time_ms, m.speed_measured_mm_s / 1000.0 if valid else None,
                                  m.effort_permille / 1000.0, bool(m.flags & P.TelemetryFlag.SPEED_LOOP_CLOSED)))
        return out

    def close(self) -> None:
        try:
            self.link.command(0.0, 0.0, enable=False)
            self.disarm()
            self.link.pump(0.2)
        finally:
            self.link.ser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("buoc", choices=["quang_dung", "ban_do_ga"])
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--cach", choices=METHODS, default="ngung_gui")
    ap.add_argument("--toc-do", type=float, default=0.15)
    ap.add_argument("--lan", type=int, default=5)
    ap.add_argument("--muc", type=float, nargs="+", default=[0.05, 0.08, 0.11, 0.14, 0.17, 0.20],
                    help="các mức tốc độ đặt khi đo bản đồ ga (m/s)")
    ap.add_argument("--ra", type=Path, default=None)
    ap.add_argument("--chay-that", action="store_true", help="xác nhận xe ở trên sàn, phía trước trống ≥ 1,5 m")
    a = ap.parse_args()
    if not a.chay_that:
        ap.error("xe sẽ chạy trên sàn: kiểm khoảng trống rồi thêm --chay-that")
    if not 0 < a.toc_do <= 0.3 or not 1 <= a.lan <= 20:
        ap.error("--toc-do trong (0, 0.3], --lan trong 1..20")

    board = SerialBoard(a.port)
    runner = Runner(board)
    try:
        if a.buoc == "quang_dung":
            results = []
            for k in range(a.lan):
                print(f"Lượt {k + 1}/{a.lan}: kéo xe về chỗ cũ rồi Enter (Ctrl+C để dừng)…")
                input()
                results.append(runner.stop_run(a.cach, a.toc_do))
                print(summarize(results[-1:]))
            print("\nTổng hợp:\n" + summarize(results))
            out = a.ra or Path(f"quang_dung_{time.strftime('%Y%m%d_%H%M%S')}.csv")
            with out.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(asdict(results[0])))
                writer.writeheader()
                writer.writerows(asdict(r) for r in results)
            print(f"Đã ghi {out}")
        else:
            print("Xe chạy lần lượt các mức tốc độ, mỗi mức 2 s (tổng ≈ " f"{len(a.muc) * 2 + 2} s).")
            rows = runner.throttle_map(a.muc)
            for effort, speed, closed in rows:
                print(f"  ga {effort:5.0f} ‰ → {speed * 1000:4.0f} mm/s")
            if any(closed for _, _, closed in rows):
                print("  ! Firmware đang ở vòng kín: số này không phải bản đồ ga. Nạp bản AP_CLOSE_SPEED_LOOP=0 rồi đo lại.")
            fit = fit_throttle_map([(e, v) for e, v, _ in rows])
            if fit is None:
                print("  Không đủ điểm xe chạy để ước lượng (tăng --muc).")
            else:
                deadzone, k = fit
                print(f"\n  Ước lượng: ga = {deadzone:.0f} ‰ + {k:.0f} ‰ × v (m/s). Đặt trong platformio.ini:")
                print(f"    -DAP_DEADZONE_COMP_PERMILLE={max(0, round(deadzone))}")
                print(f"    -DAP_FF_PERMILLE_PER_MPS={max(1, round(k))}")
    except KeyboardInterrupt:
        print("\n  Ctrl+C")
    finally:
        board.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
