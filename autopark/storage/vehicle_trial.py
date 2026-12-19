"""Ghi kết quả sau STOP của bài thử trên xe. Không sở hữu cổng của ESP32."""
from dataclasses import asdict, dataclass
from datetime import datetime
import json
import logging
import os
from pathlib import Path
from threading import Thread
from uuid import uuid4

from autopark.domain.types import ParkingMode, ParkingSlot
from autopark.evaluation.parking_metrics import measure_c1_path, measure_tracking, measure_straight
from autopark.domain.types import Pose
from autopark.storage.scenario_store import CONFIGS_DIR


TRIAL_ROOT = Path(__file__).resolve().parents[2] / "runs" / "thu_xe"


@dataclass(frozen=True)
class DemoBay:
    label: str
    center_x_m: float
    center_y_m: float
    length_m: float
    width_m: float

    def slot(self, start):
        """Tâm ô tính từ trục sau lúc chốt bản đồ, cùng hướng thân xe."""
        x, y = start.to_world(self.center_x_m, self.center_y_m)
        return ParkingSlot(x, y, start.yaw, self.length_m, self.width_m)

    def goal(self, start, vehicle):
        # Cả ba bố trí đều kết thúc với đầu xe cùng hướng xuất phát.
        return self.slot(start).goal_pose(vehicle, ParkingMode.PARALLEL, start.yaw)


def load_demo_bays():
    data = json.loads((CONFIGS_DIR / "demo_hai_hop.json").read_text(encoding="utf-8"))
    return {key: DemoBay(**entry) for key, entry in data.items()}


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
            if result.get("esp32_via_pi") and result.get("reference_path"):
                try:
                    data["c1_path_error"] = measure_c1_path(
                        result["reference_path"], commands, result.get("control_trace", ()),
                        result.get("localization", ()))
                except (KeyError, ValueError, TypeError, OverflowError) as exc:
                    # Lỗi chấm đường không được làm mất nhật ký gốc.
                    data["c1_path_error"] = {"error": str(exc)}
            if result.get("straight_50cm") and result.get("start_pose"):
                data["straight_metrics"] = measure_straight(
                    Pose.from_dict(result["start_pose"]), result.get("localization", []),
                    result.get("motor_feedback", []))
            pending = path.with_suffix(".partial")
            with pending.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            pending.replace(path)
            if os.name == "posix":
                fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            message = f"Đã lưu lượt thử · {path.name}"
            if data.get("calibration_course"):
                from autopark.storage.drive_profile import save_calibration
                try:
                    calibration = save_calibration(path, data)
                    profile = calibration.profile
                    gain = profile.steering_gain
                    steering = (calibration.steering_issue if gain is None else
                                f"Hệ số lái {gain:.2f}".replace(".", ","))
                    message = f"Đã lưu bảng ga chung · {len(profile.points)} điểm · {steering} · {path.name}"
                except (KeyError, TypeError, ValueError, OSError) as exc:
                    message = f"Đã lưu lượt thử, giữ nguyên bảng ga · {exc}"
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
