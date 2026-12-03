"""Bộ não ra quyết định từng nhịp cho thử nghiệm Decisions API (chỉ mô phỏng, giả định luôn có mạng).

- `MOVES`: nước đi cố định: tiến/lùi × 5 mức lái × 2 độ dài (8 cm, 3 cm để chỉnh tinh), cộng "done".
- `observe()`: trạng thái xe ảo dạng JSON (đích trong hệ xe, LiDAR theo 12 hướng, 4 cảm biến khoảng cách, lịch sử).
  Tùy chọn `lookahead`: với MỖI nước đi, phần mềm tính sẵn hệ quả vật lý (xe sẽ cách đích bao nhiêu nếu đi nước đó
  1 lần và 3 lần liền, có chạm vật trên bản đồ không) – giống vạch dẫn hướng của camera lùi. Gemini vẫn là bên chọn.
  Tùy chọn `image`: ảnh nhìn từ trên xuống (vật cản, xe, ô đích).
- `GreedyBrain`: mốc cục bộ không mạng. `GeminiBrain`: gọi Gemini Decisions API (`gemini-decision-1`).

Khóa API chỉ đọc từ biến môi trường GEMINI_API_KEY (hoặc HKCU\\Environment trên Windows); không ghi ra đâu cả.
"""
from __future__ import annotations

import base64
import json
import math
import os
import time
from dataclasses import dataclass, field

import numpy as np

from autopark.domain.types import Pose, Scenario, VehicleConfig, wrap_angle
from autopark.geometry.footprint import body_corners, check_motion
from autopark.lidar.pose_config import LidarMount
from autopark.lidar.synthetic import raycast, scenario_segments
from autopark.simulation.vehicle import integrate_bicycle

STEER_LEVELS = {"hard_left": 1.0, "left": 0.5, "straight": 0.0, "right": -0.5, "hard_right": -1.0}
LENGTHS = {"8cm": 0.08, "3cm": 0.03}
MOVES: dict[str, tuple[int, float, float]] = {}
for _d, _dn in ((1, "forward"), (-1, "reverse")):
    for _s, _f in STEER_LEVELS.items():
        for _ln, _lm in LENGTHS.items():
            MOVES[f"{_dn}_{_s}_{_ln}"] = (_d, _f, _lm)
DONE = "done"
STEP_M = LENGTHS["8cm"]

STEER_TEXT = {
    "hard_left": "with full LEFT steering", "left": "with half LEFT steering", "straight": "with wheels straight",
    "right": "with half RIGHT steering", "hard_right": "with full RIGHT steering",
}

LIDAR_MOUNT = LidarMount(x_m=0.18, y_m=0.03, yaw_deg=0.0)
SECTORS = ["front", "front_left_30", "front_left_60", "left", "rear_left_60", "rear_left_30",
           "rear", "rear_right_30", "rear_right_60", "right", "front_right_60", "front_right_30"]


@dataclass
class Observation:
    data: dict
    tof: dict[str, float]          # m, dùng cho lớp an toàn
    image_png: bytes | None = None

    def text(self) -> str:
        return json.dumps(self.data, ensure_ascii=False)


def _ray(segments, x, y, yaw, max_r=2.0) -> float:
    _, r = raycast((x, y, yaw), segments, beams=1, fov_rad=1e-6, max_range_m=max_r)
    v = float(r[0])
    return v if math.isfinite(v) else max_r


def predict(cfg: VehicleConfig, pose: Pose, move: str, repeats: int = 1, n: int = 8) -> list[Pose]:
    """Đường đi lý tưởng của nước `move` lặp `repeats` lần (không tính trễ cơ cấu)."""
    d, f, length = MOVES[move]
    steer = f * cfg.max_steer
    out = [pose]
    for _ in range(n * repeats):
        out.append(integrate_bicycle(out[-1], d * length / n, steer, 1.0, cfg.wheelbase))
    return out


def path_hits(cfg: VehicleConfig, scenario: Scenario, path: list[Pose], margin: float = 0.0) -> bool:
    return any(not check_motion(cfg, a, b, scenario.obstacles, scenario.bounds, margin).ok
               for a, b in zip(path, path[1:]))


def _goal_err(p: Pose, goal: Pose) -> list[float]:
    return [round(p.distance_to(goal) * 100, 1), round(math.degrees(wrap_angle(goal.yaw - p.yaw)), 1)]


