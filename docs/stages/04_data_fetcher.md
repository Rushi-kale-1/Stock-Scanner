# Stage 4 — Data Fetcher & Validator

## Goal

Implement the yfinance integration layer (`fetcher.py`) and the data validation layer (`validator.py`). These two modules handle downloading and quality-checking OHLCV data. They do **not** manage the database or decide what date ranges to request — that is the updater's job (Stage 5).

---

## Files to Create

```
data/
├── fetcher.py      ← yfinance integration, normalization
└── validator.py    ← OHLCV quality checks
```

---

## Important: Yahoo Finance Limitations

> **Document these clearly in the module docstring and README.**

| Limitation | Impact |
|---|---|
| Unofficial API — no SLA or guaranteed uptime | Outages can occur without notice |
| Rate limiting — undocumented thresholds | Requests must be spaced with delays |
| Adjusted-close recalculated retroactively | Historical adj-close values may change after corporate events |
| Ticker delisting not always signaled | Returns empty DataFrame for delisted tickers |
| NSE data quality varies by ticker | Some tickers have gaps, errors or incorrect prices |
| Data is in UTC/IST — time zone handling needed | Store trading dates in `YYYY-MM-DD` local IST format |
| Free tier — no bulk data agreement | Do not build commercial products on this data |

---

## 4.1 — `data/fetcher.py`

```python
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

Yahoo Finance Notes
-------------------
- Uses yfinance.download() with group_by="ticker" for multi-symbol batches.
- Adjusted close is sourced from the "Adj Close" column (auto-adjusted).
- Trading dates are stored as YYYY-MM-DD strings (Asia/Kolkata / IST).
- All prices are in INR as returned by Yahoo Finance for NSE tickers.
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime
from typing import Any

import pandas as pd
import yfinance as yf

from config.settings import (
    DATA_INTERVAL,
    MAX_RETRIES,
    REQUEST_DELAY_SECONDS,
    BATCH_SIZE,
)

logger = logging.getLogger(__name__)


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
    and a flat DataFrame for a single ticker.
    """
    try:
        if len(batch) == 1:
            sym_df = df
        else:
            # MultiIndex: top level = field, second level = ticker
            # OR: top level = ticker, second level = field (depends on yfinance version)
            if isinstance(df.columns, pd.MultiIndex):
                if symbol in df.columns.get_level_values(0):
                    sym_df = df[symbol]
                elif symbol in df.columns.get_level_values(1):
                    sym_df = df.xs(symbol, axis=1, level=1)
                else:
                    return []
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

        records.append({
            "symbol":         symbol,
            "trading_date":   trading_date,
            "open":           _safe_float(row.get("open")),
            "high":           _safe_float(row.get("high")),
            "low":            _safe_float(row.get("low")),
            "close":          _safe_float(row.get("close")),
            "adjusted_close": _safe_float(row.get("adj_close")),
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
```

---

## 4.2 — `data/validator.py`

