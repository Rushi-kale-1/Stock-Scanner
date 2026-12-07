# Stage 5 — Incremental Updater & Trading Calendar

## Goal

Implement the incremental update engine (`updater.py`) and trading-session calendar (`calendar.py`). These modules decide **what** to download and **when** existing coverage is sufficient — the fetcher only decides **how** to download.

---

## Files to Create

```
data/
├── updater.py     ← Coverage checking, missing-range detection, orchestration
└── calendar.py    ← NSE trading session awareness
```

---

## 5.1 — `data/calendar.py`

```python
"""
data/calendar.py
================
NSE trading-session calendar.

Responsibilities
----------------
- Determine whether a given date is a trading session on NSE.
- Return the list of expected trading sessions in a date range.
- Identify gaps in stored data vs expected sessions.
- Provide the last known trading date before a given date.

Approach
--------
NSE is open Monday–Friday and closed on Indian public holidays.
We use a holiday list that covers common NSE holidays.

IMPORTANT LIMITATION:
  This implementation uses a fixed holiday list as a fallback.
  For production accuracy, consider using the `exchange_calendars` library
  (pip install exchange-calendars) which maintains a live NSE calendar.
  If `exchange_calendars` is installed, it will be used automatically.

Fallback holidays are approximate and may miss occasional special closures
(election days, national mourning days, etc.). Always verify data gaps
against the NSE official holiday calendar before concluding data is missing.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional: exchange_calendars integration
# ---------------------------------------------------------------------------
try:
    import exchange_calendars as xcals
    _XCALS_AVAILABLE = True
    logger.info("exchange_calendars library available — using live NSE calendar.")
except ImportError:
    _XCALS_AVAILABLE = False
    logger.info("exchange_calendars not installed — using fallback NSE holiday list.")


# ---------------------------------------------------------------------------
# Fallback NSE holiday list (partial — covers common recurring holidays)
# ---------------------------------------------------------------------------
# Format: (month, day) — applied for every year.
# This covers national holidays observed by NSE most years.
# Holi, Diwali Laxmi Puja (Muhurat), etc. fall on different dates each year
# and cannot be reliably included here without year-specific data.
_RECURRING_HOLIDAYS: set[tuple[int, int]] = {
    (1, 26),   # Republic Day
    (8, 15),   # Independence Day
    (10, 2),   # Gandhi Jayanti
    (11, 1),   # Diwali (approximate — varies; use exchange_calendars for accuracy)
}

# Year-specific overrides: {year: set of (month, day)}
_YEAR_SPECIFIC_HOLIDAYS: dict[int, set[tuple[int, int]]] = {
    2024: {(1, 22), (3, 25), (3, 29), (4, 11), (4, 14), (4, 17), (4, 21),
           (5, 23), (6, 17), (7, 17), (8, 15), (10, 2), (10, 14), (10, 24),
           (11, 1), (11, 15), (12, 25)},
    2025: {(2, 26), (3, 14), (3, 31), (4, 10), (4, 14), (4, 18), (5, 1),
           (8, 15), (8, 27), (10, 2), (10, 2), (10, 21), (10, 23),
           (11, 5), (12, 25)},
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def is_trading_session(d: date) -> bool:
    """
    Return True if `d` is an NSE trading session.
    Uses exchange_calendars if available, otherwise the fallback list.
    """
    if d.weekday() >= 5:   # Saturday = 5, Sunday = 6
        return False

    if _XCALS_AVAILABLE:
        return _xcals_is_session(d)
    else:
        return not _is_fallback_holiday(d)


def get_trading_sessions(start: date, end: date) -> list[date]:
    """
    Return all NSE trading sessions in [start, end] inclusive.
    """
    if _XCALS_AVAILABLE:
        return _xcals_sessions(start, end)
    else:
        sessions: list[date] = []
        current = start
        while current <= end:
            if is_trading_session(current):
                sessions.append(current)
            current += timedelta(days=1)
        return sessions


def find_missing_sessions(
    stored_dates: set[str],
    start: date,
    end: date,
) -> list[date]:
    """
    Identify expected trading sessions in [start, end] that are absent from stored_dates.

    Parameters
    ----------
    stored_dates : set of YYYY-MM-DD strings from the database.
    start        : earliest date to check.
    end          : latest date to check (usually today or the latest market date).

    Returns
    -------
    List of date objects representing missing trading sessions.
    """
    expected = get_trading_sessions(start, end)
    missing  = [d for d in expected if d.strftime("%Y-%m-%d") not in stored_dates]
    return missing


def last_trading_session(reference: date | None = None) -> date:
    """
    Return the most recent completed NSE trading session on or before `reference`.
    Defaults to today.

    Does NOT guarantee the market data is actually available yet — yfinance
    may lag by one session for end-of-day data.
    """
    ref = reference or date.today()
    candidate = ref
    for _ in range(10):   # look back up to 10 calendar days
        if is_trading_session(candidate):
            return candidate
        candidate -= timedelta(days=1)
    raise RuntimeError(f"Could not find a trading session within 10 days of {ref}")


def n_trading_sessions_before(d: date, n: int) -> date:
    """
    Return the date that is `n` trading sessions before `d` (exclusive of `d`).
    Used to calculate the overlap start date.
    """
    count = 0
    candidate = d - timedelta(days=1)
    while count < n:
        if is_trading_session(candidate):
            count += 1
        candidate -= timedelta(days=1)
    return candidate + timedelta(days=1)   # corrects the final decrement


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _xcals_is_session(d: date) -> bool:
    try:
        cal = xcals.get_calendar("XBOM")   # Bombay Stock Exchange (BSE) ≈ NSE
        return cal.is_session(d.strftime("%Y-%m-%d"))
    except Exception:
        return not _is_fallback_holiday(d)


def _xcals_sessions(start: date, end: date) -> list[date]:
    try:
        cal = xcals.get_calendar("XBOM")
        sessions = cal.sessions_in_range(
            start.strftime("%Y-%m-%d"),
            end.strftime("%Y-%m-%d"),
        )
        return [s.date() for s in sessions]
    except Exception:
        # Fall back to manual loop
        return [d for d in _daterange(start, end) if not _is_fallback_holiday(d) and d.weekday() < 5]


def _is_fallback_holiday(d: date) -> bool:
    if (d.month, d.day) in _RECURRING_HOLIDAYS:
        return True
    year_holidays = _YEAR_SPECIFIC_HOLIDAYS.get(d.year, set())
    return (d.month, d.day) in year_holidays


def _daterange(start: date, end: date):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)
```

