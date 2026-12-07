# Stage 6 — Central Data Manager

## Goal

Implement `data/data_manager.py` — the single interface between the application, the database, and the scanners. Scanners must never touch yfinance or SQLite directly; they receive data exclusively through this layer.

---

## Files to Create

```
data/
└── data_manager.py
```

---

## 6.1 — Responsibilities

| Responsibility | Detail |
|---|---|
| Provide historical OHLCV data to scanners | Returns pandas DataFrames keyed by symbol |
| Verify historical coverage before serving data | Checks whether stored data meets a scanner's requirement |
| Coordinate data updates | Delegates to `updater.py` |
| Cache in-memory data within a session | Avoids repeated DB queries for the same symbol set |
| Shield scanners from database internals | Scanners never see SQLite connections |
| Report coverage gaps | Surfaces insufficient data with clear messages |

---

## 6.2 — `data/data_manager.py`

```python
"""
data/data_manager.py
====================
Central data access layer for the Indian Stock Screener.

This module is the single interface between the application, the database,
and scanner modules.

Scanners MUST obtain data exclusively through DataManager.
They must NOT:
  - Import yfinance.
  - Create SQLite connections.
  - Call fetcher.py or updater.py directly.

Usage
-----
    dm = DataManager()
    dm.open()

    # Check coverage before running a scanner
    report = dm.check_coverage(symbols, min_sessions=200)

    # Retrieve data as a dict[symbol -> pd.DataFrame]
    data = dm.get_ohlcv(symbols, start_date="2023-01-01")

    dm.close()

Or use as a context manager:

    with DataManager() as dm:
        data = dm.get_ohlcv(symbols)
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Generator

import pandas as pd
import sqlite3

from config.settings import DATABASE_PATH
from data import storage
from data import updater as upd
from data.calendar import get_trading_sessions, find_missing_sessions

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Coverage report
# ---------------------------------------------------------------------------

@dataclass
class CoverageReport:
    """Result of a pre-scan coverage check."""
    requested_symbols:    list[str]
    min_sessions_required: int

    sufficient:   list[str] = field(default_factory=list)
    insufficient: list[str] = field(default_factory=list)
    never_synced: list[str] = field(default_factory=list)
    details:      dict[str, dict] = field(default_factory=dict)

    @property
    def all_sufficient(self) -> bool:
        return len(self.insufficient) == 0 and len(self.never_synced) == 0

    def summary(self) -> str:
        return (
            f"Sufficient: {len(self.sufficient)} | "
            f"Insufficient: {len(self.insufficient)} | "
            f"Never synced: {len(self.never_synced)}"
        )


# ---------------------------------------------------------------------------
# DataManager
# ---------------------------------------------------------------------------

class DataManager:
    """
    Central data access layer.

    Parameters
    ----------
    db_path : Path to the SQLite database. Defaults to settings.DATABASE_PATH.
    """

    def __init__(self, db_path: Path | None = None):
        self._db_path = db_path or DATABASE_PATH
        self._conn: sqlite3.Connection | None = None
        self._cache: dict[str, pd.DataFrame] = {}   # symbol -> DataFrame

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def open(self) -> "DataManager":
        """Open the database connection and initialize schema if needed."""
        self._conn = storage.get_connection(self._db_path)
        storage.init_database(self._conn)
        logger.debug("DataManager: database connection opened.")
        return self

    def close(self) -> None:
        """Close the database connection and clear the in-memory cache."""
        if self._conn:
            self._conn.close()
            self._conn = None
        self._cache.clear()
        logger.debug("DataManager: database connection closed.")

    def __enter__(self) -> "DataManager":
        return self.open()

    def __exit__(self, *_) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Data retrieval (scanner-facing)
    # ------------------------------------------------------------------

    def get_ohlcv(
        self,
        symbols: list[str],
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        *,
        use_cache: bool = True,
    ) -> dict[str, pd.DataFrame]:
        """
        Return historical OHLCV data for the requested symbols.

        Parameters
        ----------
        symbols    : List of Yahoo Finance ticker symbols.
        start_date : Optional start filter (YYYY-MM-DD string or date object).
        end_date   : Optional end filter.
        use_cache  : Whether to use in-memory cache within this session.

        Returns
        -------
        dict mapping symbol -> pd.DataFrame with columns:
            trading_date, open, high, low, close, adjusted_close, volume

        The DataFrame index is the trading_date as a pd.DatetimeIndex.
        Symbols with no data are excluded from the result dict.
        """
        self._require_open()
        result: dict[str, pd.DataFrame] = {}

        start_str = _to_date_str(start_date) if start_date else None
        end_str   = _to_date_str(end_date)   if end_date   else None

        for symbol in symbols:
            cache_key = f"{symbol}::{start_str}::{end_str}"

            if use_cache and cache_key in self._cache:
                result[symbol] = self._cache[cache_key]
                continue

            rows = storage.get_prices(self._conn, symbol, start_str, end_str)
            if not rows:
                logger.debug("No stored data for %s", symbol)
                continue

            df = _rows_to_dataframe(rows)
            if use_cache:
                self._cache[cache_key] = df
            result[symbol] = df

        return result

    def get_latest_date(self, symbol: str) -> str | None:
        """Return the latest stored trading date for a symbol."""
        self._require_open()
        _, latest = storage.get_date_range(self._conn, symbol)
        return latest

    def get_earliest_date(self, symbol: str) -> str | None:
        """Return the earliest stored trading date for a symbol."""
        self._require_open()
        earliest, _ = storage.get_date_range(self._conn, symbol)
        return earliest

    def count_stored_sessions(self, symbol: str) -> int:
        """Return the count of stored trading sessions for a symbol."""
        self._require_open()
        return storage.count_prices(self._conn, symbol)

    # ------------------------------------------------------------------
    # Coverage verification (called by scanner runner before execution)
    # ------------------------------------------------------------------

    def check_coverage(
        self,
        symbols: list[str],
        min_sessions: int = 1,
    ) -> CoverageReport:
        """
        Check whether stored data meets the minimum session requirement.

        Parameters
        ----------
        symbols      : Symbols to check.
        min_sessions : Minimum number of trading sessions required.

        Returns
        -------
        CoverageReport with per-symbol classification.
        """
        self._require_open()
        report = CoverageReport(
            requested_symbols=symbols,
            min_sessions_required=min_sessions,
        )

        for symbol in symbols:
            sync_row = storage.get_sync_status(self._conn, symbol)

            if sync_row is None or sync_row["last_sync_status"] == "never_synced":
                report.never_synced.append(symbol)
                report.details[symbol] = {"status": "never_synced", "sessions": 0}
                continue

            count = storage.count_prices(self._conn, symbol)
            detail: dict[str, Any] = {
                "status":           sync_row["last_sync_status"],
                "sessions":         count,
                "earliest_date":    sync_row["earliest_stored_date"],
                "latest_date":      sync_row["latest_stored_date"],
            }

            if count >= min_sessions:
                report.sufficient.append(symbol)
                detail["coverage"] = "sufficient"
            else:
                report.insufficient.append(symbol)
                detail["coverage"] = "insufficient"
                detail["shortfall"] = min_sessions - count

            report.details[symbol] = detail

        logger.info("Coverage check: %s", report.summary())
        return report

    # ------------------------------------------------------------------
    # Data update coordination
    # ------------------------------------------------------------------

    def update(
        self,
        symbols: list[str],
        lookback_key: str = "1y",
        end_date: date | None = None,
        *,
        progress_callback=None,
    ) -> upd.BulkUpdateSummary:
        """
        Trigger an incremental data update for the given symbols.

        Parameters
        ----------
        symbols       : Tickers to update.
        lookback_key  : e.g. "1y", "6m", "30d".
        end_date      : End of requested range (defaults to today).
        progress_callback : Optional callable(symbol, current, total).

        Returns
        -------
        BulkUpdateSummary.
        """
        self._require_open()
        self._cache.clear()   # Invalidate cache on update

        end = end_date or date.today()
        start = upd.calculate_requested_start(lookback_key, reference=end)

        logger.info(
            "Starting data update: %d symbols, %s → %s",
            len(symbols), start, end,
        )

        return upd.update_universe(
            self._conn,
            symbols,
            requested_start=start,
            requested_end=end,
            progress_callback=progress_callback,
        )

    # ------------------------------------------------------------------
    # Database status (for the status screen)
    # ------------------------------------------------------------------

    def get_db_stats(self) -> dict[str, Any]:
        """Return database summary statistics for the status screen."""
        self._require_open()
        return storage.get_db_stats(self._conn)

    def get_all_sync_statuses(self) -> list[sqlite3.Row]:
        """Return sync status for all tracked stocks."""
        self._require_open()
        return storage.get_all_sync_statuses(self._conn)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _require_open(self) -> None:
        if self._conn is None:
            raise RuntimeError(
                "DataManager is not open. Call dm.open() or use it as a context manager."
            )


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _rows_to_dataframe(rows: list[sqlite3.Row]) -> pd.DataFrame:
    """Convert storage rows to a scanner-friendly DataFrame."""
    data = [dict(r) for r in rows]
    df = pd.DataFrame(data)
    if df.empty:
        return df

    df["trading_date"] = pd.to_datetime(df["trading_date"])
    df = df.set_index("trading_date").sort_index()
    return df


def _to_date_str(d: date | str) -> str:
    if isinstance(d, str):
        return d
    return d.strftime("%Y-%m-%d")
```

