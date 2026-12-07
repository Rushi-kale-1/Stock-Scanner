"""
config/user_prefs.py
====================
Persist user preferences between sessions.
Stored as JSON in config/user_prefs.json.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from config.settings import PREFS_FILE

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "default_universe":  "nifty500",
    "default_lookback":  "1y",
    "last_universe":     "nifty500",
    "last_lookback":     "1y",
    "auto_sync":         True,
    "sync_lookback":     "1y",
}


def load() -> dict[str, Any]:
    if PREFS_FILE.exists():
        try:
            return {**DEFAULTS, **json.loads(PREFS_FILE.read_text(encoding="utf-8"))}
        except Exception as exc:
            logger.warning("Could not read prefs file: %s", exc)
    return dict(DEFAULTS)


def save(prefs: dict[str, Any]) -> None:
    try:
        PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        PREFS_FILE.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("Could not save prefs: %s", exc)


def get(key: str) -> Any:
    return load().get(key, DEFAULTS.get(key))


def set(key: str, value: Any) -> None:
    prefs = load()
    prefs[key] = value
    save(prefs)
