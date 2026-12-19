"""Read-only teaching view of the current simulation's structured planning trace.

The UI never infers planner stages from result messages or runs a planner. An
absent trace is supported while old sessions/tests migrate to the trace API.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from autopark.planning.portfolio import default_ladder
from autopark.ui import theme


# Explanations of the actual default portfolio, not claims about a running job.
_LESSONS = {
    "nối trực tiếp": ("Reeds–Shepp nối trực tiếp", "Thử cung thẳng/cong, không đổi chiều."),
    "gộp-nhanh": ("Lưới trạng thái + nhịp gộp", "A* dùng cả nhịp tiến hoặc lùi cho mỗi bước."),
    "gộp-kỹ": ("Lưới trạng thái + nhịp gộp", "Tìm lâu hơn trên cùng lưới."),
    "ngẫu nhiên": ("RRT-Connect + Reeds–Shepp", "Lấy mẫu, nối hai cây đầu–đích."),
    "lưới mịn": ("Hybrid A* mịn + nhịp gộp", "Duyệt lưới tư thế mịn + nhịp gộp."),
}
# Chỉ rút gọn tên mặc định. Giữ nguyên nếu phiên báo thuật toán khác.
_SHORT_NAMES = {
    "nối trực tiếp": "Reeds–Shepp",
    "gộp-nhanh": "A* gộp · nhanh",
    "gộp-kỹ": "A* gộp · kỹ",
    "ngẫu nhiên": "RRT-Connect",
    "lưới mịn": "Hybrid A* mịn",
}
_PHASES = {
    "untried": ("Chưa thử", theme.TEXT_FAINT),
    "queued": ("Chờ thử", theme.TEXT_DIM),
    "searching": ("Đang tìm", theme.ACCENT),
    "verifying": ("Đang kiểm chứng", theme.WARN),
    "rejected": ("Chưa nhận", theme.DANGER),
    "accepted": ("Được chọn", theme.OK),
    "skipped": ("Bỏ qua", theme.TEXT_FAINT),
    "finished": ("Đã kết thúc", theme.TEXT_DIM),
    "cancelled": ("Đã hủy", theme.WARN),
}


class _BriefLabel(QLabel):
    """Một dòng gọn trên bảng, lưu toàn văn cho chú giải khi rê chuột."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.full_text = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setText(text)

    def setText(self, text):
        self.full_text = str(text)
        self.setToolTip(self.full_text)
        self.setAccessibleName(self.full_text)
        self._fit_text()

    def _fit_text(self):
        metrics = self.fontMetrics()
        text = " ".join(self.full_text.split())
        self.setFixedHeight(metrics.lineSpacing() + 2)
        super().setText(metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(1, self.contentsRect().width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()


class _RungRow(QFrame):
    def __init__(self, number, name, algorithm, explanation, parent=None):
        super().__init__(parent)
        self.name = name
        self.default_algorithm = algorithm
        self.phase = "untried"
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setObjectName("traceRung")
        self.number = number
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(10)
        self.marker = QLabel()
        self.marker.setFixedSize(26, 26)
        self.marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = _BriefLabel()
        self.status = QLabel()
        self.description = _BriefLabel(explanation, parent=self)
        self.description.hide()
        layout.addWidget(self.marker)
        layout.addWidget(self.title, 1)
        layout.addWidget(self.status)

    def refresh(self, event, *, phase=None, selected=False):
        self.phase = phase or (event.phase if event is not None else "untried")
        state, color = _PHASES.get(self.phase, (self.phase, theme.TEXT_DIM))
        if self.phase == "accepted" and not selected:
            state, color = "Ứng viên", theme.WARN
        algorithm = getattr(event, "algorithm", "") or self.default_algorithm
        title = _SHORT_NAMES.get(self.name, algorithm) if algorithm == self.default_algorithm else algorithm
        active = self.phase in ("searching", "verifying", "accepted")
        text_color = theme.TEXT if active else theme.TEXT_DIM
        self.title.setStyleSheet(f"font-size:14px;font-weight:600;color:{text_color};")
        self.title.setText(title)
        mark = {"skipped": "–", "rejected": "×", "cancelled": "×"}.get(self.phase, str(self.number))
        self.marker.setText("✓" if selected else mark)
        self.marker.setStyleSheet(f"background:{theme.SURFACE_2};border-radius:13px;"
                                  f"font-size:14px;font-weight:600;color:{color};")
        self.status.setText("Đang kiểm" if self.phase == "verifying" else state)
        self.status.setStyleSheet(f"font-size:13px;font-weight:600;color:{color};")
        self.status.setVisible(active and not selected)
        background = theme.SURFACE_2 if active else "transparent"
        self.setStyleSheet(f"QFrame#traceRung {{background:{background};border-radius:9px;}}"
                           f"QFrame#traceRung:focus {{border:1px solid {theme.ACCENT};}}")
        detail = getattr(event, "detail", "")
        tip = "\n".join(part for part in (algorithm, self.description.full_text, state, detail, _metrics(event)) if part)
        self.setToolTip(tip)
        for label in (self.marker, self.title, self.status):
            label.setToolTip(tip)
        self.setAccessibleName(f"Nấc {self.number}: {algorithm}. {state}. {detail}")
        self.setAccessibleDescription(tip)


def _metrics(event):
    if event is None:
        return ""
    parts = []
    if event.elapsed > 0:
        parts.append(f"{event.elapsed:.2f} s")
    if event.expanded is not None:
        parts.append(f"{event.expanded:,} nút mở")
    if event.length_m is not None:
        parts.append(f"{event.length_m:.2f} m")
    if event.cusps is not None:
        parts.append(f"{event.cusps} đổi chiều")
    return " · ".join(parts)


class PlanningExplainerPanel(QFrame):
    """Five-tier explainer, refreshed by the simulation window's existing tick."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("planningExplainer")
        self.setAccessibleName("Giải thích thuật toán tìm đường đỗ xe")
        self.setStyleSheet(f"""
            QFrame#planningExplainer {{background:{theme.BG};border:1px solid {theme.BORDER_SOFT};border-radius:12px;}}
            QFrame#planningExplainer QLabel {{color:{theme.TEXT};background:transparent;border:none;}}
            QScrollArea {{border:none;background:transparent;}}
        """)
        self._last_key = None
        self.accepted_rung = None
        self.last_attempted_rung = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 10)
        outer.setSpacing(8)
        self.heading = QLabel("Thuật toán tìm đường")
        self.heading.setStyleSheet("font-size:16px;font-weight:600;padding:2px 8px 4px;")
        outer.addWidget(self.heading)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setAccessibleName("Tiến trình và giải thích năm nấc tìm đường")
        body = QWidget()
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll)
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 0, 0)
        # Giữ bản chi tiết cho chú giải và trình đọc màn hình, không chiếm dòng trên sa bàn.
        self.summary = _BriefLabel(parent=self)
        self.outcome = _BriefLabel(parent=self)
        self.metrics = _BriefLabel(parent=self)
        self.reason_title = QLabel(self)
        self.reason = _BriefLabel(parent=self)
        for label in (self.summary, self.outcome, self.metrics, self.reason_title, self.reason):
            label.hide()
        self.rows = {}
        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(6)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        content.addLayout(self._rows_layout)
        for rung in default_ladder():
            algorithm, how = _LESSONS.get(rung.name, (rung.name, rung.note))
            self._add_row(rung.name, algorithm, how)
        self._default_names = tuple(self.rows)
        content.addStretch(1)

    def _add_row(self, name, algorithm, how):
        row = _RungRow(len(self.rows) + 1, name, algorithm, how)
        self.rows[name] = row
        self._rows_layout.addWidget(row)
        row.refresh(None)

    def refresh(self, session):
        events = tuple(getattr(session, "planning_trace", ()) or ())
        state = getattr(session.state, "value", session.state)
        result = getattr(session, "plan_result", None)
        status = getattr(result, "status", None)
        has_path = getattr(session, "trajectory", None) is not None
        key = (id(session), state, events, status, has_path)
        if key == self._last_key:
            return
        self._last_key = key
        self._render(events, state, status, has_path)

    def _render(self, events, state, status, has_path):
        latest = {event.rung: event for event in events if event.rung}
        terminal = next((event for event in reversed(events)
                         if not event.rung and event.phase in ("finished", "cancelled")), None)
        accepted = next((event for event in reversed(events) if event.phase == "accepted" and event.rung), None)
        attempt = next((event for event in reversed(events)
                        if event.rung and event.phase in ("searching", "verifying", "rejected")), None)
        cancelled = status == "CANCELLED" or (terminal is not None and terminal.phase == "cancelled")
        selected = (accepted if accepted is not None and latest[accepted.rung].phase == "accepted"
                    and status == "OK" and has_path and not cancelled
                    and state not in ("EDITING", "PLANNING") else None)
        self.accepted_rung = selected.rung if selected else None
        self.last_attempted_rung = attempt.rung if attempt else None
        for name in tuple(self.rows):
            if name not in self._default_names and name not in latest:
                row = self.rows.pop(name)
                self._rows_layout.removeWidget(row)
                row.deleteLater()
        # Custom ladders still report their actual algorithm rather than borrowing
        # the educational description of an unrelated default rung.
        for event in events:
            if event.rung and event.rung not in self.rows:
                self._add_row(event.rung, event.algorithm or event.rung, "Cấu hình riêng của lượt tìm đường.")
        for name, row in self.rows.items():
            event = latest.get(name)
            phase = None
            ended = state != "PLANNING" or cancelled or terminal is not None
            if event is not None and event.phase == "accepted" and selected is None and ended:
                phase = "cancelled" if cancelled else "finished"
            if event is not None and event.phase in ("searching", "verifying", "queued") and ended:
                phase = "cancelled" if cancelled else "finished"
            row.refresh(event, phase=phase, selected=selected is not None and selected.rung == name)

        current = next((event for event in reversed(events)
                        if event.rung and event.phase in ("searching", "verifying", "rejected", "accepted")), None)
        measured = selected or terminal or (current if state == "PLANNING" else None)
        self.metrics.setText(_metrics(measured))
        self.reason_title.setText("Vì sao có nhiều nấc?")
        self.reason.setText("Tìm hình học → kiểm chứng xe bám đường.")
        if cancelled:
            summary, outcome = "Đã hủy tìm đường", "Không có đường được chọn cho lượt này."
        elif state == "PLANNING":
            active = next((event for event in reversed(events)
                           if event.rung and event.phase in ("searching", "verifying")), None)
            if active is not None and latest[active.rung].phase == active.phase and terminal is None:
                algorithm = active.algorithm or self.rows[active.rung].default_algorithm
                if active.phase == "verifying":
                    summary = f"Kiểm chứng · {algorithm}"
                    outcome = "Đã có hình học; đang thử xe bám đường."
                else:
                    summary = f"Đang tìm · {algorithm}"
                    outcome = "Chưa có đường được nhận cho lượt này."
                self.reason_title.setText("Nấc hiện tại")
                self.reason.setText(active.detail or self.rows[active.rung].description.full_text)
                prior = next((event for event in reversed(events[:events.index(active)])
                              if event.rung and event.rung != active.rung
                              and event.phase in ("rejected", "skipped", "verifying")), None)
                if prior is not None:
                    self.reason_title.setText("Vì sao chuyển nấc?")
                    self.reason.setText(f"{prior.rung}: {prior.detail or _PHASES[prior.phase][0]}")
            else:
                if terminal is not None:
                    summary, outcome = "Đã kết thúc tìm kiếm", "Chờ phiên nhận kết quả."
                    self.reason_title.setText("Kết quả lượt tìm")
                    self.reason.setText(terminal.detail or "Bộ tìm kiếm đã kết thúc.")
                elif current is not None and current.phase == "rejected":
                    summary = f"Chưa nhận · {current.rung}"
                    outcome = "Chờ quyết định tiếp theo của bộ tìm kiếm."
                    self.reason_title.setText("Kết quả nấc vừa thử")
                    self.reason.setText(current.detail or "Ứng viên chưa được nhận.")
                else:
                    summary, outcome = "Đang lập đường", "Chờ cập nhật từ bộ tìm kiếm."
        elif selected is not None:
            verified = any(event.rung == selected.rung and event.phase == "verifying" for event in events)
            algorithm = selected.algorithm or self.rows[selected.rung].default_algorithm
            summary = f"Đã chọn · {algorithm}"
            outcome = "Đã kiểm chứng xe bám đường." if verified else "Đã nhận hình học; chưa ghi nhận kiểm chứng."
            if attempt is not None and attempt.rung != selected.rung:
                outcome += f" Thử cuối: {attempt.rung}."
            self.reason_title.setText("Kết quả lựa chọn")
            self.reason.setText(selected.detail or "Bộ lập đường đã nhận ứng viên này.")
        elif status not in (None, "OK") or terminal is not None:
            summary = "Lỗi lập đường" if status == "ERROR" else "Chưa có đường được nhận"
            outcome = "Không có kết quả sẵn sàng chạy."
            if not events:
                self.reason_title.setText("Kết quả lượt tìm")
                self.reason.setText(f"Backend trả về {status}; chưa có chi tiết trace.")
        else:
            summary = "Chưa chạy" if state == "EDITING" else "Chưa có trace kết quả"
            outcome = "Các nấc dưới đây mô tả cách tìm đường."

        if selected is None and (cancelled or state != "PLANNING") and events:
            last = terminal or next((event for event in reversed(events) if event.detail), None)
            if last is not None:
                self.reason_title.setText("Kết quả lượt tìm")
                self.reason.setText(last.detail or "Lượt tìm đường đã kết thúc.")
        self.summary.setText(summary)
        self.outcome.setText(outcome)
        tip = "\n".join(part for part in (summary, outcome, self.metrics.full_text,
                                         self.reason_title.text(), self.reason.full_text) if part)
        self.heading.setToolTip(tip)
        self.heading.setAccessibleDescription(tip)
        self.setAccessibleDescription(tip)
