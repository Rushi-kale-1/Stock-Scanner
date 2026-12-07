"""Stand-in for screens that are built in later steps."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class PlaceholderScreen(QWidget):
    def __init__(self, title: str, note: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        t = QLabel(title)
        t.setObjectName("pageTitle")
        n = QLabel(note)
        n.setObjectName("dim")
        lay.addWidget(t)
        lay.addWidget(n)
        lay.addStretch()
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
