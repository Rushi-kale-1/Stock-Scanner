"""Unit tests for data/updater.py and data/calendar.py"""
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from data.calendar import (
    find_missing_sessions,
    get_trading_sessions,
    is_trading_session,
    last_trading_session,
    n_trading_sessions_before,
)
from data.storage import (
    count_prices,
    get_connection,
    get_date_range,
    get_sync_status,
    init_database,
    transaction,
    upsert_stock,
)
from data.updater import (
    BulkUpdateSummary,
    UpdateResult,
    calculate_requested_start,
    update_symbol,
    update_universe,
)


@pytest.fixture
def db(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS")
        upsert_stock(conn, "TCS.NS")
        upsert_stock(conn, "INFY.NS")
    return conn


# ---------------------------------------------------------------------------
# calculate_requested_start tests
# ---------------------------------------------------------------------------

def test_lookback_5y():
    start = calculate_requested_start("5y", reference=date(2024, 6, 15))
    assert start == date(2019, 6, 15)


def test_lookback_3y():
    start = calculate_requested_start("3y", reference=date(2024, 6, 15))
    assert start == date(2021, 6, 15)


def test_lookback_2y():
    start = calculate_requested_start("2y", reference=date(2024, 6, 15))
    assert start == date(2022, 6, 15)


def test_lookback_1y():
    start = calculate_requested_start("1y", reference=date(2024, 6, 15))
    assert start == date(2023, 6, 15)


def test_lookback_6m():
    start = calculate_requested_start("6m", reference=date(2024, 6, 15))
    assert start == date(2023, 12, 15)


def test_lookback_3m():
    start = calculate_requested_start("3m", reference=date(2024, 6, 15))
    assert start == date(2024, 3, 15)


def test_lookback_30d():
    start = calculate_requested_start("30d", reference=date(2024, 6, 15))
    assert start == date(2024, 5, 16)


def test_lookback_15d():
    start = calculate_requested_start("15d", reference=date(2024, 6, 15))
    assert start == date(2024, 5, 31)


def test_lookback_default_ref_today():
    start = calculate_requested_start("1y")
    assert start < date.today()


def test_lookback_invalid():
    with pytest.raises(ValueError):
        calculate_requested_start("invalid")


# ---------------------------------------------------------------------------
# update_symbol tests
# ---------------------------------------------------------------------------

MOCK_RECORDS = [
    {
        "symbol": "RELIANCE.NS",
        "trading_date": "2024-01-02",
        "open": 2800.0,
        "high": 2850.0,
        "low": 2790.0,
        "close": 2820.0,
        "adjusted_close": 2820.0,
        "volume": 5000000,
    },
    {
        "symbol": "RELIANCE.NS",
        "trading_date": "2024-01-03",
        "open": 2820.0,
        "high": 2900.0,
        "low": 2810.0,
        "close": 2890.0,
        "adjusted_close": 2890.0,
        "volume": 6000000,
    },
]


@patch("data.updater.fetcher.fetch_single")
def test_initial_download(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    result = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert result.status in ("success", "missing_sessions", "incomplete_coverage")
    assert result.inserted > 0 or result.updated >= 0
    assert result.earliest_date == "2024-01-02"
    assert result.latest_date == "2024-01-03"

    sync = get_sync_status(db, "RELIANCE.NS")
    assert sync is not None
    assert sync["earliest_stored_date"] == "2024-01-02"
    assert sync["latest_stored_date"] == "2024-01-03"


@patch("data.updater.fetcher.fetch_single")
def test_no_duplicate_on_second_run(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert count_prices(db, "RELIANCE.NS") == 2  # still 2, not 4


@patch("data.updater.fetcher.fetch_single")
def test_overlap_refresh_counts_updated(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    res1 = update_symbol(db, "RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 5))
    assert res1.inserted == 2
    assert res1.updated == 0

    res2 = update_symbol(db, "RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 5))
    assert res2.inserted == 0
    assert res2.updated == 2
    assert count_prices(db, "RELIANCE.NS") == 2


@patch("data.updater.fetcher.fetch_single")
def test_shorter_lookback_never_deletes_records(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    # Initial download covers 2024-01-02 to 2024-01-03
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert count_prices(db, "RELIANCE.NS") == 2

    # Now request shorter lookback (e.g. from 2024-01-03 onwards)
    mock_fetch.return_value = [MOCK_RECORDS[1]]
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 3), date(2024, 1, 5))

    # Older record from 2024-01-02 must still exist
    assert count_prices(db, "RELIANCE.NS") == 2
    earliest, latest = get_date_range(db, "RELIANCE.NS")
    assert earliest == "2024-01-02"
    assert latest == "2024-01-03"


@patch("data.updater.fetcher.fetch_single")
def test_incremental_fetch_older_history(mock_fetch, db):
    # First save later record
    mock_fetch.return_value = [MOCK_RECORDS[1]]
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 3), date(2024, 1, 5))
    assert count_prices(db, "RELIANCE.NS") == 1

    # Now request from 2024-01-01 -> triggers older history fetch
    def side_effect(sym, start, end):
        if start <= date(2024, 1, 2) <= end:
            return [MOCK_RECORDS[0]]
        return [MOCK_RECORDS[1]]

    mock_fetch.side_effect = side_effect
    res = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert count_prices(db, "RELIANCE.NS") == 2
    earliest, latest = get_date_range(db, "RELIANCE.NS")
    assert earliest == "2024-01-02"


@patch("data.updater.fetcher.fetch_single")
def test_failed_symbol_records_error(mock_fetch, db):
    mock_fetch.side_effect = Exception("Network down")
    result = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert result.status == "failed"
    assert result.error is not None
    assert "Network down" in result.error

    sync = get_sync_status(db, "RELIANCE.NS")
    assert sync is not None
    assert sync["last_sync_status"] == "failed"
    assert sync["last_error"] == "Network down"


@patch("data.updater.fetcher.fetch_single")
def test_progress_callback_called(mock_fetch, db):
    mock_fetch.return_value = MOCK_RECORDS
    cb = MagicMock()
    update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5), progress_callback=cb)
    assert cb.call_count >= 1


@patch("data.updater.fetcher.fetch_single")
def test_detects_missing_sessions(mock_fetch, db):
    # 2024-01-02 is Tuesday, 2024-01-04 is Thursday. 2024-01-03 Wednesday is missing!
    gap_records = [
        {
            "symbol": "RELIANCE.NS",
            "trading_date": "2024-01-02",
            "open": 2800.0,
            "high": 2850.0,
            "low": 2790.0,
            "close": 2820.0,
            "adjusted_close": 2820.0,
            "volume": 5000000,
        },
        {
            "symbol": "RELIANCE.NS",
            "trading_date": "2024-01-04",
            "open": 2820.0,
            "high": 2900.0,
            "low": 2810.0,
            "close": 2890.0,
            "adjusted_close": 2890.0,
            "volume": 6000000,
        },
    ]
    mock_fetch.return_value = gap_records
    res = update_symbol(db, "RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 4))
    assert res.status == "missing_sessions"
    assert "2024-01-03" in res.missing_sessions


@patch("data.updater.fetcher.fetch_single")
def test_empty_fetch_records(mock_fetch, db):
    mock_fetch.return_value = []
    res = update_symbol(db, "RELIANCE.NS", date(2024, 1, 1), date(2024, 1, 5))
    assert res.status == "incomplete_coverage"
    assert res.inserted == 0
    assert res.updated == 0


# ---------------------------------------------------------------------------
# update_universe tests
# ---------------------------------------------------------------------------

@patch("data.updater.fetcher.fetch_single")
def test_update_universe_success_and_failure_isolation(mock_fetch, db):
    def fetch_side_effect(sym, start, end):
        if sym == "RELIANCE.NS":
            return [
                {
                    "symbol": "RELIANCE.NS",
                    "trading_date": "2024-01-02",
                    "open": 2800.0,
                    "high": 2850.0,
                    "low": 2790.0,
                    "close": 2820.0,
                    "adjusted_close": 2820.0,
                    "volume": 5000000,
                }
            ]
        elif sym == "TCS.NS":
            raise RuntimeError("API Timeout")
        elif sym == "INFY.NS":
            return [
                {
                    "symbol": "INFY.NS",
                    "trading_date": "2024-01-03",
                    "open": 1500.0,
                    "high": 1520.0,
                    "low": 1490.0,
                    "close": 1510.0,
                    "adjusted_close": 1510.0,
                    "volume": 3000000,
                }
            ]
        return []

    mock_fetch.side_effect = fetch_side_effect
    progress_mock = MagicMock()

    symbols = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
    summary = update_universe(
        db,
        symbols,
        date(2024, 1, 2),
        date(2024, 1, 5),
        progress_callback=progress_mock,
    )

    assert summary.total == 3
    assert summary.failed == 1  # TCS.NS failed
    assert summary.successful + summary.partial == 2  # RELIANCE & INFY succeeded or partial
    assert summary.total_inserted == 2
    assert len(summary.results) == 3
    assert summary.latest_market_date == "2024-01-03"
    assert progress_mock.call_count >= 3


# ---------------------------------------------------------------------------
# calendar.py tests
# ---------------------------------------------------------------------------

def test_saturday_not_trading():
    assert is_trading_session(date(2024, 1, 6)) is False  # Saturday


def test_sunday_not_trading():
    assert is_trading_session(date(2024, 1, 7)) is False  # Sunday


def test_republic_day_not_trading():
    assert is_trading_session(date(2024, 1, 26)) is False  # Republic Day


def test_independence_day_not_trading():
    assert is_trading_session(date(2024, 8, 15)) is False  # Independence Day


def test_gandhi_jayanti_not_trading():
    assert is_trading_session(date(2024, 10, 2)) is False  # Gandhi Jayanti


def test_year_specific_holiday_2024():
    # 2024-03-25 is Holi in _YEAR_SPECIFIC_HOLIDAYS
    assert is_trading_session(date(2024, 3, 25)) is False


def test_weekday_non_holiday():
    # 2024-01-02 is a Tuesday and not a known holiday
    assert is_trading_session(date(2024, 1, 2)) is True


def test_get_trading_sessions_range():
    # 2024-01-01 (Mon) to 2024-01-05 (Fri) are all trading sessions
    sessions = get_trading_sessions(date(2024, 1, 1), date(2024, 1, 5))
    expected = [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
        date(2024, 1, 5),
    ]
    assert sessions == expected


def test_get_trading_sessions_inverted_range():
    sessions = get_trading_sessions(date(2024, 1, 5), date(2024, 1, 1))
    assert sessions == []


def test_find_missing_sessions():
    stored = {"2024-01-02", "2024-01-04"}  # 2024-01-03 (Wednesday) is missing
    missing = find_missing_sessions(stored, date(2024, 1, 2), date(2024, 1, 4))
    assert date(2024, 1, 3) in missing


def test_last_trading_session_on_trading_day():
    # Tuesday 2024-01-02 is a trading day
    assert last_trading_session(date(2024, 1, 2)) == date(2024, 1, 2)


def test_last_trading_session_on_weekend():
    # Sunday 2024-01-07 -> last trading session was Friday 2024-01-05
    assert last_trading_session(date(2024, 1, 7)) == date(2024, 1, 5)


def test_n_trading_sessions_before():
    # 3 sessions before Friday 2024-01-05 are Thu (01-04), Wed (01-03), Tue (01-02)
    # So 3 sessions before 2024-01-05 should be 2024-01-02
    res = n_trading_sessions_before(date(2024, 1, 5), 3)
    assert res == date(2024, 1, 2)


def test_n_trading_sessions_before_zero_or_negative():
    assert n_trading_sessions_before(date(2024, 1, 5), 0) == date(2024, 1, 5)
    assert n_trading_sessions_before(date(2024, 1, 5), -1) == date(2024, 1, 5)


def test_max_lookback_starts_at_full_history():
    from datetime import date
    from data.updater import FULL_HISTORY_START, calculate_requested_start
    assert calculate_requested_start("max", reference=date(2026, 1, 1)) == FULL_HISTORY_START


def test_repairs_recent_gap_behind_the_incremental_overlap(db, monkeypatch):
    from data.storage import get_prices, upsert_prices_batch

    start, missing, end = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 22)
    records = [
        dict(MOCK_RECORDS[0], trading_date=session.isoformat())
        for session in get_trading_sessions(start, end)
    ]
    upsert_prices_batch(db, [row for row in records if row["trading_date"] != missing.isoformat()])

    def yahoo(_symbol, first, last):
        return [row for row in records if first.isoformat() <= row["trading_date"] <= last.isoformat()]

    monkeypatch.setattr("data.updater.fetcher.fetch_single", yahoo)
    result = update_symbol(db, "RELIANCE.NS", start, end)
    assert [row["trading_date"] for row in get_prices(db, "RELIANCE.NS", start.isoformat(), end.isoformat())] == [
        row["trading_date"] for row in records
    ]
    assert result.inserted == 1
    assert result.missing_sessions == []
