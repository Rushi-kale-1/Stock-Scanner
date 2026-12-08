"""
ui/drawings.py
==============
Chart drawings (trend / horizontal / vertical lines), kept per symbol and saved in user_prefs.

Points are stored as (ISO date, price), not bar indexes, so one drawing shows on the Daily,
Weekly and Monthly chart of the same stock alike.
"""

from __future__ import annotations

import logging
import uuid

from PySide6.QtCore import QObject, Signal

from config import user_prefs

logger = logging.getLogger(__name__)
KINDS = ("trend", "hline", "vline")


class DrawingStore(QObject):
    changed = Signal(str)                      # symbol

    def __init__(self):
        super().__init__()
        self._data: dict[str, list[dict]] | None = None

    def _all(self) -> dict[str, list[dict]]:
        if self._data is None:
            try:
                saved = user_prefs.get("drawings")
                self._data = saved if isinstance(saved, dict) else {}
            except Exception:
                logger.warning("Could not read drawings", exc_info=True)
                self._data = {}
        return self._data

    def get(self, symbol: str) -> list[dict]:
        return self._all().get(symbol, [])

    def add(self, symbol: str, kind: str, points: list[tuple[str, float]]) -> str:
        item = {"id": uuid.uuid4().hex[:8], "kind": kind, "points": [[d, float(p)] for d, p in points]}
        self._all().setdefault(symbol, []).append(item)
        self._save(symbol)
        return item["id"]

    def remove(self, symbol: str, drawing_id: str) -> None:
        items = self._all().get(symbol, [])
        self._all()[symbol] = [d for d in items if d["id"] != drawing_id]
        if not self._all()[symbol]:
            del self._all()[symbol]
        self._save(symbol)

    def clear(self, symbol: str) -> None:
        if self._all().pop(symbol, None) is not None:
            self._save(symbol)

    def _save(self, symbol: str) -> None:
        try:
            user_prefs.set("drawings", self._all())
        except Exception:
            logger.warning("Could not save drawings", exc_info=True)
        self.changed.emit(symbol)


store = DrawingStore()
