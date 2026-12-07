"""
tests/test_data_manager.py
==========================
Unit and integration tests for DataManager and CoverageReport.
"""

from datetime import date
from unittest.mock import MagicMock, patch
import pathlib
import pytest
import pandas as pd

from data.data_manager import DataManager, CoverageReport
from data.storage import (
    get_connection,
    init_database,
    upsert_stock,
    upsert_prices_batch,
    upsert_sync_status,
    transaction,
)


@pytest.fixture
def dm(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS")
        upsert_prices_batch(
            conn,
            [
                {
                    "symbol": "RELIANCE.NS",
                    "trading_date": "2024-01-02",
                    "open": 100.0,
                    "high": 110.0,
                    "low": 95.0,
                    "close": 105.0,
                    "adjusted_close": 105.0,
                    "volume": 1000,
                },
                {
                    "symbol": "RELIANCE.NS",
                    "trading_date": "2024-01-03",
                    "open": 105.0,
                    "high": 115.0,
                    "low": 100.0,
                    "close": 112.0,
                    "adjusted_close": 112.0,
                    "volume": 1200,
                },
            ],
        )
        upsert_sync_status(
            conn,
            {
                "symbol": "RELIANCE.NS",
                "earliest_stored_date": "2024-01-02",
                "latest_stored_date": "2024-01-03",
                "last_sync_status": "success",
                "inserted_records": 2,
                "updated_records": 0,
            },
        )
    conn.close()

    dm = DataManager(tmp_path / "test.db")
    dm.open()
    yield dm
    dm.close()


def test_get_ohlcv_returns_dataframe(dm):
    data = dm.get_ohlcv(["RELIANCE.NS"])
    assert "RELIANCE.NS" in data
    df = data["RELIANCE.NS"]
    assert len(df) == 2
    assert "close" in df.columns
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.name == "trading_date"
    assert list(df["close"]) == [105.0, 112.0]


def test_get_ohlcv_missing_symbol_excluded(dm):
    data = dm.get_ohlcv(["DOESNOTEXIST.NS"])
    assert "DOESNOTEXIST.NS" not in data


def test_get_ohlcv_filtering(dm):
    # Filter with string
    data_str = dm.get_ohlcv(["RELIANCE.NS"], start_date="2024-01-03")
    assert len(data_str["RELIANCE.NS"]) == 1
    assert data_str["RELIANCE.NS"].iloc[0]["close"] == 112.0

    # Filter with date object
    data_date = dm.get_ohlcv(["RELIANCE.NS"], start_date=date(2024, 1, 3))
    assert len(data_date["RELIANCE.NS"]) == 1

    # Filter with start and end date
    data_range = dm.get_ohlcv(
        ["RELIANCE.NS"],
        start_date="2024-01-02",
        end_date="2024-01-02",
    )
    assert len(data_range["RELIANCE.NS"]) == 1
    assert data_range["RELIANCE.NS"].iloc[0]["close"] == 105.0


def test_coverage_sufficient(dm):
    report = dm.check_coverage(["RELIANCE.NS"], min_sessions=2)
    assert "RELIANCE.NS" in report.sufficient
    assert "RELIANCE.NS" not in report.insufficient
    assert report.all_sufficient is True
    assert report.details["RELIANCE.NS"]["coverage"] == "sufficient"


def test_coverage_insufficient(dm):
    report = dm.check_coverage(["RELIANCE.NS"], min_sessions=100)
    assert "RELIANCE.NS" in report.insufficient
    assert report.all_sufficient is False
    assert report.details["RELIANCE.NS"]["shortfall"] == 98


def test_coverage_never_synced(dm):
    with transaction(dm._conn):
        upsert_stock(dm._conn, "ZOMATO.NS")
    report = dm.check_coverage(["ZOMATO.NS"], min_sessions=1)
    assert "ZOMATO.NS" in report.never_synced
    assert report.all_sufficient is False
    assert report.details["ZOMATO.NS"]["status"] == "never_synced"


def test_coverage_never_synced_explicit_status(dm):
    with transaction(dm._conn):
        upsert_stock(dm._conn, "PAYTM.NS")
        upsert_sync_status(
            dm._conn,
            {
                "symbol": "PAYTM.NS",
                "last_sync_status": "never_synced",
            },
        )
    report = dm.check_coverage(["PAYTM.NS"], min_sessions=1)
    assert "PAYTM.NS" in report.never_synced


def test_coverage_report_summary():
    report = CoverageReport(
        requested_symbols=["A", "B", "C"],
        min_sessions_required=10,
        sufficient=["A"],
        insufficient=["B"],
        never_synced=["C"],
    )
    assert report.summary() == "Sufficient: 1 | Insufficient: 1 | Never synced: 1"
    assert report.all_sufficient is False


def test_context_manager():
    """DataManager works as a context manager."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        db = pathlib.Path(tmp) / "cm.db"
        with DataManager(db) as dm:
            stats = dm.get_db_stats()
            assert stats["total_stocks"] == 0


def test_requires_open_raises():
    dm = DataManager()
    with pytest.raises(RuntimeError, match="not open"):
        dm.get_ohlcv(["RELIANCE.NS"])

    with pytest.raises(RuntimeError, match="not open"):
        dm.get_latest_date("RELIANCE.NS")

    with pytest.raises(RuntimeError, match="not open"):
        dm.get_earliest_date("RELIANCE.NS")

    with pytest.raises(RuntimeError, match="not open"):
        dm.count_stored_sessions("RELIANCE.NS")

    with pytest.raises(RuntimeError, match="not open"):
        dm.check_coverage(["RELIANCE.NS"])

    with pytest.raises(RuntimeError, match="not open"):
        dm.update(["RELIANCE.NS"])

    with pytest.raises(RuntimeError, match="not open"):
        dm.get_db_stats()

    with pytest.raises(RuntimeError, match="not open"):
        dm.get_all_sync_statuses()


def test_in_memory_cache(dm):
    data1 = dm.get_ohlcv(["RELIANCE.NS"])
    data2 = dm.get_ohlcv(["RELIANCE.NS"])
    assert data1["RELIANCE.NS"] is data2["RELIANCE.NS"]  # same object from cache

    # use_cache=False bypasses returning from cache
    data3 = dm.get_ohlcv(["RELIANCE.NS"], use_cache=False)
    assert data3["RELIANCE.NS"] is not data1["RELIANCE.NS"]
    pd.testing.assert_frame_equal(data1["RELIANCE.NS"], data3["RELIANCE.NS"])


def test_cache_cleared_on_close(dm):
    dm.get_ohlcv(["RELIANCE.NS"])
    assert len(dm._cache) > 0
    dm.close()
    assert len(dm._cache) == 0
    assert dm._conn is None


def test_get_dates_and_counts(dm):
    assert dm.get_latest_date("RELIANCE.NS") == "2024-01-03"
    assert dm.get_earliest_date("RELIANCE.NS") == "2024-01-02"
    assert dm.count_stored_sessions("RELIANCE.NS") == 2

    assert dm.get_latest_date("DOESNOTEXIST.NS") is None
    assert dm.get_earliest_date("DOESNOTEXIST.NS") is None
    assert dm.count_stored_sessions("DOESNOTEXIST.NS") == 0


def test_get_db_stats_and_sync_statuses(dm):
    stats = dm.get_db_stats()
    assert stats["total_stocks"] == 1
    assert stats["total_price_records"] == 2
    assert stats["earliest_date"] == "2024-01-02"
    assert stats["latest_date"] == "2024-01-03"

    statuses = dm.get_all_sync_statuses()
    assert len(statuses) == 1
    assert statuses[0]["symbol"] == "RELIANCE.NS"
    assert statuses[0]["last_sync_status"] == "success"


def test_update_coordination(dm):
    # Populate cache first
    dm.get_ohlcv(["RELIANCE.NS"])
    assert len(dm._cache) > 0

    mock_summary = MagicMock()
    with patch("data.updater.update_universe", return_value=mock_summary) as mock_update:
        cb = MagicMock()
        result = dm.update(
            ["RELIANCE.NS"],
            lookback_key="1y",
            end_date=date(2024, 1, 10),
            progress_callback=cb,
        )
        assert result is mock_summary
        # Cache was cleared before update
        assert len(dm._cache) == 0
        mock_update.assert_called_once()
        args, kwargs = mock_update.call_args
        assert args[0] == dm._conn
        assert args[1] == ["RELIANCE.NS"]
        assert kwargs["requested_end"] == date(2024, 1, 10)
        assert kwargs["progress_callback"] is cb
