"""Nhịp điều khiển FSD tách khỏi luồng vẽ, chỉ dùng cho phiên đã START."""

import sys
from threading import Event, Thread, get_ident
from time import perf_counter, sleep

from autopark.application.session import SessionState


def _confirm_neutral(io, result):
    """Chỉ đối chiếu sau DISARM trên cổng đang mượn, trong phần hạn còn lại."""
    result["neutral_confirmed"] = False
    receipt = result["disarm_evidence"]
    if not result["disarm_ack"] or not receipt.get("ack"):
        return
    # Gói RUNNING có thể tới giữa yêu cầu DISARM và ACK. Giữ mẫu cũ trong
    # last_telemetry_state, không dùng nó để kết luận về trạng thái sau ACK.
    result["board_state"] = None
    seq, ack_t, deadline = receipt["ack_seq"], receipt["ack_t"], receipt["deadline"]
    # Việc trả cổng vẫn phải kết thúc nếu đồng hồ I/O ngừng tiến.
    wall_deadline = perf_counter() + max(0., deadline - io.now())
    while io.connected and io.now() < deadline and perf_counter() < wall_deadline:
        sample = io.disarm_report(seq)
        if (sample.get("session") != receipt["session"] or sample.get("ack_seq") != seq
                or sample.get("ack_t") != ack_t):
            return
        if ack_t < sample.get("telemetry_t", -1.) <= deadline:
            result["disarm_evidence"] = sample
            result["board_state"] = sample["board_state"]
            if sample["fault"] or sample["board_state"] != "DISARMED":
                return
            if sample["effort"] == 0:
                result["neutral_confirmed"] = True
                return
        # Ga còn có thể đang giảm sau ACK. Không rút khung khỏi hàng đợi
        # dùng chung, không gửi lại lệnh lái hoặc kéo dài hạn DISARM.
        sleep(max(0., min(.005, deadline - io.now(), wall_deadline - perf_counter())))
        io.service(block=False)


