"""
data/fetcher.py
===============
Yahoo Finance data-fetching layer.

Responsibilities
----------------
- Accept a list of ticker symbols and a date range.
- Call yfinance to download daily OHLCV data.
- Normalize the returned DataFrame into a list of dicts.
- Handle API-level errors, empty responses, and partial failures.
- Return structured records ready for the UPSERT pipeline.
- Apply configurable request delays and retry logic.

NOT responsible for
-------------------
- Deciding what date ranges to download (that is updater.py).
- Writing to the database (that is storage.py).
- Business logic.

Yahoo Finance Limitations & Notes
---------------------------------
1. Unofficial API — no SLA or guaranteed uptime: Outages or breaking changes
   can occur without notice.
2. Rate limiting — undocumented thresholds: Requests must be spaced with delays
   to avoid IP throttling / HTTP 429 errors.
3. Adjusted-close recalculated retroactively: Historical adj-close values may
   change after corporate actions (splits, dividends, bonus issues).
4. Ticker delisting not always signaled: yfinance returns empty DataFrame for
   delisted or invalid tickers rather than an explicit error.
5. NSE data quality varies by ticker: Some tickers have gaps, errors, or
   incorrect prices.
6. Time zone handling: yfinance provides UTC/IST timestamps; trading dates must
   be converted and stored as YYYY-MM-DD local IST strings.
7. Free tier — no bulk data agreement: Intended for personal / research use.
- Uses yfinance.download() with group_by="ticker" for multi-symbol batches.
- Adjusted close is sourced from the "Adj Close" column (auto_adjust=False).
- All prices are in INR as returned by Yahoo Finance for NSE tickers.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime
from threading import Lock
from typing import Any

import pandas as pd
import yfinance as yf

from config.settings import (
    BATCH_SIZE,
    DATA_INTERVAL,
    MAX_RETRIES,
    REQUEST_DELAY_SECONDS,
)

logger = logging.getLogger(__name__)
_download_lock = Lock()  # Older yfinance releases share download results between callers.


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_ohlcv(
    symbols: list[str],
    start_date: date | str,
    end_date: date | str,
    *,
    delay: float = REQUEST_DELAY_SECONDS,
    max_retries: int = MAX_RETRIES,
) -> dict[str, list[dict[str, Any]]]:
    """
    Download daily OHLCV data for one or more symbols.

    Parameters
    ----------
    symbols    : List of Yahoo Finance ticker symbols, e.g. ["RELIANCE.NS", "TCS.NS"]
    start_date : Start of the requested date range (inclusive).
    end_date   : End of the requested date range (inclusive).
    delay      : Seconds to wait between batch requests (rate limiting).
    max_retries: Number of retry attempts on transient failures.

    Returns
    -------
    dict mapping symbol -> list of normalized OHLCV record dicts.

    A record dict contains:
        {
            "symbol":         str,
            "trading_date":   str,   # YYYY-MM-DD
            "open":           float | None,
            "high":           float | None,
            "low":            float | None,
            "close":          float | None,
            "adjusted_close": float | None,
            "volume":         int | None,
        }

    Symbols that return no data are logged and excluded from the result.
    """
    if not symbols:
        return {}

    start_str = _to_date_str(start_date)
    end_str   = _to_date_str(end_date)

    logger.info(
        "Fetching %d symbol(s) from %s to %s",
        len(symbols), start_str, end_str,
    )

    # Split into batches to respect rate limits and memory.
    results: dict[str, list[dict[str, Any]]] = {}
    batches = _chunk(symbols, BATCH_SIZE)

    for batch_idx, batch in enumerate(batches):
        logger.debug("Batch %d/%d — %d symbols", batch_idx + 1, len(batches), len(batch))

        raw = _download_with_retry(batch, start_str, end_str, max_retries)
        if raw is None or raw.empty:
            logger.warning("Empty response for batch %d", batch_idx + 1)
            if batch_idx < len(batches) - 1:
                time.sleep(delay)
            continue

        for symbol in batch:
            records = _extract_symbol(raw, symbol, batch)
            if records:
                results[symbol] = records
            else:
                logger.warning("No data returned for %s", symbol)

        if batch_idx < len(batches) - 1:
            time.sleep(delay)

    logger.info("Successfully fetched data for %d / %d symbols", len(results), len(symbols))
    return results


def fetch_single(
    symbol: str,
    start_date: date | str,
    end_date: date | str,
    *,
    max_retries: int = MAX_RETRIES,
) -> list[dict[str, Any]]:
    """
    Convenience wrapper for a single symbol.

    Returns
    -------
    List of OHLCV record dicts (empty list if no data).
    """
    result = fetch_ohlcv([symbol], start_date, end_date, max_retries=max_retries)
    return result.get(symbol, [])


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _download_with_retry(
    symbols: list[str],
    start: str,
    end: str,
    max_retries: int,
) -> pd.DataFrame | None:
    """Call yfinance.download() with retry logic. Returns None on total failure."""
    # yfinance end date is exclusive — add one day to include end_date.
    end_exclusive = _add_one_day(end)

    for attempt in range(1, max_retries + 1):
        try:
            with _download_lock:
                df = yf.download(
                    tickers=" ".join(symbols),
                    start=start,
                    end=end_exclusive,
                    interval=DATA_INTERVAL,
                    group_by="ticker",
                    auto_adjust=False,   # Keep raw OHLC + Adj Close separately
                    progress=False,
                    threads=False,       # Avoid threading issues in the main process
                )
            if df is not None and not df.empty:
                return df
            logger.warning("Empty response (attempt %d/%d)", attempt, max_retries)
        except Exception as exc:
            logger.warning("Download error (attempt %d/%d): %s", attempt, max_retries, exc)
            if attempt < max_retries:
                backoff = REQUEST_DELAY_SECONDS * (2 ** (attempt - 1))
                logger.debug("Retrying in %.1f s …", backoff)
                time.sleep(backoff)

    logger.error("All %d download attempts failed for symbols: %s", max_retries, symbols)
    return None


def _extract_symbol(
    df: pd.DataFrame,
    symbol: str,
    batch: list[str],
) -> list[dict[str, Any]]:
    """
    Extract and normalize rows for one symbol from a yfinance multi-ticker DataFrame.

    yfinance returns a MultiIndex DataFrame when multiple tickers are requested
    and a flat DataFrame for a single ticker (or MultiIndex depending on version).
    """
    try:
        if isinstance(df.columns, pd.MultiIndex):
            if symbol in df.columns.get_level_values(0):
                sym_df = df[symbol]
            elif symbol in df.columns.get_level_values(1):
                sym_df = df.xs(symbol, axis=1, level=1)
            else:
                return []
        else:
            if len(batch) == 1:
                sym_df = df
            else:
                return []

        if sym_df is None or sym_df.empty:
            return []

        return _normalize_dataframe(sym_df, symbol)

    except (KeyError, ValueError) as exc:
        logger.warning("Failed to extract %s: %s", symbol, exc)
        return []


def _normalize_dataframe(df: pd.DataFrame, symbol: str) -> list[dict[str, Any]]:
    """
    Convert a per-symbol yfinance DataFrame to a list of normalized record dicts.

    Column name handling:
    - yfinance may return "Open", "High", "Low", "Close", "Adj Close", "Volume"
    - Normalize to lower-case internal names.
    - Drop rows where all OHLCV fields are NaN (non-trading days leaked through).
    """
    # Normalize column names to lowercase without spaces
    df = df.copy()
    df.columns = [str(c).lower().replace(" ", "_") for c in df.columns]

    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        logger.warning("Symbol %s missing columns: %s", symbol, missing)
        return []

    records: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        # Skip rows where all OHLCV are NaN (can happen on non-trading days)
        if pd.isna(row.get("close")) and pd.isna(row.get("open")):
            continue

        trading_date = _parse_trading_date(idx)
        if trading_date is None:
            continue

        adj_close_val = row.get("adj_close")
        if adj_close_val is None and "adjusted_close" in row:
            adj_close_val = row.get("adjusted_close")

        records.append({
            "symbol":         symbol,
            "trading_date":   trading_date,
            "open":           _safe_float(row.get("open")),
            "high":           _safe_float(row.get("high")),
            "low":            _safe_float(row.get("low")),
            "close":          _safe_float(row.get("close")),
            "adjusted_close": _safe_float(adj_close_val),
            "volume":         _safe_int(row.get("volume")),
        })

    return records


def _parse_trading_date(idx: Any) -> str | None:
    """Convert a pandas index value to a YYYY-MM-DD string in IST."""
    try:
        if isinstance(idx, pd.Timestamp):
            # yfinance returns UTC timestamps for NSE; convert to IST date.
            ts = idx
            if ts.tzinfo is not None:
                ts = ts.tz_convert("Asia/Kolkata")
            return ts.strftime("%Y-%m-%d")
        elif isinstance(idx, (date, datetime)):
            return idx.strftime("%Y-%m-%d")
        else:
            return str(idx)[:10]
    except Exception:
        return None


def _safe_float(value: Any) -> float | None:
    try:
        v = float(value)
        return None if pd.isna(v) else v
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    try:
        v = float(value)
        return None if pd.isna(v) else int(v)
    except (TypeError, ValueError):
        return None


def _to_date_str(d: date | str) -> str:
    if isinstance(d, str):
        return d
    return d.strftime("%Y-%m-%d")


def _add_one_day(date_str: str) -> str:
    """Return date_str + 1 day as a YYYY-MM-DD string (yfinance end is exclusive)."""
    from datetime import timedelta
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    return (d + timedelta(days=1)).strftime("%Y-%m-%d")


def _chunk(lst: list, size: int) -> list[list]:
    return [lst[i:i + size] for i in range(0, len(lst), size)]