def render_bev(scenario: Scenario, cfg: VehicleConfig, pose: Pose, goal: Pose, px: int = 448) -> bytes:
    """Ảnh nhìn từ trên xuống: tường/vật cản xám, ô đích viền xanh lá, xe xanh dương có mũi tên hướng."""
    import cv2
    b = scenario.bounds
    s = (px - 20) / max(b.xmax - b.xmin, b.ymax - b.ymin)

    def P(x, y):
        return (int(10 + (x - b.xmin) * s), int(px - 10 - (y - b.ymin) * s))
    img = np.full((px, px, 3), 255, np.uint8)
    cv2.rectangle(img, P(b.xmin, b.ymax), P(b.xmax, b.ymin), (60, 60, 60), 2)
    for o in scenario.obstacles:
        cv2.fillPoly(img, [np.array([P(*c) for c in o.corners()], np.int32)], (150, 150, 150))
    cv2.polylines(img, [np.array([P(*c) for c in body_corners(cfg, goal)], np.int32)], True, (40, 170, 40), 2)
    cv2.fillPoly(img, [np.array([P(*c) for c in body_corners(cfg, pose)], np.int32)], (220, 120, 40))
    hx, hy = pose.to_world(cfg.wheelbase + cfg.front_overhang + 0.06, 0.0)
    cv2.arrowedLine(img, P(pose.x, pose.y), P(hx, hy), (0, 0, 200), 2, tipLength=0.3)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


def observe(scenario: Scenario, cfg: VehicleConfig, pose: Pose, goal: Pose, history: list[str],
            step: int, max_steps: int, cusps: int, *, lookahead: bool = False, image: bool = False) -> Observation:
    segs = scenario_segments(scenario, walls_from_bounds=True, room_margin_m=0.0)
    gx, gy = pose.to_body(goal.x, goal.y)
    dyaw = math.degrees(wrap_angle(goal.yaw - pose.yaw))
    sensor = LIDAR_MOUNT.sensor_pose(pose)
    angles, ranges = raycast((sensor.x, sensor.y, sensor.yaw), segs, beams=360, max_range_m=3.0)
    lidar = {}
    for k, name in enumerate(SECTORS):
        center = math.radians(30 * k)
        d = np.abs((angles - center + math.pi) % (2 * math.pi) - math.pi)
        sel = ranges[d <= math.radians(15)]
        sel = sel[np.isfinite(sel)]
        lidar[name] = round(float(sel.min()) * 100) if len(sel) else 300
    W = cfg.width
    fx, rx = cfg.wheelbase + cfg.front_overhang, -cfg.rear_overhang
    tof = {}
    for name, (bx, by, ang) in {"front": (fx, 0.0, 0.0), "rear": (rx, 0.0, math.pi),
                                "left": (cfg.wheelbase / 2, W / 2, math.pi / 2),
                                "right": (cfg.wheelbase / 2, -W / 2, -math.pi / 2)}.items():
        wx, wy = pose.to_world(bx, by)
        tof[name] = _ray(segs, wx, wy, pose.yaw + ang, max_r=1.3)
    data = {
        "goal_in_car_frame": {"ahead_cm": round(gx * 100, 1), "left_cm": round(gy * 100, 1),
                              "heading_error_deg": round(dyaw, 1)},
        "distance_to_goal_cm": round(math.hypot(gx, gy) * 100, 1),
        "tolerance": {"position_cm": round(scenario.goal.tolerance_xy * 100, 1),
                      "heading_deg": round(math.degrees(scenario.goal.tolerance_yaw), 1)},
        "lidar_min_distance_cm_by_direction": lidar,
        "bumper_distance_cm": {k: round(v * 100) for k, v in tof.items()},
        "car": {"length_cm": round(cfg.length * 100, 1), "width_cm": round(W * 100, 1),
                "min_turning_radius_cm": round(cfg.min_turn_radius * 100, 1),
                "reference_point": "center of rear axle"},
        "last_moves": history[-8:],
        "direction_changes_so_far": cusps,
        "step": step, "max_steps": max_steps,
    }
    if lookahead:
        table = {}
        for m in MOVES:
            one = predict(cfg, pose, m, 1)
            three = predict(cfg, pose, m, 3)
            table[m] = {"after_once": _goal_err(one[-1], goal), "after_3_times": _goal_err(three[-1], goal),
                        "hits_obstacle_once": path_hits(cfg, scenario, one),
                        "hits_obstacle_within_3": path_hits(cfg, scenario, three)}
        data["predicted_result_per_move"] = {
            "format": "[distance_to_goal_cm, heading_error_deg] after the move", "moves": table}
    png = render_bev(scenario, cfg, pose, goal) if image else None
    return Observation(data, tof, png)


class GreedyBrain:
    """Mốc so sánh cục bộ: chọn nước đi một nhịp làm giảm sai lệch nhiều nhất mà không va chạm."""
    name = "greedy_local"

    def __init__(self, cfg: VehicleConfig):
        self.cfg = cfg
        self.calls = 0
        self.latencies: list[float] = []
        self.tokens = 0

    def decide(self, obs: Observation, scenario: Scenario, pose: Pose, goal: Pose) -> str:
        t0 = time.perf_counter()
        self.calls += 1
        g = scenario.goal
        if pose.distance_to(goal) <= g.tolerance_xy * 0.8 and abs(wrap_angle(pose.yaw - goal.yaw)) <= g.tolerance_yaw * 0.8:
            self.latencies.append(time.perf_counter() - t0)
            return DONE
        best, best_cost = None, math.inf
        for m in MOVES:
            path = predict(self.cfg, pose, m)
            if path_hits(self.cfg, scenario, path):
                continue
            p = path[-1]
            cost = p.distance_to(goal) + 0.15 * abs(wrap_angle(p.yaw - goal.yaw))
            if cost < best_cost:
                best, best_cost = m, cost
        self.latencies.append(time.perf_counter() - t0)
        return best or DONE


