"""Giữ đích vật lý khi chuyển sang bản đồ C1 mới sau khi xe khựng."""
from dataclasses import dataclass, replace
import math

from autopark.application.vehicle_link import POSE_OK
from autopark.domain.types import ParkingGoal, ParkingSlot, Pose, wrap_angle
from autopark.transport.protocol import State


def reframe(pose: Pose, old_origin: Pose, new_origin: Pose) -> Pose:
    """Đổi gốc theo tâm trục sau, giữ hướng và khoảng cách thật."""
    dx, dy = old_origin.to_body(pose.x, pose.y)
    return Pose(*new_origin.to_world(dx, dy), wrap_angle(pose.yaw - old_origin.yaw + new_origin.yaw))


def cusp_continuation(result, stop, intent):
    """Chọn chiều chặng cuối khi chỉ còn một chặng sau điểm đổi chiều bị hụt."""
    from itertools import groupby
    if (not isinstance(result, dict) or not isinstance(stop, Pose)
            or result.get("outcome") != "STOPPED" or result.get("disarm_ack") is not True
            or result.get("neutral_confirmed") is not True or not result.get("adaptive_parking")
            or result.get("reverse_trial") or result.get("calibration_course")):
        return None
    receipt = result.get("disarm_evidence") or {}
    if (result.get("board_state") != "DISARMED" or not receipt.get("ack")
            or receipt.get("effort") != 0. or receipt.get("fault") != 0
            or not 0 < receipt.get("ack_t", 0) < receipt.get("telemetry_t", 0)):
        return None
    try:
        directions = tuple(result["leg_directions"])
        if (len(directions) < 2 or any(type(d) is not int or d not in (-1, 1) for d in directions)
                or any(a == b for a, b in zip(directions, directions[1:]))):
            return None
        # *_entry chỉ ràng buộc chiều cuối. forward/reverse khóa toàn bộ đường mới.
        name = "forward" if directions[-1] == 1 else "reverse"
        if intent not in (None, "", name + "_entry"):
            return None
        # Đối chiếu các chặng đã thực sự cấp ga, bỏ qua những nhịp ga 0.
        driven = []
        for row in result["control_trace"]:
            f = row["fraction"]
            if type(f) not in (int, float) or not math.isfinite(f):
                return None
            if f and (not driven or driven[-1] * f < 0.):
                driven.append(1 if f > 0. else -1)
        if tuple(driven) != directions[:-1]:
            return None
        legs = [list(g) for _, g in groupby(result["reference_path"], lambda p: p["segment"])]
        if len(legs) != len(directions):
            return None
        for i, leg in enumerate(legs):
            if len(leg) < 2 or any(p["segment"] != i or p["direction"] != directions[i] for p in leg):
                return None
            if any(not math.isfinite(p[k]) for p in leg for k in ("x_m", "y_m", "yaw_rad", "s_m")):
                return None
        a, b = legs[-2][-1], legs[-1][0]
        if not (abs(a["s_m"] - b["s_m"]) <= 1e-6 and b["s_m"] < legs[-1][-1]["s_m"]):
            return None
        # Biên 6 cm và 8° chỉ lọc gợi ý lập lại đường sau khi dừng.
        # Không đổi ngưỡng chuyển chặng, đích vật lý hoặc quyền START.
        for p in (a, b):
            cusp = Pose(p["x_m"], p["y_m"], p["yaw_rad"])
            if not (stop.distance_to(cusp) <= .06 and abs(stop.heading_error_to(cusp)) <= math.radians(8.)):
                return None
        return name
    except (KeyError, TypeError, ValueError, IndexError, OverflowError):
        return None


@dataclass(frozen=True)
class ReplanTicket:
    """Quyền tính lại đường một lần. Không sở hữu cổng hay phương thức START."""
    context: tuple
    board_id: int
    boot: int
    deadline: float
    stop: Pose
    goal: ParkingGoal
    slot: ParkingSlot | None
    intent: str | None
    stop_t: float
    continuation: str | None = None

    @classmethod
    def from_stop(cls, result, events, context, board, start, end, goal, slot, intent, *, straight=False):
        if (straight or not context or end is None or board is None or not board.hello
                or result.get("outcome") != "STOPPED" or not result.get("disarm_ack")
                or not result.get("adaptive_parking") or result.get("reverse_trial")):
            return None
        stops = [e.get("code") for e in events if e.get("action") not in ("WAIT", "LOG")]
        # Sai tư thế ở chỗ đổi chiều cũng cần lập đường từ chỗ dừng
        # thực. Giữ nguyên ngưỡng đổi chiều và không tự khởi động lại.
        if (stops not in (["C1_NO_PROGRESS"], ["CUSP_POSE_ERROR"])
                or not end.usable() or end.speed != 0.):
            return None
        # Chưa từng lăn thì lập lại cùng đường không giải quyết được lỗi khởi hành.
        if start.distance_to(end.pose) < .01 or end.pose.distance_to(goal.pose) <= goal.tolerance_xy:
            return None
        directions = result.get("leg_directions", ())
        if not intent and len(directions) == 1:
            intent = "reverse" if directions[0] < 0 else "forward"
        now = board.now()
        continuation = (cusp_continuation(result, end.pose, intent)
                        if stops == ["CUSP_POSE_ERROR"] and slot is None else None)
        return cls(context, id(board), board.hello.boot_id, now + 15., end.pose,
                   goal, slot, intent, now, continuation)

    def connected(self, conn, context):
        if (context != self.context or conn is None or not conn.connected or conn.mode != "pi"
                or id(conn.io) != self.board_id or not conn.io.hello or conn.io.hello.boot_id != self.boot
                or not self.stop_t <= conn.io.now() <= self.deadline
                or conn.autopark_active or conn.driving_allowed):
            return False
        tel = conn.io.latest()
        return bool(tel is not None and conn.io.telemetry_fresh(max_age_s=.30)
                    and tel.state == State.DISARMED and not tel.fault
                    and tel.speed_ref_mps == 0 and tel.effort == 0)

    def same_stop(self, sample, now, max_age):
        """Đối chiếu vị trí độc lập với việc cửa sổ vận tốc đã ổn định chưa."""
        return (sample is not None and sample.status == POSE_OK and not sample.simulated
                and self.stop_t < sample.t <= now <= self.deadline
                and now-sample.t <= max_age and sample.pose is not None
                and self.stop.distance_to(sample.pose) <= .01
                and abs(self.stop.heading_error_to(sample.pose)) <= math.radians(1.))

    def at_capture(self, sample, now, max_age):
        if not self.same_stop(sample, now, max_age) or sample.longitudinal_mps != 0.:
            return None
        return replace(self, stop=sample.pose)

    def translated(self, origin):
        goal = replace(self.goal, pose=reframe(self.goal.pose, self.stop, origin))
        slot = self.slot
        if slot is not None:
            c = reframe(Pose(slot.cx, slot.cy, slot.yaw), self.stop, origin)
            slot = replace(slot, cx=c.x, cy=c.y, yaw=c.yaw)
        return goal, slot
