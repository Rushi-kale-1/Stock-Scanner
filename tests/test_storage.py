"""Unit tests for data/storage.py"""
import pytest
import sqlite3
from data.storage import (
    get_connection,
    init_database,
    upsert_stock,
    get_stock,
    get_all_stocks,
    upsert_prices_batch,
    get_prices,
    get_date_range,
    count_prices,
    upsert_sync_status,
    get_sync_status,
    get_all_sync_statuses,
    insert_execution,
    insert_scanner_results,
    get_execution_history,
    get_db_stats,
    transaction,
    CURRENT_SCHEMA_VERSION,
)


@pytest.fixture
def db(tmp_path):
    """In-memory / temp-path SQLite database for each test."""
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    yield conn
    conn.close()


# --- Schema ---

def test_schema_version(db):
    row = db.execute("SELECT MAX(version) FROM schema_version").fetchone()
    assert row[0] == CURRENT_SCHEMA_VERSION


def test_tables_exist(db):
    tables = {
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    expected = {
        "stocks",
        "daily_prices",
        "sync_status",
        "stock_universes",
        "stock_universe_members",
        "scanner_execution_history",
        "scanner_results",
        "schema_version",
    }
    assert expected.issubset(tables)


def test_indexes_exist(db):
    indexes = {
        r[0]
        for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
    }
    expected = {
        "idx_daily_prices_symbol",
        "idx_daily_prices_date",
        "idx_daily_prices_sym_dt",
        "idx_scanner_results_exec",
        "idx_scanner_results_scn",
    }
    assert expected.issubset(indexes)


def test_idempotent_init(db):
    """Calling init_database twice must not raise or duplicate version rows."""
    init_database(db)
    count = db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0]
    assert count == 1


# --- Stocks ---

def test_upsert_stock_insert(db):
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="Reliance", sector="Energy")
    row = get_stock(db, "RELIANCE.NS")
    assert row is not None
    assert row["company_name"] == "Reliance"
    assert row["sector"] == "Energy"
    assert row["exchange"] == "NSE"
    assert row["is_active"] == 1


def test_upsert_stock_update(db):
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="Old Name")
    with transaction(db):
        upsert_stock(db, "RELIANCE.NS", company_name="New Name")
    row = get_stock(db, "RELIANCE.NS")
    assert row["company_name"] == "New Name"


def test_get_all_stocks(db):
    with transaction(db):
        upsert_stock(db, "TCS.NS", company_name="TCS")
        upsert_stock(db, "INFY.NS", company_name="Infosys")
    stocks = get_all_stocks(db)
    assert len(stocks) == 2
    symbols = [s["symbol"] for s in stocks]
    assert symbols == ["INFY.NS", "TCS.NS"]


# --- Daily prices ---

SAMPLE_PRICES = [
    {
        "symbol": "TCS.NS",
        "trading_date": "2024-01-02",
        "open": 3800.0,
        "high": 3850.0,
        "low": 3790.0,
        "close": 3820.0,
        "adjusted_close": 3820.0,
        "volume": 1200000,
    },
    {
        "symbol": "TCS.NS",
        "trading_date": "2024-01-03",
        "open": 3820.0,
        "high": 3900.0,
        "low": 3810.0,
        "close": 3890.0,
        "adjusted_close": 3890.0,
        "volume": 1500000,
    },
]


@pytest.fixture
def db_with_stock(db):
    with transaction(db):
        upsert_stock(db, "TCS.NS", company_name="TCS")
    return db