class FsdControlLoop:
    """Một luồng duy nhất tiến phiên thật. Không mở cổng, ARM hay phát lại lệnh."""

    def __init__(self, session, *, clock=perf_counter):
        self.session = session
        self.link = session.run_link
        self.clock = clock
        self._cancel = Event()
        self._wake = None
        self._last_ui = clock()
        self._thread = Thread(target=self._run, name="fsd-control", daemon=False)
        self.frame = None
        self.result = None
        self._callback = None
        self.max_gap_s = 0.
        self.ticks = 0
        self.max_ui_gap_s = self.max_step_s = 0.
        self._ui_lost = False
        self.ui_age_at_stop = 0.
        self._ui_thread = None
        self._slow_pulse = None
        self._slow_stack = ()
        self._switch_interval = None

    def start(self):
        if (self.session.state != SessionState.RUNNING or self.link is None
                or self.session.run_link is not self.link or not self.link.realtime
                or self._thread.ident is not None):
            raise RuntimeError("Chưa có phiên FSD thời gian thực vừa được xác nhận")
        if getattr(self.link, "local_pi", False):
            # Lệnh DỪNG vẫn có hiệu lực nếu đến giữa lúc tính và gửi ga.
            self.link._control_cancel = self._cancel
            self._wake = getattr(self.link.pose_source, "control_wake", None)
        self._callback = self.link.on_trial_end
        self.link.on_trial_end = self._capture
        self._last_ui = self.clock()
        self._ui_thread = get_ident()
        # Qt, C1 và cổng Pi cần nhường CPU cho nhau trong phiên thật.
        # Khôi phục thiết lập cũ ngay khi vòng điều khiển kết thúc.
        if self.link.needs_control_loop and sys.getswitchinterval() > .001:
            self._switch_interval = sys.getswitchinterval()
            sys.setswitchinterval(.001)
        try:
            self._thread.start()
        except RuntimeError:
            self._restore_interval()
            self.link.on_trial_end = self._callback
            self.session.request_stop("Không khởi động được vòng bám đường")
            raise

    def _capture(self, result, commands, events):
        # Chốt phản hồi trước khi Qt bàn giao cổng cho luồng giao diện.
        if result.get("esp32_via_pi"):
            _confirm_neutral(self.link.io, result)
        trace = result.get("control_trace", ())
        times = [v["sent_t_io"] for v in trace if "sent_t_io" in v]
        max_send = max((b-a for a, b in zip(times, times[1:])), default=0.)
        result["control_loop"] = dict(ticks=self.ticks, max_gap_ms=round(self.max_gap_s*1000, 2),
                                      max_ui_gap_ms=round(max(self.ui_age_at_stop, self.max_ui_gap_s)*1000, 2),
                                      max_step_ms=round(self.max_step_s*1000, 2),
                                      max_send_gap_ms=round(max_send*1000, 2))
        if self._wake is not None:
            result["control_loop"].update(self.link.wait_timings())
        self.result = result, commands, events
        if self._slow_stack:
            result["control_loop"]["ui_delay_stack"] = self._slow_stack

    def _restore_interval(self):
        if self._switch_interval is not None:
            if abs(sys.getswitchinterval() - .001) < 1e-9:
                sys.setswitchinterval(self._switch_interval)
            self._switch_interval = None

    def _sample_ui_delay(self, last):
        """Mỗi lần khựng chỉ ghi tên hàm và dòng, không giữ frame hoặc dữ liệu giao diện."""
        self._slow_pulse = last
        try:
            frame = sys._current_frames().get(self._ui_thread)
            calls = []
            while frame is not None and len(calls) < 8:
                calls.append((frame.f_code.co_name, frame.f_lineno))
                frame = frame.f_back
            self._slow_stack = tuple(calls)
        except Exception:
            # Chẩn đoán không có quyền ảnh hưởng quyết định dừng.
            pass

    def pulse(self):
        # START có thể do luồng nền thực hiện. Đo trễ tại chính luồng
        # đang gửi nhịp giao diện thay vì lấy ngăn xếp của worker rỗi.
        self._ui_thread = get_ident()
        now = self.clock()
        gap = now - self._last_ui
        self.max_ui_gap_s = max(self.max_ui_gap_s, gap)
        if gap >= self.link.params.command_validity_s:
            self._ui_lost = True
        self._last_ui = now

    def request_stop(self):
        self._cancel.set()
        if self._wake is not None:
            self._wake.set()

    @property
    def running(self):
        return self._thread.is_alive()

    def finish(self):
        """Chỉ gọi từ chủ giao diện, sau khi dừng hoặc khi cần thu hồi cổng."""
        if self.running:
            self.request_stop()
        self._thread.join()
        callback, self._callback = self._callback, None
        if self.result is not None and callback is not None:
            callback(*self.result)

    def _run(self):
        previous = self.clock()
        s = self.session
        try:
            while s.simulating and s.run_link is self.link:
                now = self.clock()
                self.ticks += 1
                self.max_gap_s = max(self.max_gap_s, now - previous)
                previous = now
                if s.state == SessionState.RUNNING:
                    if self._cancel.is_set():
                        s.request_stop()
                    elif self._ui_lost or now - self._last_ui >= self.link.params.command_validity_s:
                        self.ui_age_at_stop = now - self._last_ui
                        s.request_stop("Giao diện FSD không còn phản hồi", code="FSD_UI_TIMEOUT",
                                       source="fsd_control")
                    elif now - self._last_ui >= .080 and self._last_ui != self._slow_pulse:
                        self._sample_ui_delay(self._last_ui)
                # Session tự đọc đồng hồ I/O. Mọi lệnh vẫn đi qua kiểm C1,
                # IMU, vật cản, hạn lệnh và trạng thái bo như ở nhịp cũ.
                # Xóa trước khi đọc để giữ tín hiệu đến trong lúc xử lý.
                if self._wake is not None:
                    self._wake.clear()
                results = s.advance(0.)
                if results:
                    self.frame = results[-1]
                elapsed = self.clock() - now
                self.max_step_s = max(self.max_step_s, elapsed)
                wait = max(0., s.PHYSICS_DT - elapsed)
                if s.state == SessionState.STOPPING:
                    sleep(wait)
                elif s.simulating:
                    # MirroredWorld chỉ nhận bước thực sau PHYSICS_DT. Nếu tín
                    # hiệu đến giữa hai bước, chờ đúng phần còn lại, không ngủ
                    # thêm cả nhịp và không tự tăng đồng hồ I/O.
                    if (self._wake is not None and self.link.waiting_for_pose
                            and s.state == SessionState.RUNNING and s.world is not None):
                        left = s.PHYSICS_DT - (self.link.session_time_now() - s.world.time)
                        if not self._cancel.is_set():
                            self._wake.wait(max(0., left))
                    else:
                        self._cancel.wait(wait)
        except Exception as exc:
            # Thu hồi quyền dù bộ quan sát, điều khiển hoặc ghi log có lỗi.
            s.abort_control(exc)
        finally:
            self._restore_interval()
