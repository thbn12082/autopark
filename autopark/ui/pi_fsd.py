"""Màn hình mỏng cho phiên Pi. Không có đường gửi lệnh ga tay qua kênh này."""
from concurrent.futures import ThreadPoolExecutor
import math
from secrets import token_hex
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from autopark.lidar.pose_config import load_lidar_pose_config
from autopark.perception.live_obstacles import scan_evidence
from autopark.storage.scenario_store import CONFIGS_DIR, load_vehicle_config
from autopark.transport.pi_console import display_scan, plan_digest
from autopark.transport.pi_stream import PiStream
from autopark.ui.lidar_live_gl import LiveLidarGL
from autopark.ui.lidar_schematic import PlanOverlay


def overlay(plan, pose, speed):
    """Đổi đường cố định trong phòng sang hệ trục sau ở đúng tỷ lệ mét."""
    x, y, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    rotation = np.array(((c, -s), (s, c)))
    paths = tuple(((np.asarray(xy) - (x, y)) @ rotation, sign) for sign, xy in plan["legs"])
    gx, gy, angle = plan["goal"]
    goal = (*((np.asarray((gx, gy)) - (x, y)) @ rotation), math.remainder(angle-yaw, math.tau))
    return PlanOverlay(path=paths, goal=goal, lights=1 if speed > .01 else -1 if speed < -.01 else 0)


