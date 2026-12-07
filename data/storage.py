"""
data/storage.py
===============
SQLite storage layer for the Indian Stock Screener.

Responsibilities
----------------
- Database connection management (single connection per process).
- Schema initialization and versioned migrations.
- CRUD + UPSERT operations for all tables.
- Bulk / batched inserts.
- Synchronization metadata management.
- Schema integrity checks.

NOT responsible for
-------------------
- Fetching data from Yahoo Finance.
- Business logic or scanning algorithms.
- Universe CSV management.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator

from config.settings import DATABASE_PATH

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema version — bump this whenever you change the schema and add a
# migration step in _apply_migrations().
# ---------------------------------------------------------------------------
CURRENT_SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """
    Open (or reuse) a SQLite connection.

    Sets recommended pragmas:
    - WAL journal mode  — better concurrent read performance.
    - Foreign key enforcement.
    - Busy timeout       — wait up to 10 s instead of immediately failing.
    """
    path = db_path or DATABASE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(path), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection, None, None]:
    """Context manager that commits on success and rolls back on exception."""
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ---------------------------------------------------------------------------
# Schema initialization & migrations
# ---------------------------------------------------------------------------

def init_database(conn: sqlite3.Connection) -> None:
    """
    Initialize the database schema if it does not already exist.
    Safe to call on every application startup.
    Does NOT drop or recreate existing tables.
    """
    _create_tables(conn)
    _apply_migrations(conn)
    logger.info("Database schema initialized at version %d", CURRENT_SCHEMA_VERSION)


def _create_tables(conn: sqlite3.Connection) -> None:
    """Create all tables that do not yet exist."""
    ddl_statements = [
        # Schema version tracking
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version     INTEGER NOT NULL,
            applied_at  TEXT    NOT NULL
        )
        """,
        # Stocks master
        """
        CREATE TABLE IF NOT EXISTS stocks (
            symbol        TEXT NOT NULL PRIMARY KEY,
            company_name  TEXT,
            exchange      TEXT NOT NULL DEFAULT 'NSE',
            sector        TEXT,
            is_active     INTEGER NOT NULL DEFAULT 1,
            created_at    TEXT NOT NULL,
            updated_at    TEXT NOT NULL
        )
        """,
        # Universe definitions
        """
        CREATE TABLE IF NOT EXISTS stock_universes (
            universe_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            universe_name  TEXT NOT NULL UNIQUE,
            description    TEXT,
            created_at     TEXT NOT NULL
        )
        """,
        # Universe membership
        """
        CREATE TABLE IF NOT EXISTS stock_universe_members (
            universe_id  INTEGER NOT NULL REFERENCES stock_universes(universe_id),
            symbol       TEXT    NOT NULL REFERENCES stocks(symbol),
            is_active    INTEGER NOT NULL DEFAULT 1,
            updated_at   TEXT    NOT NULL,
            PRIMARY KEY (universe_id, symbol)
        )
        """,
        # Daily OHLCV prices
        """
        CREATE TABLE IF NOT EXISTS daily_prices (
            symbol          TEXT    NOT NULL,
            trading_date    TEXT    NOT NULL,
            open            REAL,
            high            REAL,
            low             REAL,
            close           REAL,
            adjusted_close  REAL,
            volume          INTEGER,
            PRIMARY KEY (symbol, trading_date),
            FOREIGN KEY (symbol) REFERENCES stocks(symbol)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_daily_prices_symbol ON daily_prices (symbol)",
        "CREATE INDEX IF NOT EXISTS idx_daily_prices_date   ON daily_prices (trading_date)",
        "CREATE INDEX IF NOT EXISTS idx_daily_prices_sym_dt ON daily_prices (symbol, trading_date)",
        # Sync status per stock
        """
        CREATE TABLE IF NOT EXISTS sync_status (
            symbol               TEXT NOT NULL PRIMARY KEY,
            earliest_stored_date TEXT,
            latest_stored_date   TEXT,
            last_sync_timestamp  TEXT,
            last_sync_status     TEXT DEFAULT 'never_synced',
            last_error           TEXT,
            inserted_records     INTEGER DEFAULT 0,
            updated_records      INTEGER DEFAULT 0,
            FOREIGN KEY (symbol) REFERENCES stocks(symbol)
        )
        """,
        # Scanner execution history
        """
        CREATE TABLE IF NOT EXISTS scanner_execution_history (
            execution_id        TEXT NOT NULL PRIMARY KEY,
            scanner_id          TEXT NOT NULL,
            scanner_name        TEXT NOT NULL,
            execution_timestamp TEXT NOT NULL,
            stock_universe      TEXT,
            execution_status    TEXT NOT NULL,
            stocks_processed    INTEGER DEFAULT 0,
            matched_stocks      INTEGER DEFAULT 0,
            execution_duration  REAL DEFAULT 0.0
        )
        """,
        # Scanner results (extensible via JSON)
        """
        CREATE TABLE IF NOT EXISTS scanner_results (
            result_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            execution_id TEXT NOT NULL REFERENCES scanner_execution_history(execution_id),
            scanner_id   TEXT NOT NULL,
            symbol       TEXT NOT NULL,
            signal_date  TEXT NOT NULL,
            result_data  TEXT
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_scanner_results_exec ON scanner_results (execution_id)",
        "CREATE INDEX IF NOT EXISTS idx_scanner_results_scn  ON scanner_results (scanner_id)",
    ]

    with transaction(conn):
        for stmt in ddl_statements:
            conn.execute(stmt)

    _ensure_schema_version(conn)