def read_gemini_key() -> str | None:
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, "GEMINI_API_KEY")[0] or None
    except OSError:
        return None


INSTRUCTIONS = (
    "You are the driving brain of a small car-like robot (front-wheel steering, cannot move sideways) that must park "
    "at the goal pose. Each turn you choose exactly ONE short move; after it the car stops and you are asked again. "
    "Coordinates are in the car frame: 'ahead_cm' is how far the goal is in front of the car (negative = behind), "
    "'left_cm' is how far to the left (negative = right), 'heading_error_deg' is how much the car must still rotate "
    "counter-clockwise to match the goal heading (negative = clockwise). Driving forward with left steering turns the "
    "car counter-clockwise; driving in reverse with left steering turns it clockwise. Avoid obstacles: the lidar and "
    "bumper distances show free space around the car. Answer 'done' only when the car is within the position and "
    "heading tolerance. Prefer few direction changes."
)
INSTRUCTIONS_LOOKAHEAD = INSTRUCTIONS + (
    " The field 'predicted_result_per_move' gives, for every move, the distance and heading error to the goal after "
    "doing it once and after repeating it 3 times, and whether that would hit an obstacle. Never pick a move that hits "
    "an obstacle. Think several moves ahead like a human parking: in a tight spot it is normal to first move AWAY "
    "from the goal (e.g. pull forward to straighten up) before reversing in. Use the 3 cm moves for fine adjustment "
    "near the goal. Avoid going back and forth without progress."
)
INSTRUCTIONS_IMAGE = (" The image is a top-down view of the whole area: grey = walls and obstacles, blue = the car "
                      "(red arrow = where its front points), green outline = the goal parking pose.")


@dataclass
class GeminiBrain:
    lookahead: bool = False
    image: bool = False
    model: str = "gemini-decision-1"
    min_interval_s: float = 0.32           # dưới 200 yêu cầu/phút của gói miễn phí
    calls: int = 0
    tokens: int = 0
    latencies: list[float] = field(default_factory=list)
    errors: int = 0
    probs: list[dict] = field(default_factory=list)

    def __post_init__(self):
        key = read_gemini_key()
        if not key:
            raise RuntimeError("Chưa có GEMINI_API_KEY trong biến môi trường")
        from google import genai
        self.client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        self._last = 0.0
        self.name = "gemini" + ("+du_doan" if self.lookahead else "") + ("+anh" if self.image else "")
        self.criteria = {}
        for m, (d, f, length) in MOVES.items():
            steer = m.split("_", 1)[1].rsplit("_", 1)[0]
            way = "drive FORWARD" if d > 0 else "drive BACKWARD (reverse)"
            self.criteria[m] = f"{way} {length * 100:.0f} cm {STEER_TEXT[steer]}"
        self.criteria[DONE] = "stop here: the car is already within tolerance of the goal"
        self.instructions = (INSTRUCTIONS_LOOKAHEAD if self.lookahead else INSTRUCTIONS) + \
                            (INSTRUCTIONS_IMAGE if self.image else "")

    def decide(self, obs: Observation, scenario: Scenario, pose: Pose, goal: Pose) -> str:
        wait = self.min_interval_s - (time.perf_counter() - self._last)
        if wait > 0:
            time.sleep(wait)
        if obs.image_png is not None:
            content = [{"type": "image", "data": base64.b64encode(obs.image_png).decode(), "mime_type": "image/png"},
                       {"type": "text", "text": obs.text()}]
        else:
            content = obs.text()
        for attempt in range(4):
            t0 = time.perf_counter()
            try:
                res = self.client.decisions.create(
                    model=self.model, input=content,
                    questions={"next_move": {"type": "choice", "instructions": self.instructions,
                                             "criteria": self.criteria}})
            except Exception:
                self.errors += 1
                time.sleep(1.5 * (attempt + 1))
                continue
            self._last = time.perf_counter()
            self.latencies.append(self._last - t0)
            self.calls += 1
            usage = getattr(res, "usage", None)
            self.tokens += int(getattr(usage, "total_input_tokens", 0) or 0)
            ans = res.answers["next_move"]
            self.probs.append(dict(getattr(ans, "probabilities", {}) or {}))
            choice = ans.choice
            return choice if choice in MOVES or choice == DONE else DONE
        raise RuntimeError("Gemini Decisions API lỗi liên tiếp 4 lần")
