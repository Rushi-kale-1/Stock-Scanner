"""
tests/conftest.py
=================
Shared fixtures, helpers and test configuration.

Conventions
-----------
- All database fixtures use in-memory SQLite (via tmp_path) — no persistent files.
- All yfinance calls must be mocked — no network access in unit tests.
- All file I/O uses tmp_path fixtures from pytest.
"""

from __future__ import annotations

import pytest
import pandas as pd
from pathlib import Path
from datetime import date, timedelta

from data.storage import (
    get_connection,
    init_database,
    upsert_stock,
    upsert_prices_batch,
    upsert_sync_status,
    transaction,
)


# ---------------------------------------------------------------------------
# Shared database fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def clean_db(tmp_path):
    """Empty initialized database."""
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    yield conn
    conn.close()


@pytest.fixture
def db_with_reliance(clean_db):
    """Database with RELIANCE.NS loaded with 60 days of data."""
    conn = clean_db
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS", company_name="Reliance Industries", sector="Energy")
        records = _generate_price_records("RELIANCE.NS", date(2024, 1, 2), 60)
        upsert_prices_batch(conn, records)
        upsert_sync_status(conn, {
            "symbol":               "RELIANCE.NS",
            "earliest_stored_date": str(records[0]["trading_date"]),
            "latest_stored_date":   str(records[-1]["trading_date"]),
            "last_sync_status":     "success",
            "inserted_records":     len(records),
            "updated_records":      0,
        })
    return conn


# ---------------------------------------------------------------------------
# Price record generator
# ---------------------------------------------------------------------------

def _generate_price_records(symbol: str, start: date, count: int) -> list[dict]:
    """Generate `count` fake weekday price records starting from `start`."""
    records = []
    current = start
    while len(records) < count:
        if current.weekday() < 5:   # skip weekends
            close = 100.0 + len(records) * 0.5
            records.append({
                "symbol":         symbol,
                "trading_date":   current.strftime("%Y-%m-%d"),
                "open":           close - 2.0,
                "high":           close + 3.0,
                "low":            close - 4.0,
                "close":          close,
                "adjusted_close": close * 0.99,
                "volume":         1_000_000 + len(records) * 1000,
            })
        current += timedelta(days=1)
    return records


# Make helper available to test modules that import from conftest
generate_price_records = _generate_price_records


# ---------------------------------------------------------------------------
# Mock yfinance DataFrame factory
# ---------------------------------------------------------------------------

def make_yf_dataframe(symbol: str, dates: list[str]) -> pd.DataFrame:
    """
    Create a minimal yfinance-style single-ticker DataFrame.
    Timestamps are UTC-aware, matching what yfinance returns for NSE tickers.
    """
    idx = pd.to_datetime(dates, utc=True)
    n   = len(dates)
    return pd.DataFrame({
        "Open":      [100.0 + i for i in range(n)],
        "High":      [105.0 + i for i in range(n)],
        "Low":       [98.0  + i for i in range(n)],
        "Close":     [103.0 + i for i in range(n)],
        "Adj Close": [102.0 + i for i in range(n)],
        "Volume":    [1_000_000  for _ in range(n)],
    }, index=idx)
