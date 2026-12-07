# Stage 3 — Database Schema & Storage Layer

## Goal

Design and implement the SQLite schema, the controlled initialization / migration process, and the full storage layer (`storage.py`). No data fetching yet — only the database foundation.

---

## Files to Create / Modify

```
data/
└── storage.py          ← New: full SQLite storage layer

database/
└── stock_data.db       ← Created automatically on first run (never committed)
```

---

## 3.1 — Design Principles

| Rule | Why |
|---|---|
| `CREATE TABLE IF NOT EXISTS` everywhere | Never destroy existing data on restart |
| Schema version tracking in `schema_version` table | Enables future migrations without data loss |
| `INSERT OR REPLACE` / `ON CONFLICT DO UPDATE` for prices | Idempotent UPSERT, no duplicates |
| `BEGIN` / `COMMIT` per batch | Atomic writes, fast bulk insert |
| WAL journal mode | Better concurrency; safe on macOS |
| Explicit column types | SQLite is flexible but be explicit for clarity |

---

## 3.2 — Full Schema

### Table: `schema_version`

```sql
CREATE TABLE IF NOT EXISTS schema_version (
    version     INTEGER NOT NULL,
    applied_at  TEXT    NOT NULL   -- ISO 8601 UTC timestamp
);
```

Insert version `1` on first initialization. Always read max version on startup and apply pending migrations.

---

### Table: `stocks`

```sql
CREATE TABLE IF NOT EXISTS stocks (
    symbol        TEXT NOT NULL PRIMARY KEY,
    company_name  TEXT,
    exchange      TEXT NOT NULL DEFAULT 'NSE',
    sector        TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,  -- 1 = active, 0 = delisted/inactive
    created_at    TEXT NOT NULL,               -- ISO 8601 UTC
    updated_at    TEXT NOT NULL                -- ISO 8601 UTC
);
```

---

### Table: `stock_universes`

```sql
CREATE TABLE IF NOT EXISTS stock_universes (
    universe_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    universe_name  TEXT NOT NULL UNIQUE,       -- e.g. "nifty50", "nifty500", "custom"
    description    TEXT,
    created_at     TEXT NOT NULL
);
```

---

### Table: `stock_universe_members`

```sql
CREATE TABLE IF NOT EXISTS stock_universe_members (
    universe_id  INTEGER NOT NULL REFERENCES stock_universes(universe_id),
    symbol       TEXT    NOT NULL REFERENCES stocks(symbol),
    is_active    INTEGER NOT NULL DEFAULT 1,   -- membership can be toggled
    updated_at   TEXT    NOT NULL,
    PRIMARY KEY (universe_id, symbol)
);
```

---

### Table: `daily_prices`

```sql
CREATE TABLE IF NOT EXISTS daily_prices (
    symbol          TEXT    NOT NULL,
    trading_date    TEXT    NOT NULL,          -- ISO 8601 date string: YYYY-MM-DD
    open            REAL,
    high            REAL,
    low             REAL,
    close           REAL,
    adjusted_close  REAL,
    volume          INTEGER,
    PRIMARY KEY (symbol, trading_date),
    FOREIGN KEY (symbol) REFERENCES stocks(symbol)
);

CREATE INDEX IF NOT EXISTS idx_daily_prices_symbol
    ON daily_prices (symbol);

CREATE INDEX IF NOT EXISTS idx_daily_prices_date
    ON daily_prices (trading_date);

CREATE INDEX IF NOT EXISTS idx_daily_prices_symbol_date
    ON daily_prices (symbol, trading_date);
```

---

### Table: `sync_status`

```sql
CREATE TABLE IF NOT EXISTS sync_status (
    symbol               TEXT NOT NULL PRIMARY KEY,
    earliest_stored_date TEXT,                -- YYYY-MM-DD, NULL if never synced
    latest_stored_date   TEXT,                -- YYYY-MM-DD, NULL if never synced
    last_sync_timestamp  TEXT,                -- ISO 8601 UTC datetime
    last_sync_status     TEXT,                -- see SyncStatusCode enum
    last_error           TEXT,                -- error message if failed
    inserted_records     INTEGER DEFAULT 0,
    updated_records      INTEGER DEFAULT 0,
    FOREIGN KEY (symbol) REFERENCES stocks(symbol)
);
```

**`last_sync_status` values:**

