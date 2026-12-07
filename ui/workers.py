"""
ui/workers.py
=============
Run blocking work off the GUI thread.

Each task builds its own database connection inside the worker thread
(SQLite connections must not be shared across threads).
"""

from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

logger = logging.getLogger(__name__)


class _Signals(QObject):
    finished = Signal(object)   # result
    failed   = Signal(str)      # error text
    progress = Signal(int, int, str)  # current, total, label


class Task(QRunnable):
    """Runs fn(progress_cb) in the thread pool and reports back via signals."""

    def __init__(self, fn: Callable[..., Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn(self._emit_progress)
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            logger.error("Background task failed: %s", exc, exc_info=True)
            self.signals.failed.emit(f"{exc}\n\n{traceback.format_exc()}")
        else:
            self.signals.finished.emit(result)

    def _emit_progress(self, current: int, total: int, label: str = "") -> None:
        self.signals.progress.emit(current, total, label)


def run_task(
    fn: Callable[..., Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> Task:
    task = Task(fn)
    if on_done:
        task.signals.finished.connect(on_done)
    if on_error:
        task.signals.failed.connect(on_error)
    if on_progress:
        task.signals.progress.connect(on_progress)
    QThreadPool.globalInstance().start(task)
    return task