class PiView(QWidget):
    def __init__(self, command, *, initial=None):
        super().__init__()
        self.setWindowTitle("AutoPark · FSD trên Pi")
        self.resize(1160, 770)
        self.setStyleSheet("""
            QWidget {background:#0c141f; color:#dae7f4; font: 14px 'Segoe UI'}
            QPushButton {padding:9px 18px; background:#223348; border-radius:8px}
            QPushButton:checked, QPushButton#drive {background:#96bbff;color:#101826}
            QPushButton#stop {background:#a63744}
            QPushButton:disabled, QPushButton#drive:disabled {background:#182434; color:#688097}
        """)
        self.goal = (.50, 0., 0.)
        self.pending = self.plan = self.ticket = self.request_id = None
        self.request_at = -math.inf
        self.stop_id = self.start_at = None
        self.review = self.sent_start = None
        self.active = False
        self.awaiting_plan = False
        self.editing = True
        self.received = self.scan_at = -math.inf
        x, y, self.yaw = load_lidar_pose_config().mount.as_tuple()
        self.mount = (x,y)
        self.view = LiveLidarGL(self, lidar_xy=self.mount)
        self.view.set_vehicle_config(load_vehicle_config(CONFIGS_DIR/"vehicle_measured.json"))
        self.view.on_goal_selected = self.select_goal
        self.view.set_plan_overlay(PlanOverlay(goal=self.goal))
        self.view.use_preset("tren")
        self.note = QLabel("Đang kết nối Pi…")
        self.note.setMinimumWidth(100)
        self.note.setWordWrap(True)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        layout.addWidget(self.view, 1)
        for label, key in (("FSD 2D","tren"),("FSD 3D","bam_sau")):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setChecked(key == "tren")
            button.clicked.connect(lambda checked=False, key=key: self.view.use_preset(key))
            bar.addWidget(button)
        bar.addWidget(self.note, 1)
        self.make = QPushButton("Lập đường")
        self.make.setToolTip("Dùng bản đồ hiện tại. Ctrl+R để quét lại khi đổi sa bàn.")
        self._refresh_map = QShortcut(QKeySequence("Ctrl+R"), self)
        self._refresh_map.activated.connect(self.refresh_map)
        self.run = QPushButton("Đi bám đường")
        self.run.setObjectName("drive")
        stop = QPushButton("DỪNG")
        stop.setObjectName("stop")
        stop.setShortcut("Esc")
        for button in (self.make, self.run, stop):
            button.setAutoDefault(False)
            bar.addWidget(button)
        self.disable()
        stop.clicked.connect(self.stop)
        self.make.clicked.connect(self.request_plan)
        self.run.clicked.connect(self.start)
        self._command = tuple(command)
        self._initial = tuple(initial or command)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fsd-view")
        self._draw = self._scan = None
        self._attempt = self._generation = 0
        self._lost_plan = None
        self._retried = False
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self._connect)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.watch)
        self.timer.start(20)
        self.client = None
        self._connect()

    def _connect(self):
        if not self.timer.isActive():
            return
        self._generation += 1
        self._opened = time.monotonic()
        self.client = PiStream(self._initial if self._generation == 1 else self._command)

    def disable(self):
        self.make.setEnabled(False)
        self.run.setEnabled(False)
        self.view.set_goal_editable(False)

    def select_goal(self, x, y, yaw):
        if self.active or not self.view.goal_editable:
            return
        if self.request_id is not None:
            # Thu hồi cả quyền trên Pi ngay khi sửa đích, trước lúc
            # người dùng bấm Lập đường. Không gửi lặp theo từng pixel.
            self.stop()
        self.goal = (float(x), float(y), float(yaw))
        self.editing = True
        self.review = self.plan = self.ticket = None
        self.view.set_goal_editable(True)
        self.run.setEnabled(False)
        self.view.set_plan_overlay(PlanOverlay(goal=self.goal))

    def request_plan(self):
        self._lost_plan = None
        self._retried = False
        self._submit_goal()

    def refresh_map(self):
        if self.active or self.pending or self.stop_id or not self.make.isEnabled():
            return
        self._lost_plan = None
        self._retried = False
        self._submit_goal(refresh=True)

    def _submit_goal(self, *, refresh=False):
        if self.make.isEnabled() and not self.active and self.stop_id is None:
            self.disable()
            self.plan = self.ticket = self.review = self.sent_start = None
            self.view.set_plan_overlay(PlanOverlay(goal=self.goal))
            self.request_id = token_hex(12)
            self.request_at = time.monotonic()
            self.pending = {"op": "plan", "goal": self.goal, "request_id":self.request_id}
            if refresh:
                self.pending["refresh"] = True
            self.editing = False
            self.awaiting_plan = True
            self.note.setText("Đang lập đường…")

    def start(self):
        self._lost_plan = None
        if self.run.isEnabled() and self.ticket and self.review and not self.active:
            self.disable()
            self.pending = {"op":"start", "ticket":self.ticket, "request_id":self.request_id,
                            "review":self.review}
            self.ticket = None
            self.active = True

    def stop(self):
        self._lost_plan = None
        self.pending = self.ticket = self.plan = self.request_id = None
        self.review = self.sent_start = self.start_at = None
        self.view.set_plan_overlay(PlanOverlay(goal=self.goal))
        self.awaiting_plan = False
        self.editing = True
        self.disable()
        if self.client and not self.client.closed:
            self.stop_id = token_hex(12)
            self.client.submit({"op":"stop", "stop_id":self.stop_id})
        self.note.setText("Đã yêu cầu dừng")

    def receive(self, packet, now):
        fresh = now-self.scan_at < .25
        route = packet.get("route")
        same_request = self.request_id and packet.get("request_id") == self.request_id
        drawing = None
        if same_request and packet.get("ticket") and packet.get("plan"):
            key = plan_digest(self.request_id, packet["ticket"], packet["plan"])
            if key == route:
                drawing = key, packet["plan"]
        if self.stop_id is not None:
            # Dữ liệu A có thể vẫn đang trên đường truyền. Chờ đúng lần
            # thu hồi, không dùng proof của A để gửi yêu cầu B.
            if (packet.get("stop_id") != self.stop_id or packet["running"]
                    or packet.get("planning") or packet.get("ticket") or route or packet["ready"]):
                return
            self.stop_id = None
        if self.pending:
            # Kiểm cả khung vừa nhận, không dựa vào màu nút của khung cũ.
            msg, self.pending = self.pending, None
            if msg["op"] == "start":
                if (not same_request or not fresh or not packet["ready"] or packet["running"]
                        or packet.get("planning") or msg["ticket"] != packet["ticket"]
                        or msg["review"] != route or route != self.review or not self.plan
                        or plan_digest(self.request_id, msg["ticket"], self.plan) != route):
                    self.active = False
                    self.stop()
                    return
                self.sent_start = route
                self.start_at = now
            if not self.client.submit(msg):
                self.stop()
            return
        if self.request_id and not same_request:
            if packet["running"] or now-self.request_at > 1.:
                self.stop()
            return
        if self.start_at is not None:
            # Trong lúc chờ Pi nhận START, một khung READY cũ không được
            # mở lại thao tác đổi đích hoặc phát lại lệnh vừa gửi.
            if not packet["running"] and route == self.sent_start:
                if now-self.start_at > 1.:
                    self.stop()
                else:
                    return
            self.start_at = None
        # Chỉ phục hồi một đích chưa hề START khi vé bị thu ngay
        # trong cùng phiên. Mất SSH hẳn hoặc người dùng sửa đích thì bỏ.
        idle = packet.get("stationary") or {}
        can_recover = (same_request and not self.editing and not self.active
                       and not self._retried and not self.awaiting_plan
                       and not self.sent_start and not self.start_at and not self.stop_id
                       and not route and not packet.get("ticket") and not packet.get("planning")
                       and not packet["running"] and not packet.get("final_goal")
                       and not packet.get("stop_id"))
        if can_recover and self.review and self.plan and self.ticket:
            self._lost_plan = (self.request_id, tuple(self.goal), now)
        if not can_recover:
            self._lost_plan = None
        self.active = packet["running"]
        if not self.active and (not route or route != self.review):
            self.review = self.ticket = self.plan = None
        if drawing and drawing[0] == route and not self.editing and not self.active:
            self.review, self.plan = drawing
        self.awaiting_plan = bool(packet.get("planning"))
        self.ticket = (packet["ticket"] if self.plan and self.review == route and not self.editing
                       and route != self.sent_start and not self.active else None)
        if self.plan and packet.get("pose") and not self.editing:
            layer = overlay(self.plan, packet["pose"], packet.get("speed") or 0.)
            self.view.set_plan_overlay(layer)
            self.goal = layer.goal
        elif not self.active:
            if same_request and not self.editing and packet.get("final_goal") is not None:
                self.goal = tuple(packet["final_goal"])
            self.view.set_plan_overlay(PlanOverlay(goal=self.goal))
        shown = (fresh and self.ticket and self.plan and self.view.plan_overlay.path
                 and packet.get("pose") and route == self.review)
        self.client.review(route if shown else None)
        self.make.setEnabled(fresh and packet["can_plan"])
        self.run.setEnabled(bool(packet["ready"] and shown and not self.awaiting_plan))
        self.view.set_goal_editable(fresh and not self.active and not self.awaiting_plan)
        self.note.setText(packet["note"])
        if self._lost_plan is not None:
            request_id, goal, since = self._lost_plan
            if request_id != self.request_id or tuple(self.goal) != goal or now-since > 10.:
                self._lost_plan = None
            elif (self.make.isEnabled() and now-since >= .5 and idle.get("state") == "DISARMED"
                  and idle.get("effort") == 0. and idle.get("fault") == "NONE" and idle.get("fresh")):
                # Vé, mã yêu cầu và đường đều phải được tạo và duyệt lại.
                self._lost_plan = None
                self._retried = True
                self._submit_goal()

    def _draw_latest(self, now):
        if self._draw is not None and self._draw.done():
            job, self._draw = self._draw, None
            if (self._job_id == self._generation and now-self._job_time < .25
                    and not job.cancelled() and job.exception() is None):
                self.view.set_evidence(job.result())
                self.scan_at = self._job_time
        if self._scan and self._draw is None:
            self._job_time, scan = self._scan
            self._scan = None
            self._job_id = self._generation
            if now-self._job_time < .25:
                self._draw = self._pool.submit(scan_evidence, display_scan(scan, self._job_time),
                                               self.mount, self.yaw, body=self.view.body, include_floor=False)

    def watch(self):
        if not self.client:
            return
        now = time.monotonic()
        visible = self.isVisible() and not self.isMinimized()
        item, scan = self.client.take(visible)
        if self.client.closed or now-max(self.received, self._opened) > (1.5 if math.isfinite(self.received) else 10.):
            self.ended()
            return
        if not visible:
            if self.active or self.pending:
                self.stop()
            return
        if scan:
            self._scan = scan
        self._draw_latest(now)
        if item:
            self.received, packet = item
            self._attempt = 0
            if now-self.received < .25:
                try:
                    self.receive(packet, self.received)
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.stop()
                    return
        if now-self.received > .25 or now-self.scan_at > .25:
            self.disable()
            if self.stop_id is None and (self.active or self.pending):
                self.stop()
                self.active = False
            if now-self.scan_at > .75 and self.view.evidence is not None:
                self.view.set_evidence(None)
                self.note.setText("Chờ dữ liệu C1 mới")

    def ended(self):
        """Quên toàn bộ quyền phiên cũ. Chỉ nối lại kênh hiển thị, không gửi START."""
        self.disable()
        client, self.client = self.client, None
        client.close()
        self._lost_plan = None
        self._scan = self.pending = self.ticket = self.request_id = self.plan = None
        self.review = self.stop_id = self.start_at = self.sent_start = None
        self.active = self.awaiting_plan = False
        self.editing = True
        self.scan_at = self.received = -math.inf
        self.view.set_plan_overlay(PlanOverlay(goal=self.goal))
        self.view.set_evidence(None)
        self._attempt = min(5, self._attempt+1)
        delay = min(8000, 500 * 2**(self._attempt-1))
        self.note.setText(f"{client.error} · đang nối lại")
        self._retry.start(delay)

    def closeEvent(self, event):
        self._retry.stop()
        self.timer.stop()
        if self.client:
            self.stop()
            self.client.close()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.view.shutdown()
        super().closeEvent(event)


def run_remote(command, *, initial=None):
    app = QApplication.instance() or QApplication([])
    view = PiView(command, initial=initial)
    view.show()
    return app.exec()
