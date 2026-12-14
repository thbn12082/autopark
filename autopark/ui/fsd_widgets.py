"""Presentation-only widgets for the FSD 3D cockpit."""
from __future__ import annotations



FSD_STYLE = """
QWidget#fsd3dPanel { background: #0c1520; font-family: 'Segoe UI'; }
QFrame#fsdHeader { background: #101c29; border: 1px solid #24394b; border-radius: 14px; }
QLabel#fsdTitle { color: #edf4ff; font-size: 21px; font-weight: 600; }
QLabel#fsdSource { color: #b6c8e0; background: #1b2b3d; border-radius: 8px; padding: 7px 10px; font-size: 12px; }
QLabel#fsdSource[tone="warn"] { color: #efbd7c; background: #30271d; }
QFrame#fsdScene { background: #101a25; border: 1px solid #304858; border-radius: 14px; }
QFrame#fsdViews { background: #142231; border: 1px solid #31475c; border-radius: 10px; }
QPushButton#fsdView { padding: 7px 9px; border: 0; background: transparent; color: #a5bbd4; font-size: 11px; min-height: 15px; }
QPushButton#fsdView:checked { background: #24453e; color: #9bf1d5; border-radius: 7px; }
QPushButton#fsdView:hover { background: #22384e; }
QPushButton#fsdDetails { padding: 7px 10px; min-height: 19px; }
QFrame#fsdDetailsPanel { background: #121d2a; border: 1px solid #2b3c52; border-radius: 10px; }
"""