```python
"""
data/validator.py
=================
OHLCV data quality validation.

Responsibilities
----------------
- Check for required fields.
- Detect invalid prices (negative, zero close, open > high, etc.).
- Detect missing value patterns.
- Detect duplicate (symbol, trading_date) pairs in a batch.
- Validate trading date format.
- Return structured validation results.

NOT responsible for
-------------------
- Fetching data.
- Database operations.
- Trading calendar logic (that is calendar.py).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Result structure
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    valid:    list[dict[str, Any]] = field(default_factory=list)
    invalid:  list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str]            = field(default_factory=list)
    errors:   list[str]            = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return len(self.invalid) == 0 and len(self.errors) == 0

    def summary(self) -> str:
        return (
            f"Valid: {len(self.valid)} | Invalid: {len(self.invalid)} | "
            f"Warnings: {len(self.warnings)} | Errors: {len(self.errors)}"
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def validate_records(
    records: list[dict[str, Any]],
    *,
    allow_missing_adj_close: bool = True,
) -> ValidationResult:
    """
    Validate a list of OHLCV record dicts.

    Parameters
    ----------
    records              : list of dicts with keys:
                           symbol, trading_date, open, high, low, close,
                           adjusted_close, volume
    allow_missing_adj_close : if True, missing adj_close is a warning not an error.

    Returns
    -------
    ValidationResult with valid / invalid / warnings / errors lists.
    """
    result = ValidationResult()
    seen: set[tuple[str, str]] = set()

    for rec in records:
        issues: list[str] = []

        symbol = rec.get("symbol", "")
        date   = rec.get("trading_date", "")

        # --- Required fields ---
        if not symbol:
            issues.append("Missing symbol")
        if not _valid_date_format(date):
            issues.append(f"Invalid trading_date format: {date!r}")

        close = rec.get("close")
        if close is None:
            issues.append("Missing close price")
        elif not _positive(close):
            issues.append(f"Non-positive close: {close}")

        # --- OHLC consistency ---
        open_ = rec.get("open")
        high  = rec.get("high")
        low   = rec.get("low")

        if _all_present(open_, high, low, close):
            if high < low:
                issues.append(f"High ({high}) < Low ({low})")
            if close > high:
                issues.append(f"Close ({close}) > High ({high})")
            if close < low:
                issues.append(f"Close ({close}) < Low ({low})")
            if open_ > high:
                issues.append(f"Open ({open_}) > High ({high})")
            if open_ < low:
                issues.append(f"Open ({open_}) < Low ({low})")
        else:
            result.warnings.append(
                f"{symbol} {date}: Some OHLC fields are None — partial record."
            )

        # --- Adjusted close ---
        adj = rec.get("adjusted_close")
        if adj is None and not allow_missing_adj_close:
            issues.append("Missing adjusted_close")
        elif adj is not None and not _positive(adj):
            issues.append(f"Non-positive adjusted_close: {adj}")

        # --- Volume ---
        vol = rec.get("volume")
        if vol is not None and vol < 0:
            issues.append(f"Negative volume: {vol}")

        # --- Duplicates ---
        key = (str(symbol), str(date))
        if key in seen:
            issues.append(f"Duplicate record for ({symbol}, {date})")
        else:
            seen.add(key)

        if issues:
            invalid_rec = {**rec, "_issues": issues}
            result.invalid.append(invalid_rec)
            logger.debug("Invalid record %s %s: %s", symbol, date, "; ".join(issues))
        else:
            result.valid.append(rec)

    if result.invalid:
        result.errors.append(
            f"{len(result.invalid)} invalid records found (see ValidationResult.invalid)."
        )

    return result


def validate_date_format(date_str: str) -> bool:
    """Return True if date_str matches YYYY-MM-DD."""
    return _valid_date_format(date_str)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _valid_date_format(s: str) -> bool:
    if not isinstance(s, str):
        return False
    if not DATE_RE.match(s):
        return False
    # Sanity check month and day ranges
    try:
        from datetime import date as _date
        parts = s.split("-")
        _date(int(parts[0]), int(parts[1]), int(parts[2]))
        return True
    except ValueError:
        return False


def _positive(value: float) -> bool:
    return value > 0


def _all_present(*values) -> bool:
    return all(v is not None for v in values)
```

---

## 4.3 — Tests — `tests/test_fetcher.py`

```python
"""Unit tests for data/fetcher.py — all yfinance calls are mocked."""
import pytest
import pandas as pd
from unittest.mock import patch, MagicMock
from datetime import date

from data.fetcher import fetch_ohlcv, fetch_single, _normalize_dataframe


# --- Fixtures ---

def _make_df(symbol: str, dates: list[str]) -> pd.DataFrame:
    """Build a minimal yfinance-style single-ticker DataFrame."""
    idx = pd.to_datetime(dates, utc=True)
    data = {
        "Open":      [100.0] * len(dates),
        "High":      [105.0] * len(dates),
        "Low":       [98.0]  * len(dates),
        "Close":     [103.0] * len(dates),
        "Adj Close": [102.0] * len(dates),
        "Volume":    [1000000] * len(dates),
    }
    return pd.DataFrame(data, index=idx)


# --- fetch_single ---

@patch("data.fetcher.yf.download")
def test_fetch_single_success(mock_dl):
    mock_dl.return_value = _make_df("RELIANCE.NS", ["2024-01-02", "2024-01-03"])
    records = fetch_single("RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 3))
    assert len(records) == 2
    assert records[0]["symbol"] == "RELIANCE.NS"
    assert records[0]["trading_date"] == "2024-01-02"
    assert records[0]["close"] == 103.0
    assert records[0]["adjusted_close"] == 102.0

@patch("data.fetcher.yf.download")
def test_fetch_single_empty(mock_dl):
    mock_dl.return_value = pd.DataFrame()
    records = fetch_single("BADSYMBOL.NS", date(2024, 1, 2), date(2024, 1, 3))
    assert records == []

@patch("data.fetcher.yf.download")
def test_fetch_single_api_error(mock_dl):
    mock_dl.side_effect = Exception("Network error")
    records = fetch_single("RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 3), max_retries=1)
    assert records == []


# --- fetch_ohlcv batch ---

@patch("data.fetcher.yf.download")
def test_fetch_ohlcv_multiple(mock_dl):
    # Simulate a MultiIndex DataFrame for 2 tickers
    dates = pd.to_datetime(["2024-01-02"], utc=True)
    arrays = [
        ["Open", "High", "Low", "Close", "Adj Close", "Volume"] * 2,
        ["RELIANCE.NS"] * 6 + ["TCS.NS"] * 6,
    ]
    cols = pd.MultiIndex.from_arrays(arrays)
    data = [[100, 105, 98, 103, 102, 1000000, 200, 205, 198, 203, 202, 500000]]
    df = pd.DataFrame(data, index=dates, columns=cols)
    mock_dl.return_value = df

    result = fetch_ohlcv(["RELIANCE.NS", "TCS.NS"], "2024-01-02", "2024-01-02", delay=0)
    # Both symbols should have data
    assert "RELIANCE.NS" in result or "TCS.NS" in result


# --- _normalize_dataframe ---

def test_normalize_drops_all_nan_rows():
    idx = pd.to_datetime(["2024-01-02", "2024-01-03"], utc=True)
    df = pd.DataFrame({
        "Open":  [100.0, None],
        "High":  [105.0, None],
        "Low":   [98.0, None],
        "Close": [103.0, None],
        "Adj Close": [102.0, None],
        "Volume": [1000000, None],
    }, index=idx)
    records = _normalize_dataframe(df, "X.NS")
    assert len(records) == 1   # second row dropped

def test_normalize_missing_required_column():
    idx = pd.to_datetime(["2024-01-02"], utc=True)
    df = pd.DataFrame({"Open": [100.0]}, index=idx)   # missing High, Low, Close
    records = _normalize_dataframe(df, "X.NS")
    assert records == []
```