def test_upsert_prices_insert(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    assert count_prices(db_with_stock, "TCS.NS") == 2


def test_upsert_prices_empty(db_with_stock):
    ins, upd = upsert_prices_batch(db_with_stock, [])
    assert ins == 0
    assert upd == 0


def test_upsert_prices_no_duplicate(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)  # second call — must not duplicate
    assert count_prices(db_with_stock, "TCS.NS") == 2


def test_upsert_prices_update_existing(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    modified = [{**SAMPLE_PRICES[0], "close": 9999.0}]
    upsert_prices_batch(db_with_stock, modified)
    rows = get_prices(db_with_stock, "TCS.NS", "2024-01-02", "2024-01-02")
    assert len(rows) == 1
    assert rows[0]["close"] == 9999.0


def test_get_prices_filtering(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)

    # All prices
    all_rows = get_prices(db_with_stock, "TCS.NS")
    assert len(all_rows) == 2

    # Start date only
    start_only = get_prices(db_with_stock, "TCS.NS", start_date="2024-01-03")
    assert len(start_only) == 1
    assert start_only[0]["trading_date"] == "2024-01-03"

    # Between range
    between_rows = get_prices(
        db_with_stock, "TCS.NS", start_date="2024-01-02", end_date="2024-01-02"
    )
    assert len(between_rows) == 1
    assert between_rows[0]["trading_date"] == "2024-01-02"


def test_get_date_range(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    earliest, latest = get_date_range(db_with_stock, "TCS.NS")
    assert earliest == "2024-01-02"
    assert latest == "2024-01-03"


def test_no_data_date_range(db_with_stock):
    earliest, latest = get_date_range(db_with_stock, "TCS.NS")
    assert earliest is None
    assert latest is None


def test_count_prices_total_and_symbol(db_with_stock):
    with transaction(db_with_stock):
        upsert_stock(db_with_stock, "INFY.NS", company_name="Infosys")
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    infy_prices = [
        {
            "symbol": "INFY.NS",
            "trading_date": "2024-01-02",
            "open": 1500.0,
            "high": 1520.0,
            "low": 1490.0,
            "close": 1510.0,
            "adjusted_close": 1510.0,
            "volume": 800000,
        }
    ]
    upsert_prices_batch(db_with_stock, infy_prices)

    assert count_prices(db_with_stock) == 3
    assert count_prices(db_with_stock, "TCS.NS") == 2
    assert count_prices(db_with_stock, "INFY.NS") == 1


# --- Sync status ---

def test_upsert_sync_status(db_with_stock):
    with transaction(db_with_stock):
        upsert_sync_status(
            db_with_stock,
            {
                "symbol": "TCS.NS",
                "earliest_stored_date": "2023-01-02",
                "latest_stored_date": "2024-01-02",
                "last_sync_status": "success",
            },
        )
    row = get_sync_status(db_with_stock, "TCS.NS")
    assert row["last_sync_status"] == "success"
    assert row["earliest_stored_date"] == "2023-01-02"
    assert row["latest_stored_date"] == "2024-01-02"


def test_sync_status_update(db_with_stock):
    with transaction(db_with_stock):
        upsert_sync_status(
            db_with_stock, {"symbol": "TCS.NS", "last_sync_status": "stale"}
        )
    with transaction(db_with_stock):
        upsert_sync_status(
            db_with_stock, {"symbol": "TCS.NS", "last_sync_status": "success"}
        )
    row = get_sync_status(db_with_stock, "TCS.NS")
    assert row["last_sync_status"] == "success"


def test_get_all_sync_statuses(db_with_stock):
    with transaction(db_with_stock):
        upsert_stock(db_with_stock, "INFY.NS")
        upsert_sync_status(db_with_stock, {"symbol": "TCS.NS", "last_sync_status": "success"})
        upsert_sync_status(db_with_stock, {"symbol": "INFY.NS", "last_sync_status": "failed"})

    statuses = get_all_sync_statuses(db_with_stock)
    assert len(statuses) == 2
    assert statuses[0]["symbol"] == "INFY.NS"
    assert statuses[1]["symbol"] == "TCS.NS"


# --- Scanner execution & results ---

def test_scanner_execution_and_results(db_with_stock):
    exec_record = {
        "execution_id": "test-exec-1",
        "scanner_id": "momentum_52w",
        "scanner_name": "52-Week High Momentum",
        "execution_timestamp": "2024-01-03T10:00:00Z",
        "stock_universe": "nifty50",
        "execution_status": "success",
        "stocks_processed": 50,
        "matched_stocks": 1,
        "execution_duration": 1.25,
    }
    with transaction(db_with_stock):
        insert_execution(db_with_stock, exec_record)

    history = get_execution_history(db_with_stock)
    assert len(history) == 1
    assert history[0]["execution_id"] == "test-exec-1"
    assert history[0]["matched_stocks"] == 1

    results = [
        {
            "execution_id": "test-exec-1",
            "scanner_id": "momentum_52w",
            "symbol": "TCS.NS",
            "signal_date": "2024-01-03",
            "result_data": {"price": 3890.0, "pct_from_52w_high": 0.5},
        }
    ]
    with transaction(db_with_stock):
        insert_scanner_results(db_with_stock, results)

    rows = db_with_stock.execute(
        "SELECT * FROM scanner_results WHERE execution_id=?", ("test-exec-1",)
    ).fetchall()
    assert len(rows) == 1
    assert rows[0]["symbol"] == "TCS.NS"
    import json
    data = json.loads(rows[0]["result_data"])
    assert data["price"] == 3890.0


def test_insert_scanner_results_empty(db):
    insert_scanner_results(db, [])
    assert db.execute("SELECT COUNT(*) FROM scanner_results").fetchone()[0] == 0


# --- DB stats ---

def test_db_stats_empty(db):
    stats = get_db_stats(db)
    assert stats["total_stocks"] == 0
    assert stats["total_price_records"] == 0
    assert stats["earliest_date"] is None
    assert stats["latest_date"] is None
    assert stats["stale_or_problem_stocks"] == 0
    assert stats["last_sync_timestamp"] is None


def test_db_stats_populated(db_with_stock):
    upsert_prices_batch(db_with_stock, SAMPLE_PRICES)
    with transaction(db_with_stock):
        upsert_sync_status(
            db_with_stock,
            {
                "symbol": "TCS.NS",
                "last_sync_status": "stale",
                "last_sync_timestamp": "2024-01-03T12:00:00Z",
            },
        )
    stats = get_db_stats(db_with_stock)
    assert stats["total_stocks"] == 1
    assert stats["total_price_records"] == 2
    assert stats["earliest_date"] == "2024-01-02"
    assert stats["latest_date"] == "2024-01-03"
    assert stats["stale_or_problem_stocks"] == 1
    assert stats["last_sync_timestamp"] == "2024-01-03T12:00:00Z"


# --- Transaction rollback & Foreign keys ---

def test_transaction_rollback(db):
    with pytest.raises(ValueError):
        with transaction(db):
            upsert_stock(db, "ROLLBACK.NS", company_name="Rollback Inc")
            raise ValueError("Forced error")

    assert get_stock(db, "ROLLBACK.NS") is None


def test_foreign_key_enforcement(db):
    # daily_prices requires stock in stocks table
    with pytest.raises(sqlite3.IntegrityError):
        with transaction(db):
            db.execute(
                """
                INSERT INTO daily_prices (symbol, trading_date, close)
                VALUES ('NONEXISTENT.NS', '2024-01-01', 100.0)
                """
            )
