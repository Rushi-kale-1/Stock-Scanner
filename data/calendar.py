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
from typing import Generator

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional: exchange_calendars integration
# ---------------------------------------------------------------------------
try:
    import exchange_calendars as xcals
    _XCALS_AVAILABLE = True
    logger.info("exchange_calendars library available — using live NSE calendar.")
except ImportError:
    xcals = None
    _XCALS_AVAILABLE = False
    logger.info("exchange_calendars not installed — using fallback NSE holiday list.")

_XBOM_CALENDAR = None


def _get_xbom_calendar():
    global _XBOM_CALENDAR
    if _XBOM_CALENDAR is None and _XCALS_AVAILABLE and xcals is not None:
        try:
            _XBOM_CALENDAR = xcals.get_calendar("XBOM")
        except Exception:
            _XBOM_CALENDAR = None
    return _XBOM_CALENDAR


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
           (8, 15), (8, 27), (10, 2), (10, 21), (10, 23),
           (11, 5), (12, 25)},
    # NSE CMTR71775, Capital Market segment.
    2026: {(1, 26), (3, 3), (3, 26), (3, 31), (4, 3), (4, 14), (5, 1),
           (5, 28), (6, 26), (9, 14), (10, 2), (10, 20), (11, 10), (11, 24), (12, 25)},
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

    if d.year == 2026:
        return not _is_fallback_holiday(d)
    if _XCALS_AVAILABLE:
        return _xcals_is_session(d)
    else:
        return not _is_fallback_holiday(d)


def get_trading_sessions(start: date, end: date) -> list[date]:
    """
    Return all NSE trading sessions in [start, end] inclusive.
    """
    if start.year < 2026 <= end.year:
        return get_trading_sessions(start, date(2025, 12, 31)) + get_trading_sessions(date(2026, 1, 1), end)
    if start.year == 2026 < end.year:
        return get_trading_sessions(start, date(2026, 12, 31)) + get_trading_sessions(date(2027, 1, 1), end)
    if start.year == 2026:
        return [d for d in _daterange(start, end) if is_trading_session(d)]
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
    if n <= 0:
        return d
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
        cal = _get_xbom_calendar()
        if cal is None:
            return not _is_fallback_holiday(d)
        return bool(cal.is_session(d.strftime("%Y-%m-%d")))
    except Exception:
        return not _is_fallback_holiday(d)


def _xcals_sessions(start: date, end: date) -> list[date]:
    if start > end:
        return []
    try:
        cal = _get_xbom_calendar()
        if cal is None:
            raise RuntimeError("XBOM calendar not available")
        sessions = cal.sessions_in_range(
            start.strftime("%Y-%m-%d"),
            end.strftime("%Y-%m-%d"),
        )
        return [s.date() for s in sessions]
    except Exception:
        # Fall back to manual loop
        return [d for d in _daterange(start, end) if not _is_fallback_holiday(d) and d.weekday() < 5]


def _is_fallback_holiday(d: date) -> bool:
    if d.year == 2026:
        return (d.month, d.day) in _YEAR_SPECIFIC_HOLIDAYS[2026]
    if (d.month, d.day) in _RECURRING_HOLIDAYS:
        return True
    year_holidays = _YEAR_SPECIFIC_HOLIDAYS.get(d.year, set())
    return (d.month, d.day) in year_holidays


def _daterange(start: date, end: date) -> Generator[date, None, None]:
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)
