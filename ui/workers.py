"""
ui/workers.py
=============
Run blocking work off the GUI thread.

Results are handed back through ONE long-lived QObject that lives in the GUI
thread, so every callback is guaranteed to run there and no per-task Qt object
can be deleted while a signal is still in flight.

Each task builds its own database connection inside the worker thread
(SQLite connections must not be shared across threads).
"""

from __future__ import annotations

import logging
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

logger = logging.getLogger(__name__)


class _Bridge(QObject):
    """Lives in the GUI thread; queued signal -> callable runs on the GUI thread."""
    call = Signal(object, object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._invoke, Qt.ConnectionType.QueuedConnection)

    @Slot(object, object)
    def _invoke(self, fn, args) -> None:
        try:
            fn(*args)
        except Exception:  # a UI callback bug must not kill the app
            logger.exception("UI callback failed")


_bridge: _Bridge | None = None


def _get_bridge() -> _Bridge:
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()          # first use is always from the GUI thread
    return _bridge


class Task(QRunnable):
    def __init__(self, fn, bridge, on_done, on_error, on_progress):
        super().__init__()
        self.fn, self.bridge = fn, bridge
        self.on_done, self.on_error, self.on_progress = on_done, on_error, on_progress

    def run(self) -> None:
        try:
            result = self.fn(self._progress)
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            logger.error("Background task failed: %s", exc, exc_info=True)
            if self.on_error:
                self.bridge.call.emit(self.on_error, (f"{exc}\n\n{traceback.format_exc()}",))
        else:
            if self.on_done:
                self.bridge.call.emit(self.on_done, (result,))

    def _progress(self, current: int, total: int, label: str = "") -> None:
        if self.on_progress:
            self.bridge.call.emit(self.on_progress, (current, total, label))


def run_task(
    fn: Callable[..., Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> None:
    QThreadPool.globalInstance().start(Task(fn, _get_bridge(), on_done, on_error, on_progress))
