"""
tests/test_fetcher.py
=====================
Unit tests for data/fetcher.py — all yfinance calls are mocked.
"""
from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from data.fetcher import (
    _add_one_day,
    _chunk,
    _extract_symbol,
    _normalize_dataframe,
    _parse_trading_date,
    _safe_float,
    _safe_int,
    _to_date_str,
    fetch_ohlcv,
    fetch_single,
)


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
    # Simulate a MultiIndex DataFrame for 2 tickers (level 0=field, level 1=ticker)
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
    assert "RELIANCE.NS" in result or "TCS.NS" in result
    assert "RELIANCE.NS" in result
    assert "TCS.NS" in result
    assert len(result["RELIANCE.NS"]) == 1
    assert result["RELIANCE.NS"][0]["close"] == 103.0
    assert result["TCS.NS"][0]["close"] == 203.0


@patch("data.fetcher.yf.download")
def test_fetch_ohlcv_ticker_level_0(mock_dl):
    # Simulate a MultiIndex DataFrame with level 0=ticker, level 1=field
    dates = pd.to_datetime(["2024-01-02"], utc=True)
    arrays = [
        ["INFY.NS"] * 6,
        ["Open", "High", "Low", "Close", "Adj Close", "Volume"],
    ]
    cols = pd.MultiIndex.from_arrays(arrays)
    data = [[1500, 1520, 1490, 1510, 1505, 800000]]
    df = pd.DataFrame(data, index=dates, columns=cols)
    mock_dl.return_value = df

    result = fetch_ohlcv(["INFY.NS"], "2024-01-02", "2024-01-02", delay=0)
    assert "INFY.NS" in result
    assert len(result["INFY.NS"]) == 1
    assert result["INFY.NS"][0]["close"] == 1510.0


def test_fetch_ohlcv_empty_symbols():
    result = fetch_ohlcv([], "2024-01-02", "2024-01-03")
    assert result == {}


@patch("data.fetcher.time.sleep")
@patch("data.fetcher.yf.download")
def test_fetch_ohlcv_retry_success(mock_dl, mock_sleep):
    # First attempt fails with exception, second succeeds
    df_good = _make_df("RELIANCE.NS", ["2024-01-02"])
    mock_dl.side_effect = [Exception("Temporary error"), df_good]

    result = fetch_ohlcv(["RELIANCE.NS"], "2024-01-02", "2024-01-02", delay=0, max_retries=2)
    assert "RELIANCE.NS" in result
    assert len(result["RELIANCE.NS"]) == 1
    assert mock_dl.call_count == 2
    mock_sleep.assert_called_once()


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


def test_normalize_adjusted_close_alternative_name():
    idx = pd.to_datetime(["2024-01-02"], utc=True)
    df = pd.DataFrame({
        "open": [100.0],
        "high": [105.0],
        "low": [95.0],
        "close": [102.0],
        "adjusted_close": [101.5],
        "volume": [50000],
    }, index=idx)
    records = _normalize_dataframe(df, "X.NS")
    assert len(records) == 1
    assert records[0]["adjusted_close"] == 101.5


# --- Helpers ---

def test_parse_trading_date():
    # UTC timestamp converted to IST
    ts_utc = pd.Timestamp("2024-01-01 18:30:00+0000")
    assert _parse_trading_date(ts_utc) == "2024-01-02"

    # Naive Timestamp
    ts_naive = pd.Timestamp("2024-01-02 00:00:00")
    assert _parse_trading_date(ts_naive) == "2024-01-02"

    # Python date and datetime
    assert _parse_trading_date(date(2024, 1, 2)) == "2024-01-02"
    assert _parse_trading_date(datetime(2024, 1, 2, 10, 30)) == "2024-01-02"

    # String format
    assert _parse_trading_date("2024-01-02 00:00:00") == "2024-01-02"


def test_safe_conversions():
    assert _safe_float(10.5) == 10.5
    assert _safe_float("12.34") == 12.34
    assert _safe_float(None) is None
    assert _safe_float(float("nan")) is None
    assert _safe_float("bad") is None

    assert _safe_int(100) == 100
    assert _safe_int("100") == 100
    assert _safe_int(100.0) == 100
    assert _safe_int(None) is None
    assert _safe_int(float("nan")) is None
    assert _safe_int("bad") is None


def test_to_date_str():
    assert _to_date_str("2024-01-02") == "2024-01-02"
    assert _to_date_str(date(2024, 1, 2)) == "2024-01-02"


def test_add_one_day():
    assert _add_one_day("2024-01-02") == "2024-01-03"
    assert _add_one_day("2024-02-28") == "2024-02-29"   # leap year 2024
    assert _add_one_day("2023-12-31") == "2024-01-01"


def test_chunk():
    assert _chunk([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    assert _chunk([], 3) == []
    assert _chunk([1, 2], 5) == [[1, 2]]