---

## 5.2 — `data/updater.py`

```python
"""
data/updater.py
===============
Incremental historical data update engine.

Responsibilities
----------------
- Determine whether a stock needs a full initial download or an incremental update.
- Calculate which date ranges are missing.
- Coordinate downloads through fetcher.py.
- Apply validation through validator.py.
- Perform UPSERT operations through storage.py.
- Update synchronization metadata.
- Implement configurable overlap refresh.
- Isolate per-stock failures.

NOT responsible for
-------------------
- Direct yfinance calls (delegated to fetcher.py).
- Database writes beyond calling storage.py functions.
- Trading calendar details (delegated to calendar.py).
- UI or progress display (caller provides a callback).

Incremental Update Rules
------------------------
1. If no data exists for a symbol → full download for the requested period.
2. If data exists:
   a. Check whether the requested start is earlier than earliest_stored_date.
      If so, download the missing older range.
   b. Refresh the last N trading sessions (overlap) to capture revised data.
   c. Detect and report internal session gaps.
3. Never delete existing records for a shorter lookback selection.
4. All downloads go through UPSERT — never raw INSERT only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

import sqlite3

from config.settings import OVERLAP_TRADING_SESSIONS
from data import calendar as cal
from data import fetcher, validator
from data import storage

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class UpdateResult:
    symbol:           str
    status:           str                 # sync_status code string
    inserted:         int   = 0
    updated:          int   = 0
    missing_sessions: list  = field(default_factory=list)
    error:            str | None = None
    earliest_date:    str | None = None
    latest_date:      str | None = None


@dataclass
class BulkUpdateSummary:
    total:              int = 0
    successful:         int = 0
    failed:             int = 0
    partial:            int = 0
    total_inserted:     int = 0
    total_updated:      int = 0
    results:            list[UpdateResult] = field(default_factory=list)
    latest_market_date: str | None = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def update_symbol(
    conn: sqlite3.Connection,
    symbol: str,
    requested_start: date,
    requested_end: date,
    *,
    overlap: int = OVERLAP_TRADING_SESSIONS,
    progress_callback: Callable[[str], None] | None = None,
) -> UpdateResult:
    """
    Perform an incremental update for a single symbol.

    Parameters
    ----------
    conn            : SQLite connection (caller owns the connection lifecycle).
    symbol          : Yahoo Finance ticker, e.g. "RELIANCE.NS".
    requested_start : The desired historical start date (from user's lookback selection).
    requested_end   : Usually today's date or the last known trading session.
    overlap         : Number of recent trading sessions to always re-fetch.
    progress_callback : Optional callable(message: str) for UI updates.

    Returns
    -------
    UpdateResult with status, inserted/updated counts, and any detected gaps.
    """
    def _notify(msg: str) -> None:
        if progress_callback:
            progress_callback(msg)
        logger.debug("[%s] %s", symbol, msg)

    try:
        earliest_stored, latest_stored = storage.get_date_range(conn, symbol)

        # ------------------------------------------------------------------ #
        # Determine which date ranges need downloading.                        #
        # ------------------------------------------------------------------ #
        ranges_to_fetch: list[tuple[date, date]] = []

        if earliest_stored is None:
            # Case 1: No data at all — full download.
            _notify(f"No existing data — downloading from {requested_start} to {requested_end}")
            ranges_to_fetch.append((requested_start, requested_end))

        else:
            earliest_dt = _parse_date(earliest_stored)
            latest_dt   = _parse_date(latest_stored)

            # Case 2a: Requested start is older than earliest stored → fetch older range.
            if requested_start < earliest_dt:
                older_end = earliest_dt   # up to (but not including) earliest stored
                _notify(f"Fetching older history: {requested_start} → {older_end}")
                ranges_to_fetch.append((requested_start, older_end))

            # Case 2b: Overlap refresh — always re-fetch last N trading sessions.
            overlap_start = cal.n_trading_sessions_before(
                latest_dt, overlap
            ) if latest_dt else requested_end
            overlap_start = max(overlap_start, requested_start)
            overlap_end   = requested_end
            _notify(f"Overlap refresh: {overlap_start} → {overlap_end}")
            ranges_to_fetch.append((overlap_start, overlap_end))

        # ------------------------------------------------------------------ #
        # Download and UPSERT each range.                                     #
        # ------------------------------------------------------------------ #
        total_inserted = 0
        total_updated  = 0

        for fetch_start, fetch_end in ranges_to_fetch:
            if fetch_start > fetch_end:
                continue

            raw_records = fetcher.fetch_single(symbol, fetch_start, fetch_end)
            if not raw_records:
                _notify(f"No records returned for {fetch_start} → {fetch_end}")
                continue

            vr = validator.validate_records(raw_records)
            if vr.invalid:
                logger.warning(
                    "[%s] %d invalid records discarded: %s",
                    symbol, len(vr.invalid), vr.summary(),
                )

            if not vr.valid:
                continue

            # Count existing rows before UPSERT for precise tracking.
            existing_count = _count_existing(conn, symbol, vr.valid)

            storage.upsert_prices_batch(conn, vr.valid)

            new_count = len(vr.valid)
            inserted  = new_count - existing_count
            updated   = existing_count

            total_inserted += max(inserted, 0)
            total_updated  += max(updated, 0)
            _notify(f"Upserted {new_count} records (inserted≈{inserted}, updated≈{updated})")

        # ------------------------------------------------------------------ #
        # Detect internal session gaps.                                       #
        # ------------------------------------------------------------------ #
        final_earliest, final_latest = storage.get_date_range(conn, symbol)
        missing_sessions: list[date] = []

        if final_earliest and final_latest:
            stored_dates = _get_stored_dates_set(conn, symbol)
            missing_sessions = cal.find_missing_sessions(
                stored_dates,
                _parse_date(final_earliest),
                _parse_date(final_latest),
            )
            if missing_sessions:
                logger.info(
                    "[%s] %d missing trading sessions detected.",
                    symbol, len(missing_sessions),
                )

        # ------------------------------------------------------------------ #
        # Determine status code.                                              #
        # ------------------------------------------------------------------ #
        if missing_sessions:
            status = "missing_sessions"
        elif final_earliest and _parse_date(final_earliest) > requested_start:
            status = "incomplete_coverage"
        else:
            status = "success"

        result = UpdateResult(
            symbol=symbol,
            status=status,
            inserted=total_inserted,
            updated=total_updated,
            missing_sessions=[d.strftime("%Y-%m-%d") for d in missing_sessions],
            earliest_date=final_earliest,
            latest_date=final_latest,
        )

        # ------------------------------------------------------------------ #
        # Persist sync metadata.                                              #
        # ------------------------------------------------------------------ #
        with storage.transaction(conn):
            storage.upsert_sync_status(conn, {
                "symbol":               symbol,
                "earliest_stored_date": final_earliest,
                "latest_stored_date":   final_latest,
                "last_sync_timestamp":  _utcnow(),
                "last_sync_status":     status,
                "last_error":           None,
                "inserted_records":     total_inserted,
                "updated_records":      total_updated,
            })

        return result

    except Exception as exc:
        logger.error("[%s] Update failed: %s", symbol, exc, exc_info=True)
        with storage.transaction(conn):
            storage.upsert_sync_status(conn, {
                "symbol":             symbol,
                "last_sync_timestamp": _utcnow(),
                "last_sync_status":   "failed",
                "last_error":         str(exc),
            })
        return UpdateResult(symbol=symbol, status="failed", error=str(exc))


def update_universe(
    conn: sqlite3.Connection,
    symbols: list[str],
    requested_start: date,
    requested_end: date,
    *,
    overlap: int = OVERLAP_TRADING_SESSIONS,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> BulkUpdateSummary:
    """
    Update all symbols in a list.
    One failure does not abort other symbols.

    Parameters
    ----------
    progress_callback : Optional callable(symbol, current_index, total).
    """
    summary = BulkUpdateSummary(total=len(symbols))
    latest_market_date: str | None = None

    for idx, symbol in enumerate(symbols):
        def _cb(msg: str) -> None:
            if progress_callback:
                progress_callback(symbol, idx + 1, len(symbols))

        # Ensure stock record exists in the stocks table.
        with storage.transaction(conn):
            storage.upsert_stock(conn, symbol)

        result = update_symbol(
            conn, symbol, requested_start, requested_end,
            overlap=overlap,
            progress_callback=_cb,
        )

        summary.results.append(result)
        summary.total_inserted += result.inserted
        summary.total_updated  += result.updated

        if result.status == "success":
            summary.successful += 1
        elif result.status == "failed":
            summary.failed += 1
        else:
            summary.partial += 1

        if result.latest_date:
            if latest_market_date is None or result.latest_date > latest_market_date:
                latest_market_date = result.latest_date

    summary.latest_market_date = latest_market_date
    return summary


def calculate_requested_start(lookback_key: str, reference: date | None = None) -> date:
    """
    Convert a lookback key to a start date using calendar-aware arithmetic.

    Parameters
    ----------
    lookback_key : one of "5y", "3y", "2y", "1y", "6m", "3m", "30d", "15d"
    reference    : end date (defaults to today)

    Returns
    -------
    Start date.
    """
    from dateutil.relativedelta import relativedelta
    ref = reference or date.today()

    mapping: dict[str, Any] = {
        "5y":  relativedelta(years=5),
        "3y":  relativedelta(years=3),
        "2y":  relativedelta(years=2),
        "1y":  relativedelta(years=1),
        "6m":  relativedelta(months=6),
        "3m":  relativedelta(months=3),
        "30d": relativedelta(days=30),
        "15d": relativedelta(days=15),
    }

    if lookback_key not in mapping:
        raise ValueError(
            f"Unknown lookback key: {lookback_key!r}. "
            f"Valid: {list(mapping.keys())}"
        )

    return ref - mapping[lookback_key]


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _count_existing(
    conn: sqlite3.Connection,
    symbol: str,
    records: list[dict],
) -> int:
    """Count how many of the given records already exist in daily_prices."""
    dates = tuple(r["trading_date"] for r in records)
    if not dates:
        return 0
    placeholders = ",".join("?" * len(dates))
    row = conn.execute(
        f"SELECT COUNT(*) FROM daily_prices WHERE symbol=? AND trading_date IN ({placeholders})",
        (symbol, *dates),
    ).fetchone()
    return row[0] if row else 0


def _get_stored_dates_set(conn: sqlite3.Connection, symbol: str) -> set[str]:
    rows = conn.execute(
        "SELECT trading_date FROM daily_prices WHERE symbol=?", (symbol,)
    ).fetchall()
    return {r[0] for r in rows}


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
```