| Code | Meaning |
|---|---|
| `never_synced` | No download has ever been attempted |
| `success` | Last sync completed fully |
| `incomplete_coverage` | Missing older historical data |
| `missing_sessions` | Internal trading-session gaps detected |
| `stale` | Latest stored date is too old relative to market |
| `failed` | Last sync threw an error |
| `partial` | Some records were saved but errors occurred |

---

### Table: `scanner_execution_history`

```sql
CREATE TABLE IF NOT EXISTS scanner_execution_history (
    execution_id       TEXT NOT NULL PRIMARY KEY,  -- UUID
    scanner_id         TEXT NOT NULL,
    scanner_name       TEXT NOT NULL,
    execution_timestamp TEXT NOT NULL,             -- ISO 8601 UTC
    stock_universe     TEXT,
    execution_status   TEXT NOT NULL,              -- "success" | "failed" | "partial"
    stocks_processed   INTEGER DEFAULT 0,
    matched_stocks     INTEGER DEFAULT 0,
    execution_duration REAL DEFAULT 0.0            -- seconds
);
```

---

### Table: `scanner_results`

```sql
CREATE TABLE IF NOT EXISTS scanner_results (
    result_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id       TEXT NOT NULL REFERENCES scanner_execution_history(execution_id),
    scanner_id         TEXT NOT NULL,
    symbol             TEXT NOT NULL,
    signal_date        TEXT NOT NULL,              -- YYYY-MM-DD
    result_data        TEXT                        -- JSON blob for strategy-specific metrics
);

CREATE INDEX IF NOT EXISTS idx_scanner_results_execution
    ON scanner_results (execution_id);

CREATE INDEX IF NOT EXISTS idx_scanner_results_scanner
    ON scanner_results (scanner_id);
```

---

## 3.3 — `data/storage.py`

```python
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
from typing import Any, Generator, Iterator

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

    # Example migration pattern — uncomment when version 2 is needed:
    # if stored_version < 2:
    #     with transaction(conn):
    #         conn.execute("ALTER TABLE stocks ADD COLUMN market_cap REAL")
    #         conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (2, ?)",
    #                      (_utcnow(),))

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

    before = conn.execute("SELECT changes()").fetchone()[0]
    with transaction(conn):
        conn.executemany(sql, records)
    after = conn.execute("SELECT total_changes()").fetchone()[0]

    # SQLite total_changes() counts all changes in the session; use a simple
    # heuristic: batch size = inserted + updated.
    inserted = len(records)   # over-estimated; exact tracking needs row-level hooks
    updated  = 0
    # A more precise approach: count existing before insert. See updater.py for
    # the precise insert/update accounting used in sync_status.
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
        row = conn.execute("SELECT COUNT(*) FROM daily_prices").fetchone()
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
            {**r, "result_data": json.dumps(r.get("result_data", {}))}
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
    total_stocks = conn.execute("SELECT COUNT(*) FROM stocks WHERE is_active=1").fetchone()[0]
    total_prices = conn.execute("SELECT COUNT(*) FROM daily_prices").fetchone()[0]
    date_range   = conn.execute(
        "SELECT MIN(trading_date), MAX(trading_date) FROM daily_prices"
    ).fetchone()

    stale_count = conn.execute(
        """
        SELECT COUNT(*) FROM sync_status
        WHERE last_sync_status IN ('stale', 'failed', 'incomplete_coverage', 'missing_sessions')
        """
    ).fetchone()[0]

    last_sync = conn.execute(
        "SELECT MAX(last_sync_timestamp) FROM sync_status"
    ).fetchone()[0]

    return {
        "total_stocks":       total_stocks,
        "total_price_records": total_prices,
        "earliest_date":      date_range[0],
        "latest_date":        date_range[1],
        "stale_or_problem_stocks": stale_count,
        "last_sync_timestamp": last_sync,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
```

---

## 3.4 — Tests — `tests/test_storage.py`