---

## 6.3 — Scanner Data Contract (Documentation)

> **This section must be included in `scanners/README.md` as well.**

When a scanner's `run()` function is called, the `data` argument is a `dict[str, pd.DataFrame]` with the following structure:

```python
# data["RELIANCE.NS"] looks like:
#
#                      symbol   open    high     low   close  adjusted_close     volume
# trading_date
# 2024-01-02      RELIANCE.NS  2800.0  2850.0  2790.0  2820.0          2820.0  5000000
# 2024-01-03      RELIANCE.NS  2820.0  2900.0  2810.0  2890.0          2890.0  6000000
# ...
```

**Rules for scanner authors:**

1. Use `close` for most price-based calculations (raw, unadjusted).
2. Use `adjusted_close` for calculations that must account for splits and dividends.
3. Never assume all sessions are present — check for gaps if your strategy is sensitive to them.
4. Never call `DataManager.update()` from inside `run()`.
5. Access data through `data[symbol]`; if a symbol is missing from the dict, it had no stored data.

---

## 6.4 — Tests

```python
# tests/test_data_manager.py
import pytest
from datetime import date
from unittest.mock import patch, MagicMock
import pandas as pd

from data.data_manager import DataManager, CoverageReport
from data.storage import (
    get_connection, init_database, upsert_stock, upsert_prices_batch,
    upsert_sync_status, transaction,
)


@pytest.fixture
def dm(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS")
        upsert_prices_batch(conn, [
            {"symbol": "RELIANCE.NS", "trading_date": "2024-01-02",
             "open": 100.0, "high": 110.0, "low": 95.0, "close": 105.0,
             "adjusted_close": 105.0, "volume": 1000},
            {"symbol": "RELIANCE.NS", "trading_date": "2024-01-03",
             "open": 105.0, "high": 115.0, "low": 100.0, "close": 112.0,
             "adjusted_close": 112.0, "volume": 1200},
        ])
        upsert_sync_status(conn, {
            "symbol": "RELIANCE.NS",
            "earliest_stored_date": "2024-01-02",
            "latest_stored_date": "2024-01-03",
            "last_sync_status": "success",
            "inserted_records": 2,
            "updated_records": 0,
        })
    conn.close()

    dm = DataManager(tmp_path / "test.db")
    dm.open()
    yield dm
    dm.close()


def test_get_ohlcv_returns_dataframe(dm):
    data = dm.get_ohlcv(["RELIANCE.NS"])
    assert "RELIANCE.NS" in data
    df = data["RELIANCE.NS"]
    assert len(df) == 2
    assert "close" in df.columns

def test_get_ohlcv_missing_symbol_excluded(dm):
    data = dm.get_ohlcv(["DOESNOTEXIST.NS"])
    assert "DOESNOTEXIST.NS" not in data

def test_coverage_sufficient(dm):
    report = dm.check_coverage(["RELIANCE.NS"], min_sessions=2)
    assert "RELIANCE.NS" in report.sufficient

def test_coverage_insufficient(dm):
    report = dm.check_coverage(["RELIANCE.NS"], min_sessions=100)
    assert "RELIANCE.NS" in report.insufficient

def test_coverage_never_synced(dm):
    # Add a stock with no sync record
    from data.storage import get_connection, transaction, upsert_stock
    # ZOMATO has no sync_status entry
    with transaction(dm._conn):
        upsert_stock(dm._conn, "ZOMATO.NS")
    report = dm.check_coverage(["ZOMATO.NS"], min_sessions=1)
    assert "ZOMATO.NS" in report.never_synced

def test_context_manager():
    """DataManager works as a context manager."""
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as tmp:
        db = pathlib.Path(tmp) / "cm.db"
        with DataManager(db) as dm:
            stats = dm.get_db_stats()
            assert stats["total_stocks"] == 0

def test_requires_open_raises():
    dm = DataManager()
    with pytest.raises(RuntimeError, match="not open"):
        dm.get_ohlcv(["RELIANCE.NS"])

def test_in_memory_cache(dm):
    data1 = dm.get_ohlcv(["RELIANCE.NS"])
    data2 = dm.get_ohlcv(["RELIANCE.NS"])
    assert data1["RELIANCE.NS"] is data2["RELIANCE.NS"]   # same object from cache
```

---

## Acceptance Tests for Stage 6

- [ ] `python3 -m pytest tests/test_data_manager.py -v` — all tests pass.
- [ ] `DataManager` works as a context manager.
- [ ] Scanners receive a `dict[str, pd.DataFrame]` with correct columns.
- [ ] Symbols with no stored data are excluded from the result dict (not `KeyError`).
- [ ] `check_coverage()` correctly classifies sufficient / insufficient / never-synced.
- [ ] Calling `get_ohlcv()` twice returns the same DataFrame object (cache hit).

---

## Stage Checklist

- [ ] `data/data_manager.py` created
- [ ] `DataManager` context manager works
- [ ] `get_ohlcv()` returns `dict[str, pd.DataFrame]`
- [ ] `check_coverage()` returns `CoverageReport`
- [ ] `update()` delegates to `updater.update_universe()`
- [ ] In-memory cache implemented
- [ ] Scanner data contract documented in module docstring and `scanners/README.md`
- [ ] `tests/test_data_manager.py` created and passing

➡️ **Next: `07_scanner_interface.md`**
