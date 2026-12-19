"""Lặp lại các mốc trễ C1 trong biên bản trên bản đồ gốc, không kết nối xe."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from autopark.application.pi_parking import relative_goal
from tests.pi_runout_replay import CFG, build_real_map, simulate


def repeat(report, recording, *, cases=()):
    expected = report["reference"]["sha256"]
    if hashlib.sha256(recording.read_bytes()).hexdigest() != expected:
        raise ValueError("Bản quét khác bản dùng để lập biên bản")
    if not recording.with_suffix(".json").is_file():
        raise FileNotFoundError("Thiếu tệp thông tin đi kèm bản quét")
    real = build_real_map([recording], vehicle=CFG)
    # Mã cấu hình chỉ dùng để đọc hệ số mô hình lái đã ghi.
    key = report["simulation"]["vehicle_key"]
    groups = report["simulation"]["groups"]
    missing = set(cases) - {r["name"] for g in groups for r in g["runs"]}
    if missing:
        raise ValueError(f"Không có bài {sorted(missing)}")
    for group in groups:
        ms = group["latency_ms"]
        if not ms or any(type(v) is not int or v <= 0 or v % 20 for v in ms):
            raise ValueError("Cần thời gian xử lý là bội dương của 20 ms")
        for item in group["runs"]:
            if cases and item["name"] not in cases:
                continue
            x, y, yaw = item["goal"]
            goal = relative_goal(real.start, (x, y, math.radians(yaw)))
            try:
                result = simulate(real, goal, key, item["seed"], [v//20 for v in ms])
            except ValueError as error:
                result = dict(passed=False, reason=str(error), result="REJECTED", delay_ms=ms)
            yield dict(result, name=item["name"], goal=item["goal"], simulated=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--map", dest="recording", type=Path, required=True)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.report.read_text(encoding="utf8"))
    results = []
    for r in repeat(data, args.recording, cases=args.case):
        print(r["name"], max(r["delay_ms"]), r["result"], r["reason"], flush=True)
        results.append(r)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as stream:
        json.dump(results, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return int(not results or not all(r["passed"] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
