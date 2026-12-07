"""
tests/test_conftest.py
======================
Unit tests for shared test fixtures and helpers defined in tests/conftest.py.
"""
from datetime import date
import pytest
import sqlite3
import pandas as pd

from tests.conftest import _generate_price_records, generate_price_records, make_yf_dataframe
from data.storage import get_db_stats, get_sync_status, get_prices


def test_clean_db_fixture(clean_db):
    """Verify clean_db fixture creates an initialized SQLite database."""
    assert isinstance(clean_db, sqlite3.Connection)
    stats = get_db_stats(clean_db)
    assert stats["total_stocks"] == 0
    assert stats["total_price_records"] == 0


def test_db_with_reliance_fixture(db_with_reliance):
    """Verify db_with_reliance fixture has RELIANCE.NS with 60 trading days."""
    stats = get_db_stats(db_with_reliance)
    assert stats["total_stocks"] == 1
    assert stats["total_price_records"] == 60

    status = get_sync_status(db_with_reliance, "RELIANCE.NS")
    assert status is not None
    assert status["symbol"] == "RELIANCE.NS"
    assert status["last_sync_status"] == "success"
    assert status["inserted_records"] == 60

    prices = get_prices(db_with_reliance, "RELIANCE.NS")
    assert len(prices) == 60
    assert prices[0]["trading_date"] == "2024-01-02"


def test_generate_price_records():
    """Verify _generate_price_records and generate_price_records generate weekday records."""
    records = generate_price_records("TCS.NS", date(2024, 1, 1), 10)
    assert len(records) == 10
    for r in records:
        assert r["symbol"] == "TCS.NS"
        assert "trading_date" in r
        assert "open" in r
        assert "high" in r
        assert "low" in r
        assert "close" in r
        assert "adjusted_close" in r
        assert "volume" in r
        # Verify no weekend dates
        d = date.fromisoformat(r["trading_date"])
        assert d.weekday() < 5


def test_make_yf_dataframe():
    """Verify make_yf_dataframe returns expected columns and UTC datetime index."""
    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    df = make_yf_dataframe("INFY.NS", dates)
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 3
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
    assert str(df.index.tz) == "UTC"


@pytest.mark.live
def test_live_marker_dummy():
    """Dummy test verifying the 'live' marker registration."""
    pass