def _ensure_schema_version(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    current = row[0] if row and row[0] is not None else 0
    if current < CURRENT_SCHEMA_VERSION:
        with transaction(conn):
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (CURRENT_SCHEMA_VERSION, _utcnow()),
            )


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """
    Apply schema migrations for versions > the current stored version.
    Add new migration blocks here as the schema evolves.
    """
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    stored_version = row[0] if row and row[0] is not None else 0

    if stored_version >= CURRENT_SCHEMA_VERSION:
        return  # Nothing to do

    logger.warning(
        "Schema migration: stored version %d → current %d",
        stored_version, CURRENT_SCHEMA_VERSION,
    )


# ---------------------------------------------------------------------------
# Stocks table
# ---------------------------------------------------------------------------

def upsert_stock(
    conn: sqlite3.Connection,
    symbol: str,
    company_name: str = "",
    sector: str = "",
    exchange: str = "NSE",
    is_active: bool = True,
) -> None:
    now = _utcnow()
    conn.execute(
        """
        INSERT INTO stocks (symbol, company_name, exchange, sector, is_active, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(symbol) DO UPDATE SET
            company_name = excluded.company_name,
            sector       = excluded.sector,
            is_active    = excluded.is_active,
            updated_at   = excluded.updated_at
        """,
        (symbol, company_name, exchange, sector, int(is_active), now, now),
    )


