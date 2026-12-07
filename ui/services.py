"""
ui/services.py
==============
Thin, GUI-free functions that call the existing core/data layers.
Each opens its own DataManager so it is safe to run in a worker thread.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from config.settings import DATABASE_PATH
from config.universe_manager import list_universes, load_symbols
from core.execution_manager import ExecutionManager
from data import storage
from data.data_manager import DataManager


def load_overview(_progress=None) -> dict[str, Any]:
    """Everything the Dashboard and Database screens need, in one pass."""
    with DataManager() as dm:
        stats = dm.get_db_stats()
        sync_rows = [dict(r) for r in dm.get_all_sync_statuses()]
        with ExecutionManager(dm) as em:
            scanners = [
                {"id": m.scanner_id, "name": m.scanner_name,
                 "description": getattr(m, "description", "")}
                for m in em.available_scanners()
            ]
    history = _history()
    size_mb = DATABASE_PATH.stat().st_size / (1024 * 1024) if DATABASE_PATH.exists() else 0.0

    universes = {}
    for key in list_universes():
        try:
            universes[key] = len(load_symbols(key))
        except Exception:  # missing CSV shouldn't break the dashboard
            universes[key] = 0

    return {
        "stats": stats,
        "sync": sync_rows,
        "scanners": scanners,
        "history": history,
        "db_size_mb": size_mb,
        "universes": universes,
    }


def _history() -> list[dict]:
    conn = storage.get_connection(DATABASE_PATH)
    try:
        return [dict(r) for r in storage.get_execution_history(conn, limit=10)]
    finally:
        conn.close()


def data_age_days(latest: str | None) -> int | None:
    """Calendar days between the newest price row and today."""
    if not latest:
        return None
    try:
        return (date.today() - datetime.fromisoformat(str(latest)[:10]).date()).days
    except ValueError:
        return None
