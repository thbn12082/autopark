"""Presentation-only widgets for the FSD 3D cockpit."""
from __future__ import annotations

import math
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


FSD_STYLE = """
QWidget#fsd3dPanel { background: #0b111b; }
QFrame#fsdHeader { background: #111c29; border: 1px solid #26364b; border-radius: 12px; }
QLabel#fsdTitle { color: #edf4ff; font-size: 23px; font-weight: 600; }
QLabel#fsdSource { color: #b6c8e0; background: #1b2b3d; border-radius: 8px; padding: 7px 10px; font-size: 12px; }
QLabel#fsdSource[tone="warn"] { color: #efbd7c; background: #30271d; }
QFrame#fsdScene { background: #0b111b; border: 1px solid #26364b; border-radius: 12px; }
QFrame#fsdViews { background: #142231; border: 1px solid #31475c; border-radius: 10px; }
QPushButton#fsdView { padding: 7px 9px; border: 0; background: transparent; color: #a5bbd4; font-size: 11px; min-height: 15px; }
QPushButton#fsdView:checked { background: #24453e; color: #9bf1d5; border-radius: 7px; }
QPushButton#fsdView:hover { background: #22384e; }
QPushButton#fsdDetails { padding: 7px 10px; min-height: 19px; }
QFrame#fsdDetailsPanel { background: #121d2a; border: 1px solid #2b3c52; border-radius: 10px; }
QFrame#tofTile { background: #142131; border: 1px solid #293d53; border-radius: 10px; }
QLabel#tofTitle { color: #a6bad1; font-size: 11px; }
QLabel#tofValue { color: #e9f3ff; font-size: 22px; font-weight: 600; }
QLabel#tofState { color: #899fb8; font-size: 10px; }
QFrame#tofTile[tone="ok"] QLabel#tofValue { color: #80e6d7; }
QFrame#tofTile[tone="warn"] QLabel#tofValue { color: #efbd7c; font-size: 19px; }
QFrame#tofTile[tone="error"] QLabel#tofValue { color: #f0999e; }
"""


class TofTile(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("tofTile")
        self.setProperty("tone", "missing")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(1)
        self.title = QLabel(title); self.title.setObjectName("tofTitle")
        self.value = QLabel("—"); self.value.setObjectName("tofValue")
        self.state = QLabel("Chưa có dữ liệu"); self.state.setObjectName("tofState")
        for label in (self.title, self.value, self.state):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(0)
            layout.addWidget(label)

    def set_reading(self, reading, frame):
        value, state, tone = "—", "Chưa có dữ liệu", "missing"
        if frame is not None and not frame.fresh:
            state = "Hết hạn" if "quá hạn" in frame.status.casefold() else "Chưa có dữ liệu mới"
        elif reading is not None:
            distance = reading.distance_mm
            if distance is not None and math.isfinite(distance):
                value = ("" if reading.valid else "Thô ") + f"{distance:.0f} mm"
            if reading.valid:
                state, tone = ("Hợp lệ", "ok") if reading.health is True else ("Chưa rõ health", "warn")
            elif reading.health is False:
                state, tone = "Lỗi / mất phản hồi", "error"
            elif distance is not None:
                state = "Ngoài vùng dùng" if "ngoài vùng" in reading.status.casefold() else "Số thô · chưa hợp lệ"
                tone = "warn"
            else:
                state = "Không có số đo"
        for label, text in ((self.value, value), (self.state, state)):
            if label.text() != text: label.setText(text)
        tip = "Chỉ quan sát · gá ước lượng"
        if frame is not None: tip = frame.summary
        if reading is not None: tip += "\n" + reading.label + ": " + reading.readout
        self.setToolTip(tip)
        self.setAccessibleName(f"{self.title.text()}: {value}; {state}")
        if self.property("tone") != tone:
            self.setProperty("tone", tone)
            for widget in (self, self.value):
                widget.style().unpolish(widget); widget.style().polish(widget)
