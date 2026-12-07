"""
ui/watchlist.py
===============
Named watchlists stored in config/watchlists.json (personal data, git-ignored).
`store` is a GUI-thread QObject that announces changes; the plain functions
below are safe to call from anywhere (e.g. services building a universe).
"""

from __future__ import annotations

import json
import logging
import os
import tempfile

from PySide6.QtCore import QObject, Signal

from config.settings import CONFIG_DIR

logger = logging.getLogger(__name__)
PATH = CONFIG_DIR / "watchlists.json"
DEFAULT_NAME = "My Watchlist"


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        lists = {str(k): [str(s) for s in v] for k, v in data.get("lists", {}).items()}
        if lists:
            active = data.get("active") if data.get("active") in lists else next(iter(lists))
            return {"lists": lists, "active": active}
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning("Could not read watchlists; starting fresh", exc_info=True)
    return {"lists": {DEFAULT_NAME: []}, "active": DEFAULT_NAME}


def _save(data: dict) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=PATH.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, PATH)            # atomic: never leaves a half-written file


# ---- plain readers (thread-safe enough: read-only) -------------------------
def names() -> list[str]:
    return list(_load()["lists"])


def symbols(name: str) -> list[str]:
    return list(_load()["lists"].get(name, []))


def all_symbols() -> list[str]:
    seen: dict[str, None] = {}
    for syms in _load()["lists"].values():
        for s in syms:
            seen[s] = None
    return list(seen)


class WatchStore(QObject):
    changed = Signal()
    added = Signal(str)             # symbol just added (so the app can fetch its prices)

    def active(self) -> str:
        return _load()["active"]

    def set_active(self, name: str) -> None:
        d = _load()
        if name in d["lists"]:
            d["active"] = name
            _save(d)
            self.changed.emit()

    def contains(self, symbol: str, name: str | None = None) -> bool:
        d = _load()
        return symbol in d["lists"].get(name or d["active"], [])

    def in_any(self, symbol: str) -> bool:
        return any(symbol in v for v in _load()["lists"].values())

    def add(self, symbol: str, name: str | None = None) -> bool:
        d = _load()
        name = name or d["active"]
        lst = d["lists"].setdefault(name, [])
        if symbol in lst:
            return False
        lst.append(symbol)
        _save(d)
        self.changed.emit()
        self.added.emit(symbol)
        return True

    def remove(self, symbol: str, name: str | None = None) -> None:
        d = _load()
        name = name or d["active"]
        lst = d["lists"].get(name, [])
        if symbol in lst:
            lst.remove(symbol)
            _save(d)
            self.changed.emit()

    def toggle(self, symbol: str, name: str | None = None) -> bool:
        """Add or remove; returns True if the symbol is now in the list."""
        if self.contains(symbol, name):
            self.remove(symbol, name)
            return False
        self.add(symbol, name)
        return True

    def create(self, name: str) -> bool:
        name = name.strip()
        d = _load()
        if not name or name in d["lists"]:
            return False
        d["lists"][name] = []
        d["active"] = name
        _save(d)
        self.changed.emit()
        return True

    def rename(self, old: str, new: str) -> bool:
        new = new.strip()
        d = _load()
        if not new or old not in d["lists"] or (new in d["lists"] and new != old):
            return False
        d["lists"] = {(new if k == old else k): v for k, v in d["lists"].items()}
        if d["active"] == old:
            d["active"] = new
        _save(d)
        self.changed.emit()
        return True

    def delete(self, name: str) -> bool:
        d = _load()
        if name not in d["lists"] or len(d["lists"]) <= 1:
            return False                      # always keep at least one list
        del d["lists"][name]
        if d["active"] == name:
            d["active"] = next(iter(d["lists"]))
        _save(d)
        self.changed.emit()
        return True


store = WatchStore()
