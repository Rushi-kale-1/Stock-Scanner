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
    records                 : list of dicts with keys:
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

        if open_ is not None and not _positive(open_):
            issues.append(f"Non-positive open: {open_}")
        if high is not None and not _positive(high):
            issues.append(f"Non-positive high: {high}")
        if low is not None and not _positive(low):
            issues.append(f"Non-positive low: {low}")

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


def _all_present(*values: Any) -> bool:
    return all(v is not None for v in values)
