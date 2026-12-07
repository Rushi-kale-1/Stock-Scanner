"""
ui/popout.py
============
Pop any screen out into its own window and back in again.

Windows and slots are created once and reused (shown/hidden, never deleted).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget

SMALL = "padding:4px 10px;"


def _header(button: QPushButton) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 8, 20, 0)
    row.addStretch()
    row.addWidget(button)
    return row


class ScreenSlot(QWidget):
    """Lives in the main stack. Holds the screen, or a 'pop in' placeholder while it is detached."""
    pop_out_requested = Signal(str)
    pop_in_requested = Signal(str)

    def __init__(self, name: str, screen: QWidget):
        super().__init__()
        self.name, self.screen = name, screen
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)

        self.pop_btn = QPushButton("⧉  Pop out")
        self.pop_btn.setStyleSheet(SMALL)
        self.pop_btn.setToolTip(f"Open {name} in its own window  (⌘⇧O)")
        self.pop_btn.clicked.connect(lambda: self.pop_out_requested.emit(name))
        self.header = QWidget()
        self.header.setLayout(_header(self.pop_btn))
        self._lay.addWidget(self.header)
        self._lay.addWidget(screen, 1)

        self.placeholder = QWidget()
        pl = QVBoxLayout(self.placeholder)
        pl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg = QLabel(f"{name} is open in its own window.")
        msg.setObjectName("dim")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        back = QPushButton("⧉  Pop in")
        back.clicked.connect(lambda: self.pop_in_requested.emit(name))
        pl.addWidget(msg)
        pl.addWidget(back, alignment=Qt.AlignmentFlag.AlignCenter)
        self._lay.addWidget(self.placeholder, 1)
        self.placeholder.hide()

    def detach(self) -> QWidget:
        self._lay.removeWidget(self.screen)
        self.header.hide()
        self.placeholder.show()
        return self.screen

    def attach(self, screen: QWidget) -> None:
        self._lay.insertWidget(1, screen, 1)
        screen.show()
        self.placeholder.hide()
        self.header.show()


class ScreenWindow(QMainWindow):
    closed = Signal(str)

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.setWindowTitle(f"{name} — Indian Stock Screener")
        self.setObjectName("screenWindow")
        self.resize(1180, 780)
        root = QWidget()
        root.setObjectName("root")
        self._lay = QVBoxLayout(root)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self.pop_in_btn = QPushButton("⧉  Pop in")
        self.pop_in_btn.setStyleSheet(SMALL)
        self.pop_in_btn.setToolTip("Return this screen to the main window")
        self.pop_in_btn.clicked.connect(self.close)          # closing == popping back in
        self.header = QWidget()
        self.header.setLayout(_header(self.pop_in_btn))
        self._lay.addWidget(self.header)
        self.setCentralWidget(root)

    def adopt(self, screen: QWidget) -> None:
        self._lay.addWidget(screen, 1)
        screen.show()

    def release(self, screen: QWidget) -> None:
        self._lay.removeWidget(screen)

    def closeEvent(self, ev) -> None:
        self.closed.emit(self.name)
        super().closeEvent(ev)
