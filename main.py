"""
main.py
=======
Entry point for the Indian Stock Screener.

Usage
-----
    python3 main.py

Initialises logging, ensures the database schema is ready,
then hands off to the terminal UI.
"""

from __future__ import annotations

import logging

from config.logging_config import configure_logging
from config.settings import DATABASE_PATH
from data.storage import get_connection, init_database

logger = logging.getLogger("main")


def _ensure_db() -> None:
    """Create schema on first run; no-op on subsequent runs."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(DATABASE_PATH)
    init_database(conn)
    conn.close()


def main() -> None:
    configure_logging()
    logger.info("Initializing database...")
    _ensure_db()
    logger.info("Launching terminal UI...")
    from core.terminal_ui import run_app
    run_app()


if __name__ == "__main__":
    main()
