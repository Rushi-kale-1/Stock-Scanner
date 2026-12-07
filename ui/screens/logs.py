"""Logs screen: live application log with level/text filters, plus uncaught-exception capture."""

from __future__ import annotations

import collections
import logging
import subprocess
import sys
import threading
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from config.logging_config import DATE_FORMAT
from config.settings import LOG_DIR
from ui import theme

_FMT = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s", datefmt=DATE_FORMAT)


class _BufferHandler(logging.Handler):
    """Thread-safe in-memory ring buffer of (levelno, formatted line)."""

    def __init__(self, cap: int = 5000):
        super().__init__(logging.DEBUG)
        self.records: collections.deque = collections.deque(maxlen=cap)
        self.total = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.records.append((record.levelno, _FMT.format(record)))
            self.total += 1
        except Exception:
            pass


BUFFER = _BufferHandler()


def install() -> None:
    """Attach the buffer to the root logger and route uncaught exceptions into the log."""
    root = logging.getLogger()
    if BUFFER not in root.handlers:
        root.addHandler(BUFFER)

    def _hook(et, ev, tb):
        logging.getLogger("ui.uncaught").error("Uncaught exception\n%s", "".join(traceback.format_exception(et, ev, tb)))

    def _thread_hook(args):
        _hook(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _hook
    threading.excepthook = _thread_hook


LEVELS = [("All levels", 0), ("Info +", logging.INFO), ("Warnings +", logging.WARNING), ("Errors only", logging.ERROR)]
COLORS = {logging.ERROR: theme.DOWN, logging.WARNING: theme.WARN, logging.INFO: "#C9D1D9", logging.DEBUG: theme.TEXT_DIM}


def _color(level: int) -> str:
    for lv in (logging.ERROR, logging.WARNING, logging.INFO):
        if level >= lv:
            return COLORS[lv]
    return COLORS[logging.DEBUG]


class LogsScreen(QWidget):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        t = QLabel("Logs")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        bar = QHBoxLayout()
        self.level = QComboBox()
        for label, v in LEVELS:
            self.level.addItem(label, v)
        self.level.setCurrentIndex(2)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Filter text…")
        self.follow = QCheckBox("Follow")
        self.follow.setChecked(True)
        self.count = QLabel("")
        self.count.setObjectName("dim")
        clear = QPushButton("Clear view")
        copy = QPushButton("Copy")
        folder = QPushButton("Open log folder")
        bar.addWidget(self.level)
        bar.addWidget(self.find, 1)
        bar.addWidget(self.follow)
        bar.addWidget(self.count)
        bar.addWidget(clear)
        bar.addWidget(copy)
        bar.addWidget(folder)
        root.addLayout(bar)

        self.view = QTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        f = QFont("Menlo")
        f.setStyleHint(QFont.StyleHint.Monospace)
        f.setPointSize(11)
        self.view.setFont(f)
        root.addWidget(self.view, 1)

        self._shown_total = -1
        self._cleared_at = 0
        self.level.currentIndexChanged.connect(self._rerender)
        self.find.textChanged.connect(self._rerender)
        clear.clicked.connect(self._clear)
        copy.clicked.connect(lambda: self.view.selectAll() or self.view.copy())
        folder.clicked.connect(lambda: subprocess.Popen(["open", str(LOG_DIR)]))
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _clear(self) -> None:
        self._cleared_at = BUFFER.total
        self._rerender()

    def _tick(self) -> None:
        if self.isVisible() and BUFFER.total != self._shown_total:
            self._rerender()

    def _rerender(self) -> None:
        self._shown_total = BUFFER.total
        minlv = self.level.currentData()
        needle = self.find.text().strip().lower()
        recs = list(BUFFER.records)
        recs = recs[max(0, len(recs) - (BUFFER.total - self._cleared_at)):] if self._cleared_at else recs
        lines = []
        for lv, text in recs:
            if lv >= minlv and (not needle or needle in text.lower()):
                esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                lines.append(f'<span style="color:{_color(lv)}; white-space:pre">{esc.replace(chr(10), "<br>")}</span>')
        lines = lines[-1500:]          # bound the rendering cost
        bar = self.view.verticalScrollBar()
        keep = bar.value()
        self.view.setHtml("<br>".join(lines))
        bar.setValue(bar.maximum() if self.follow.isChecked() else keep)
        n_err = sum(1 for lv, _ in recs if lv >= logging.ERROR)
        self.count.setText(f"{len(lines)} shown · {n_err} errors")

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._rerender()
