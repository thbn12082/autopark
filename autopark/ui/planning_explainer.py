"""Read-only teaching view of the current simulation's structured planning trace.

The UI never infers planner stages from result messages or runs a planner. An
absent trace is supported while old sessions/tests migrate to the trace API.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from autopark.planning.portfolio import default_ladder
from autopark.ui import theme


# Explanations of the actual default portfolio, not claims about a running job.
_LESSONS = {
    "nối trực tiếp": ("Reeds–Shepp trực tiếp", "Thử cung thẳng/cong, không đổi chiều."),
    "gộp-nhanh": ("Lưới + thao tác gộp", "A*: mỗi bước là cả nhịp tiến/lùi."),
    "gộp-kỹ": ("Lưới + thao tác gộp", "Cùng lưới; thêm thời gian tìm."),
    "ngẫu nhiên": ("RRT-Connect + Reeds–Shepp", "Lấy mẫu, nối hai cây đầu–đích."),
    "lưới mịn": ("Hybrid A* mịn", "Duyệt lưới tư thế mịn + nhịp gộp."),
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
    """Bound visible prose to one/two lines; retain the original in a tooltip."""

    def __init__(self, text="", *, lines=1, parent=None):
        super().__init__(parent)
        self.full_text = ""
        self.lines = lines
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
        remaining = " ".join(self.full_text.split())
        lines = []
        width = max(1, self.contentsRect().width())
        for _ in range(self.lines - 1):
            if metrics.horizontalAdvance(remaining) <= width:
                break
            words = remaining.split()
            line = words.pop(0) if words else ""
            while words and metrics.horizontalAdvance(line + " " + words[0]) <= width:
                line += " " + words.pop(0)
            lines.append(metrics.elidedText(line, Qt.TextElideMode.ElideRight, width))
            remaining = " ".join(words)
        lines.append(metrics.elidedText(remaining, Qt.TextElideMode.ElideRight, width))
        self.setFixedHeight(metrics.lineSpacing() * len(lines) + 2)
        super().setText("\n".join(lines))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()


class _RungRow(QFrame):
    def __init__(self, number, name, algorithm, explanation, parent=None):
        super().__init__(parent)
        self.name = name
        self.default_algorithm = algorithm
        self.explanation = explanation
        self.phase = "untried"
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setObjectName("traceRung")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 4, 8, 4)
        layout.setSpacing(0)
        self.title = _BriefLabel(f"{number:02d}  {algorithm}")
        self.title.setStyleSheet("font-size:12px;font-weight:600;")
        self.status = _BriefLabel()
        self.status.setStyleSheet("font-size:11px;")
        self.description = _BriefLabel(explanation)
        self.description.setStyleSheet(f"font-size:11px;color:{theme.TEXT_DIM};")
        for label in (self.title, self.status, self.description):
            layout.addWidget(label)
        self.number = number

    def refresh(self, event, *, phase=None, selected=False):
        self.phase = phase or (event.phase if event is not None else "untried")
        state, color = _PHASES.get(self.phase, (self.phase, theme.TEXT_DIM))
        if self.phase == "accepted" and not selected:
            state = "Ứng viên đã nhận"
        algorithm = getattr(event, "algorithm", "") or self.default_algorithm
        self.title.setText(f"{self.number:02d}  {algorithm}")
        self.status.setText(f"{self.name} · {state}")
        self.status.setStyleSheet(f"font-size:11px;color:{color};")
        border = color if self.phase in ("searching", "verifying", "accepted") else theme.BORDER_SOFT
        self.setStyleSheet(f"QFrame#traceRung {{background:{theme.SURFACE};"
                          f"border:1px solid {border};border-radius:8px;}}")
        detail = getattr(event, "detail", "")
        tip = "\n".join(part for part in (algorithm, self.explanation, state, detail, _metrics(event)) if part)
        self.setToolTip(tip)
        self.status.setToolTip(tip)
        self.setAccessibleName(f"Nấc {self.number}: {algorithm}. {state}. {detail}")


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
        title = QLabel("Thuật toán tìm đường")
        title.setStyleSheet("font-size:16px;font-weight:600;")
        outer.addWidget(title)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setAccessibleName("Tiến trình và giải thích năm nấc tìm đường")
        body = QWidget()
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll)
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 3, 0)
        content.setSpacing(6)
        self.summary = _BriefLabel("Chưa chạy", lines=2)
        self.summary.setStyleSheet(f"font-size:13px;font-weight:600;color:{theme.ACCENT};")
        self.outcome = _BriefLabel("Thử lần lượt; chỉ nhận đường phù hợp.", lines=2)
        self.outcome.setStyleSheet(f"font-size:11px;color:{theme.TEXT_DIM};")
        self.metrics = _BriefLabel()
        self.metrics.setStyleSheet(f"font-size:11px;color:{theme.TEXT_DIM};")
        self.metrics.hide()
        content.addWidget(self.summary)
        content.addWidget(self.outcome)
        content.addWidget(self.metrics)
        self.rows = {}
        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(5)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        content.addLayout(self._rows_layout)
        for rung in default_ladder():
            algorithm, how = _LESSONS.get(rung.name, (rung.name, rung.note))
            self._add_row(rung.name, algorithm, how)
        self._default_names = tuple(self.rows)
        self.reason_title = QLabel("Vì sao có nhiều nấc?")
        self.reason_title.setStyleSheet("font-size:11px;font-weight:600;")
        self.reason = _BriefLabel("Tìm hình học → kiểm chứng xe bám đường.", lines=2)
        self.reason.setStyleSheet(f"font-size:11px;color:{theme.TEXT_DIM};")
        outer.addWidget(self.reason_title)
        outer.addWidget(self.reason)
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
        self.metrics.setVisible(bool(self.metrics.full_text))
        self.reason_title.setText("Vì sao có nhiều nấc?")
        self.reason.setText("Tìm hình học → kiểm chứng xe bám đường.")
        color = theme.ACCENT
        if cancelled:
            summary, outcome, color = "Đã hủy tìm đường", "Không có đường được chọn cho lượt này.", theme.WARN
        elif state == "PLANNING":
            active = next((event for event in reversed(events)
                           if event.rung and event.phase in ("searching", "verifying")), None)
            if active is not None and latest[active.rung].phase == active.phase and terminal is None:
                algorithm = active.algorithm or self.rows[active.rung].default_algorithm
                if active.phase == "verifying":
                    summary = f"Kiểm chứng · {algorithm}"
                    outcome = "Đã có hình học; đang thử xe bám đường."
                    color = theme.WARN
                else:
                    summary = f"Đang tìm · {algorithm}"
                    outcome = "Chưa có đường được nhận cho lượt này."
                self.reason_title.setText("Nấc hiện tại")
                self.reason.setText(active.detail or self.rows[active.rung].explanation)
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
            color = theme.OK if verified else theme.WARN
            if attempt is not None and attempt.rung != selected.rung:
                outcome += f" Thử cuối: {attempt.rung}."
            self.reason_title.setText("Kết quả lựa chọn")
            self.reason.setText(selected.detail or "Bộ lập đường đã nhận ứng viên này.")
        elif status not in (None, "OK") or terminal is not None:
            summary = "Lỗi lập đường" if status == "ERROR" else "Chưa có đường được nhận"
            outcome = "Không có kết quả sẵn sàng chạy."
            color = theme.DANGER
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
        self.summary.setStyleSheet(f"font-size:13px;font-weight:600;color:{color};")
        self.outcome.setText(outcome)