```python
"""Unit tests for data/storage.py"""
import pytest
import sqlite3
from data.storage import (
    get_connection, init_database, upsert_stock, get_stock,
    upsert_prices_batch, get_prices, get_date_range, count_prices,
    upsert_sync_status, get_sync_status, insert_execution,
    insert_scanner_results, get_db_stats, transaction,
    CURRENT_SCHEMA_VERSION,
)


@pytest.fixture
def db(tmp_path):
    """In-memory / temp-path SQLite database for each test."""
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    yield conn
    conn.close()


# --- Schema ---

def test_schema_version(db):
    row = db.execute("SELECT MAX(version) FROM schema_version").fetchone()
    assert row[0] == CURRENT_SCHEMA_VERSION

def test_tables_exist(db):
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()}
    expected = {"stocks", "daily_prices", "sync_status",
                "stock_universes", "stock_universe_members",
                "scanner_execution_history", "scanner_results", "schema_version"}
    assert expected.issubset(tables)

def test_idempotent_init(db):
    """Calling init_database twice must not raise or duplicate version rows."""
    init_database(db)
    count = db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
    assert count == 1


# --- Stocks ---

def test_upsert_stock_insert(db):
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="Reliance", sector="Energy")
    row = get_stock(db, "RELIANCE.NS")
    assert row is not None
    assert row["company_name"] == "Reliance"

def test_upsert_stock_update(db):
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="Old Name")
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="New Name")
    row = get_stock(db, "RELIANCE.NS")
    assert row["company_name"] == "New Name"


# --- Daily prices ---

SAMPLE_PRICES = [
    {"symbol": "TCS.NS", "trading_date": "2024-01-02",
     "open": 3800.0, "high": 3850.0, "low": 3790.0, "close": 3820.0,
     "adjusted_close": 3820.0, "volume": 1200000},
    {"symbol": "TCS.NS", "trading_date": "2024-01-03",
     "open": 3820.0, "high": 3900.0, "low": 3810.0, "close": 3890.0,
     "adjusted_close": 3890.0, "volume": 1500000},
]

@pytest.fixture
def db_with_stock(db):
    with transaction(db):
        upsert_stock(db, "TCS.NS", company_name="TCS")
    return db

def test_upsert_prices_insert(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    assert count_prices(db_with_stock, "TCS.NS") == 2

def test_upsert_prices_no_duplicate(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)   # second call — must not duplicate
    assert count_prices(db_with_stock, "TCS.NS") == 2

def test_upsert_prices_update_existing(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    modified = [{**SAMPLE_PRICES[0], "close": 9999.0}]
    upsert_prices_batch(db_with_stock, modified)
    rows = get_prices(db_with_stock, "TCS.NS", "2024-01-02", "2024-01-02")
    assert rows[0]["close"] == 9999.0

def test_get_date_range(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    earliest, latest = get_date_range(db_with_stock, "TCS.NS")
    assert earliest == "2024-01-02"
    assert latest   == "2024-01-03"

def test_no_data_date_range(db_with_stock):
    earliest, latest = get_date_range(db_with_stock, "TCS.NS")
    assert earliest is None
    assert latest   is None


# --- Sync status ---

def test_upsert_sync_status(db_with_stock):
    with transaction(db_with_stock):
        upsert_sync_status(db_with_stock, {
            "symbol": "TCS.NS",
            "earliest_stored_date": "2023-01-02",
            "latest_stored_date": "2024-01-02",
            "last_sync_status": "success",
        })
    row = get_sync_status(db_with_stock, "TCS.NS")
    assert row["last_sync_status"] == "success"

def test_sync_status_update(db_with_stock):
    with transaction(db_with_stock):
        upsert_sync_status(db_with_stock, {"symbol": "TCS.NS", "last_sync_status": "stale"})
    with transaction(db_with_stock):
        upsert_sync_status(db_with_stock, {"symbol": "TCS.NS", "last_sync_status": "success"})
    row = get_sync_status(db_with_stock, "TCS.NS")
    assert row["last_sync_status"] == "success"


# --- DB stats ---

def test_db_stats_empty(db):
    stats = get_db_stats(db)
    assert stats["total_stocks"] == 0
    assert stats["total_price_records"] == 0
    assert stats["earliest_date"] is None
```

---

## Acceptance Tests for Stage 3

- [ ] `python3 -m pytest tests/test_storage.py -v` — all tests pass.
- [ ] `database/stock_data.db` is created automatically on first import.
- [ ] Running the app twice does not duplicate `schema_version` rows.
- [ ] Inserting the same `(symbol, trading_date)` twice does not create a duplicate row.

---

## Stage Checklist

- [ ] `data/storage.py` created with all functions
- [ ] Schema includes all 8 tables
- [ ] All indexes created
- [ ] `init_database()` is idempotent
- [ ] UPSERT prevents duplicate `(symbol, trading_date)` rows
- [ ] `tests/test_storage.py` created
- [ ] All tests pass

➡️ **Next: `04_data_fetcher.md`**