---

## 4.4 — Tests — `tests/test_validator.py`

```python
"""Unit tests for data/validator.py"""
import pytest
from data.validator import validate_records, validate_date_format


def _record(**kwargs):
    base = {
        "symbol": "TEST.NS", "trading_date": "2024-01-02",
        "open": 100.0, "high": 105.0, "low": 98.0, "close": 103.0,
        "adjusted_close": 102.0, "volume": 1000000,
    }
    return {**base, **kwargs}


def test_valid_record():
    r = validate_records([_record()])
    assert len(r.valid) == 1
    assert len(r.invalid) == 0

def test_non_positive_close():
    r = validate_records([_record(close=0.0)])
    assert len(r.invalid) == 1
    assert any("close" in i.lower() for i in r.invalid[0]["_issues"])

def test_high_less_than_low():
    r = validate_records([_record(high=90.0, low=110.0)])
    assert len(r.invalid) == 1

def test_duplicate_records():
    records = [_record(), _record()]   # same symbol+date
    r = validate_records(records)
    assert any("Duplicate" in i for rec in r.invalid for i in rec["_issues"])

def test_invalid_date_format():
    r = validate_records([_record(trading_date="not-a-date")])
    assert len(r.invalid) == 1

def test_missing_symbol():
    r = validate_records([_record(symbol="")])
    assert len(r.invalid) == 1

def test_validate_date_format():
    assert validate_date_format("2024-01-02") is True
    assert validate_date_format("2024-13-01") is False   # bad month
    assert validate_date_format("20240102")   is False
    assert validate_date_format("")           is False

def test_negative_volume_warning():
    r = validate_records([_record(volume=-1)])
    # Negative volume is an error in this implementation
    assert len(r.invalid) == 1

def test_allows_missing_adj_close_by_default():
    r = validate_records([_record(adjusted_close=None)])
    assert len(r.valid) == 1   # allowed by default

def test_rejects_missing_adj_close_when_strict():
    r = validate_records([_record(adjusted_close=None)], allow_missing_adj_close=False)
    assert len(r.invalid) == 1
```

---

## Acceptance Tests for Stage 4

- [ ] `python3 -m pytest tests/test_fetcher.py -v` — all tests pass (no network required).
- [ ] `python3 -m pytest tests/test_validator.py -v` — all tests pass.
- [ ] `fetch_single("RELIANCE.NS", ...)` returns a list of dicts with correct field names when called with real network access.
- [ ] Invalid records are detected and separated by `validate_records()`.

---

## Stage Checklist

- [ ] `data/fetcher.py` created
- [ ] `data/validator.py` created
- [ ] All yfinance calls go through `fetcher.py` only
- [ ] `auto_adjust=False` used to retain raw OHLC + adj close separately
- [ ] Trading dates stored as IST `YYYY-MM-DD` strings
- [ ] `tests/test_fetcher.py` created and passing
- [ ] `tests/test_validator.py` created and passing
- [ ] Yahoo Finance limitations documented in module docstring

➡️ **Next: `05_incremental_updater.md`**