> **Note:** `dateutil` (from `python-dateutil`) is a dependency of `pandas` and is already installed. No new package is needed.

---

## 5.3 — Tests — `tests/test_updater.py`

```python
"""Unit tests for data/updater.py"""
import pytest
from datetime import date
from unittest.mock import patch, MagicMock

from data.updater import calculate_requested_start, update_symbol, BulkUpdateSummary
from data.storage import get_connection, init_database, upsert_stock, transaction


@pytest.fixture
def db(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS")
    return conn


# --- calculate_requested_start ---

def test_lookback_1y():
    start = calculate_requested_start("1y", reference=date(2024, 6, 15))
    assert start == date(2023, 6, 15)

def test_lookback_6m():
    start = calculate_requested_start("6m", reference=date(2024, 6, 15))
    assert start == date(2023, 12, 15)

def test_lookback_30d():
    start = calculate_requested_start("30d", reference=date(2024, 6, 15))
    assert start == date(2024, 5, 16)

def test_lookback_invalid():
    with pytest.raises(ValueError):
        calculate_requested_start("invalid")


# --- update_symbol (mocked fetcher) ---

MOCK_RECORDS = [
    {"symbol": "RELIANCE.NS", "trading_date": "2024-01-02",
     "open": 2800.0, "high": 2850.0, "low": 2790.0, "close": 2820.0,
     "adjusted_close": 2820.0, "volume": 5000000},
    {"symbol": "RELIANCE.NS", "trading_date": "2024-01-03",
     "open": 2820.0, "high": 2900.0, "low": 2810.0, "close": 2890.0,
     "adjusted_close": 2890.0, "volume": 6000000},
]

@patch("data.updater.fetcher.fetch_single")
def test_initial_download(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    result = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert result.status in ("success", "missing_sessions", "incomplete_coverage")
    assert result.inserted > 0 or result.updated >= 0

@patch("data.updater.fetcher.fetch_single")
def test_no_duplicate_on_second_run(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    from data.storage import count_prices
    assert count_prices(db, "RELIANCE.NS") == 2   # still 2, not 4

@patch("data.updater.fetcher.fetch_single")
def test_failed_symbol_records_error(mock_fetch, db):
    mock_fetch.side_effect = Exception("Network down")
    result = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert result.status == "failed"
    assert result.error is not None


# --- calendar ---

from data.calendar import is_trading_session, get_trading_sessions, find_missing_sessions

def test_saturday_not_trading():
    assert is_trading_session(date(2024, 1, 6)) is False   # Saturday

def test_sunday_not_trading():
    assert is_trading_session(date(2024, 1, 7)) is False

def test_republic_day_not_trading():
    assert is_trading_session(date(2024, 1, 26)) is False  # Republic Day

def test_weekday_non_holiday():
    # 2024-01-02 is a Tuesday and not a known holiday
    assert is_trading_session(date(2024, 1, 2)) is True

def test_find_missing_sessions():
    stored = {"2024-01-02", "2024-01-04"}   # 2024-01-03 (Wednesday) is missing
    # Both dates are known trading sessions; 01-03 is missing
    missing = find_missing_sessions(stored, date(2024, 1, 2), date(2024, 1, 4))
    assert date(2024, 1, 3) in missing
```

---

## Acceptance Tests for Stage 5

- [ ] `python3 -m pytest tests/test_updater.py -v` — all tests pass.
- [ ] `calculate_requested_start("1y")` returns a date exactly one year ago (calendar-correct).
- [ ] Running `update_symbol()` twice for the same symbol does not create duplicates.
- [ ] A failed download for one symbol does not raise an exception to the caller.
- [ ] `find_missing_sessions()` correctly identifies a gap between two known trading sessions.

---

## Stage Checklist

- [ ] `data/calendar.py` created with fallback holiday list and optional `exchange_calendars` integration
- [ ] `data/updater.py` created with full incremental logic
- [ ] Overlap refresh is configurable via `settings.py`
- [ ] `calculate_requested_start()` uses calendar-aware arithmetic (not "30 days per month")
- [ ] Shorter lookback never triggers deletion of old records
- [ ] `tests/test_updater.py` created and passing

➡️ **Next: `06_data_manager.md`**
