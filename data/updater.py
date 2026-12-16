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
from datetime import date, datetime, timedelta, timezone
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
    conn              : SQLite connection (caller owns the connection lifecycle).
    symbol            : Yahoo Finance ticker, e.g. "RELIANCE.NS".
    requested_start   : The desired historical start date (from user's lookback selection).
    requested_end     : Usually today's date or the last known trading session.
    overlap           : Number of recent trading sessions to always re-fetch.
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
        # Ensure stock record exists in the stocks table so foreign keys don't fail.
        if storage.get_stock(conn, symbol) is None:
            with storage.transaction(conn):
                storage.upsert_stock(conn, symbol)

        earliest_stored, latest_stored = storage.get_date_range(conn, symbol)

        # ------------------------------------------------------------------ #
        # Determine which date ranges need downloading.                      #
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
                older_end = earliest_dt   # up to earliest stored (UPSERT handles any overlap on earliest_dt)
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
        # Download and UPSERT each range.                                    #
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
        # Detect internal session gaps.                                      #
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
            # A newer stored candle can hide holes behind the normal overlap.
            # Retry recent gaps together, without rewriting dates already present.
            repair_start = max(requested_start, requested_end - timedelta(days=30))
            gaps = {d for d in missing_sessions if repair_start <= d <= requested_end}
            if gaps:
                wanted = {d.isoformat() for d in gaps}
                raw = fetcher.fetch_single(symbol, min(gaps), max(gaps))
                recovered = validator.validate_records(
                    [row for row in raw if row["trading_date"] in wanted]
                ).valid
                storage.upsert_prices_batch(conn, recovered)
                total_inserted += len(recovered)
                filled = {row["trading_date"] for row in recovered}
                missing_sessions = [d for d in missing_sessions if d.isoformat() not in filled]
            if missing_sessions:
                logger.info(
                    "[%s] %d missing trading sessions detected.",
                    symbol, len(missing_sessions),
                )

        # ------------------------------------------------------------------ #
        # Determine status code.                                             #
        # ------------------------------------------------------------------ #
        if missing_sessions:
            status = "missing_sessions"
        elif final_earliest and _parse_date(final_earliest) > requested_start \
                and requested_start != FULL_HISTORY_START:
            status = "incomplete_coverage"
        elif not final_earliest:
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
        # Persist sync metadata.                                             #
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
        try:
            if storage.get_stock(conn, symbol) is None:
                with storage.transaction(conn):
                    storage.upsert_stock(conn, symbol)
            with storage.transaction(conn):
                storage.upsert_sync_status(conn, {
                    "symbol":              symbol,
                    "last_sync_timestamp": _utcnow(),
                    "last_sync_status":    "failed",
                    "last_error":          str(exc),
                })
        except Exception as inner_exc:
            logger.warning("[%s] Failed to record failure sync_status: %s", symbol, inner_exc)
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
        if progress_callback:
            progress_callback(symbol, idx + 1, len(symbols))

        def _cb(msg: str) -> None:
            if progress_callback:
                progress_callback(symbol, idx + 1, len(symbols))

        # Ensure stock record exists in the stocks table.
        try:
            with storage.transaction(conn):
                storage.upsert_stock(conn, symbol)
        except Exception as exc:
            logger.warning("[%s] Could not upsert stock row: %s", symbol, exc)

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


# "max" lookback: ask Yahoo for everything since this date (earlier than any NSE listing it carries).
FULL_HISTORY_START = date(1990, 1, 1)


def calculate_requested_start(lookback_key: str, reference: date | None = None) -> date:
    """
    Convert a lookback key to a start date using calendar-aware arithmetic.

    Parameters
    ----------
    lookback_key : one of "max", "5y", "3y", "2y", "1y", "6m", "3m", "30d", "15d"
                   ("max" = from the start of the available history)
    reference    : end date (defaults to today)

    Returns
    -------
    Start date.
    """
    from dateutil.relativedelta import relativedelta
    ref = reference or date.today()
    if lookback_key == "max":
        return FULL_HISTORY_START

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
            f"Valid: {['max', *mapping.keys()]}"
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
    dates = [r["trading_date"] for r in records if "trading_date" in r]
    if not dates:
        return 0
    total = 0
    chunk_size = 500
    for i in range(0, len(dates), chunk_size):
        chunk = dates[i:i + chunk_size]
        placeholders = ",".join("?" * len(chunk))
        row = conn.execute(
            f"SELECT COUNT(*) FROM daily_prices WHERE symbol=? AND trading_date IN ({placeholders})",
            (symbol, *chunk),
        ).fetchone()
        if row:
            total += row[0]
    return total


def _get_stored_dates_set(conn: sqlite3.Connection, symbol: str) -> set[str]:
    rows = conn.execute(
        "SELECT trading_date FROM daily_prices WHERE symbol=?", (symbol,)
    ).fetchall()
    return {r[0] for r in rows}


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()
