"""Ghi kết quả sau STOP của bài thử trên xe. Không sở hữu cổng của ESP32."""
from dataclasses import asdict
from datetime import datetime
import json
import logging
from pathlib import Path
from threading import Thread
from uuid import uuid4

from autopark.evaluation.parking_metrics import measure_tracking


def save_trial(root, goal, result, commands, events, finished):
    """Chỉ nhận dữ liệu đã chốt từ một lượt, báo hoàn tất sau khi đổi tên tệp."""
    path = Path(root) / (datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8] + ".json")

    def write():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                metrics = asdict(measure_tracking(commands, goal))
            except (ValueError, TypeError, KeyError) as exc:
                metrics = {"error": str(exc)}
            data = dict(result, goal=goal.to_dict(), tracking_metrics=metrics,
                        window="first_to_last_observed_TRACK", commands=commands, events=events)
            pending = path.with_suffix(".partial")
            with pending.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, allow_nan=False)
            pending.replace(path)
            message = f"Đã lưu lượt thử · {path.name}"
        except (OSError, ValueError, TypeError) as exc:
            logging.exception("Lỗi ghi kết quả lượt thử %s", path)
            message = f"Lỗi lưu lượt thử {path.name} · {exc}"
        try:
            finished(message)
        except RuntimeError:
            logging.info("%s", message)  # Cửa sổ đã đóng khi ghi xong.

    worker = Thread(target=write, name="luu-luot-thu", daemon=False)
    worker.start()
    return worker