def get_all_stocks(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM stocks ORDER BY symbol").fetchall()


def get_stock(conn: sqlite3.Connection, symbol: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM stocks WHERE symbol = ?", (symbol,)).fetchone()


# ---------------------------------------------------------------------------
# Daily prices — UPSERT
# ---------------------------------------------------------------------------

def upsert_prices_batch(
    conn: sqlite3.Connection,
    records: list[dict[str, Any]],
) -> tuple[int, int]:
    """
    Bulk-UPSERT a list of price records.

    Each record dict must contain:
        symbol, trading_date, open, high, low, close, adjusted_close, volume

    Returns
    -------
    (inserted, updated) counts (approximated via changes() comparisons)
    """
    if not records:
        return 0, 0

    sql = """
        INSERT INTO daily_prices
            (symbol, trading_date, open, high, low, close, adjusted_close, volume)
        VALUES
            (:symbol, :trading_date, :open, :high, :low, :close, :adjusted_close, :volume)
        ON CONFLICT(symbol, trading_date) DO UPDATE SET
            open           = excluded.open,
            high           = excluded.high,
            low            = excluded.low,
            close          = excluded.close,
            adjusted_close = excluded.adjusted_close,
            volume         = excluded.volume
    """

    with transaction(conn):
        conn.executemany(sql, records)

    # Simple heuristic: batch size = inserted + updated.
    inserted = len(records)
    updated = 0
    return inserted, updated


def get_prices(
    conn: sqlite3.Connection,
    symbol: str,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[sqlite3.Row]:
    """Return rows from daily_prices for a symbol, optionally date-filtered."""
    if start_date and end_date:
        return conn.execute(
            "SELECT * FROM daily_prices WHERE symbol=? AND trading_date BETWEEN ? AND ? ORDER BY trading_date",
            (symbol, start_date, end_date),
        ).fetchall()
    elif start_date:
        return conn.execute(
            "SELECT * FROM daily_prices WHERE symbol=? AND trading_date >= ? ORDER BY trading_date",
            (symbol, start_date),
        ).fetchall()
    else:
        return conn.execute(
            "SELECT * FROM daily_prices WHERE symbol=? ORDER BY trading_date",
            (symbol,),
        ).fetchall()


def get_date_range(conn: sqlite3.Connection, symbol: str) -> tuple[str | None, str | None]:
    """Return (earliest_date, latest_date) stored for a symbol. None if no data."""
    row = conn.execute(
        "SELECT MIN(trading_date), MAX(trading_date) FROM daily_prices WHERE symbol=?",
        (symbol,),
    ).fetchone()
    return (row[0], row[1]) if row else (None, None)


def count_prices(conn: sqlite3.Connection, symbol: str | None = None) -> int:
    if symbol:
        row = conn.execute("SELECT COUNT(*) FROM daily_prices WHERE symbol=?", (symbol,)).fetchone()
    else:
        row = conn.execute("SELECT COUNT(*) FROM daily_prices WHERE symbol NOT LIKE '^%' AND symbol NOT LIKE 'NIFTY!_%' ESCAPE '!'").fetchone()
    return row[0]


# ---------------------------------------------------------------------------
# Sync status
# ---------------------------------------------------------------------------

def upsert_sync_status(conn: sqlite3.Connection, record: dict[str, Any]) -> None:
    """
    Insert or update a sync_status row.

    Required keys: symbol
    Optional keys: earliest_stored_date, latest_stored_date, last_sync_timestamp,
                   last_sync_status, last_error, inserted_records, updated_records
    """
    conn.execute(
        """
        INSERT INTO sync_status
            (symbol, earliest_stored_date, latest_stored_date,
             last_sync_timestamp, last_sync_status, last_error,
             inserted_records, updated_records)
        VALUES
            (:symbol, :earliest_stored_date, :latest_stored_date,
             :last_sync_timestamp, :last_sync_status, :last_error,
             :inserted_records, :updated_records)
        ON CONFLICT(symbol) DO UPDATE SET
            earliest_stored_date = excluded.earliest_stored_date,
            latest_stored_date   = excluded.latest_stored_date,
            last_sync_timestamp  = excluded.last_sync_timestamp,
            last_sync_status     = excluded.last_sync_status,
            last_error           = excluded.last_error,
            inserted_records     = excluded.inserted_records,
            updated_records      = excluded.updated_records
        """,
        {
            "symbol":               record.get("symbol"),
            "earliest_stored_date": record.get("earliest_stored_date"),
            "latest_stored_date":   record.get("latest_stored_date"),
            "last_sync_timestamp":  record.get("last_sync_timestamp", _utcnow()),
            "last_sync_status":     record.get("last_sync_status", "never_synced"),
            "last_error":           record.get("last_error"),
            "inserted_records":     record.get("inserted_records", 0),
            "updated_records":      record.get("updated_records", 0),
        },
    )


def get_sync_status(conn: sqlite3.Connection, symbol: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sync_status WHERE symbol=?", (symbol,)).fetchone()


def get_all_sync_statuses(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM sync_status ORDER BY symbol").fetchall()


# ---------------------------------------------------------------------------
# Scanner history
# ---------------------------------------------------------------------------

def insert_execution(conn: sqlite3.Connection, record: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO scanner_execution_history
            (execution_id, scanner_id, scanner_name, execution_timestamp,
             stock_universe, execution_status, stocks_processed,
             matched_stocks, execution_duration)
        VALUES
            (:execution_id, :scanner_id, :scanner_name, :execution_timestamp,
             :stock_universe, :execution_status, :stocks_processed,
             :matched_stocks, :execution_duration)
        """,
        record,
    )


def insert_scanner_results(
    conn: sqlite3.Connection,
    results: list[dict[str, Any]],
) -> None:
    if not results:
        return
    conn.executemany(
        """
        INSERT INTO scanner_results
            (execution_id, scanner_id, symbol, signal_date, result_data)
        VALUES
            (:execution_id, :scanner_id, :symbol, :signal_date, :result_data)
        """,
        [
            {
                **r,
                "result_data": (
                    json.dumps(r.get("result_data", {}))
                    if not isinstance(r.get("result_data"), str)
                    else r.get("result_data")
                ),
            }
            for r in results
        ],
    )


def get_execution_history(
    conn: sqlite3.Connection,
    limit: int = 50,
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM scanner_execution_history ORDER BY execution_timestamp DESC LIMIT ?",
        (limit,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Database stats
# ---------------------------------------------------------------------------

def get_db_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return summary statistics for the database status screen."""
    total_stocks = conn.execute("SELECT COUNT(*) FROM stocks WHERE is_active=1 AND symbol NOT LIKE '^%' AND symbol NOT LIKE 'NIFTY!_%' ESCAPE '!'").fetchone()[0]
    total_prices = conn.execute("SELECT COUNT(*) FROM daily_prices WHERE symbol NOT LIKE '^%' AND symbol NOT LIKE 'NIFTY!_%' ESCAPE '!'").fetchone()[0]
    date_range = conn.execute(
        "SELECT MIN(trading_date), MAX(trading_date) FROM daily_prices WHERE symbol NOT LIKE '^%' AND symbol NOT LIKE 'NIFTY!_%' ESCAPE '!'"
    ).fetchone()

    stale_count = conn.execute(
        """
        SELECT COUNT(*) FROM sync_status
        WHERE last_sync_status IN ('stale', 'failed', 'incomplete_coverage', 'missing_sessions')
          AND symbol NOT LIKE '^%' AND symbol NOT LIKE 'NIFTY!_%' ESCAPE '!'
        """
    ).fetchone()[0]

    last_sync = conn.execute(
        "SELECT MAX(last_sync_timestamp) FROM sync_status"
    ).fetchone()[0]

    return {
        "total_stocks":            total_stocks,
        "total_price_records":    total_prices,
        "earliest_date":          date_range[0],
        "latest_date":            date_range[1],
        "stale_or_problem_stocks": stale_count,
        "last_sync_timestamp":     last_sync,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
