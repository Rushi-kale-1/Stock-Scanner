"""Unit tests for core/scanner_runner.py and execution_manager.py"""
import types
from pathlib import Path
import pytest

from core.scanner_interface import ScannerMeta, ScannerResult
from core.scanner_runner import ScannerRunner, ExecutionReport, _safe_run, _validate_results, _normalise_result
from core.execution_manager import ExecutionManager, BulkExecutionSummary
from data.data_manager import DataManager
from data.storage import (
    get_connection,
    init_database,
    upsert_stock,
    upsert_prices_batch,
    upsert_sync_status,
    transaction,
)


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path):
    conn = get_connection(tmp_path / "runner.db")
    init_database(conn)
    with transaction(conn):
        upsert_stock(conn, "TCS.NS")
        upsert_prices_batch(conn, [
            {
                "symbol": "TCS.NS",
                "trading_date": f"2024-01-{d:02d}",
                "open": 100.0,
                "high": 110.0,
                "low": 95.0,
                "close": 100.0 + d,
                "adjusted_close": 100.0 + d,
                "volume": 1000,
            }
            for d in range(2, 32)   # 30 records
        ])
        upsert_sync_status(conn, {
            "symbol": "TCS.NS",
            "earliest_stored_date": "2024-01-02",
            "latest_stored_date": "2024-01-31",
            "last_sync_status": "success",
            "inserted_records": 30,
            "updated_records": 0,
        })
    conn.close()
    return tmp_path / "runner.db"


@pytest.fixture
def dm(db):
    dm = DataManager(db)
    dm.open()
    yield dm
    dm.close()


def _make_meta(required=20) -> ScannerMeta:
    return ScannerMeta(
        scanner_id="test_scan",
        scanner_name="Test Scan",
        description="Test",
        version="1.0.0",
        required_history_days=required,
        module_path="/fake/test_scan.py",
        module_name="test_scan",
    )


def _make_module(return_value=None, default_config=None):
    m = types.ModuleType("test_scan")
    m.SCANNER_ID = "test_scan"
    m.SCANNER_NAME = "Test Scan"
    m.DESCRIPTION = "Test"
    m.VERSION = "1.0.0"
    m.REQUIRED_HISTORY_DAYS = 20
    m.run = lambda data, config: (return_value if return_value is not None else [])
    if default_config is not None:
        m.get_default_config = lambda: default_config
    return m


# ---------------------------------------------------------------------------
# ScannerRunner tests
# ---------------------------------------------------------------------------

def test_run_no_matches(dm):
    runner = ScannerRunner(dm)
    meta   = _make_meta(required=20)
    module = _make_module(return_value=[])
    report = runner.run(meta, module, ["TCS.NS"])
    assert report.execution_status == "success"
    assert report.matched_stocks == 0
    assert report.stocks_processed == 1


def test_run_with_match(dm):
    result_dict = {"symbol": "TCS.NS", "signal_date": "2024-01-31"}
    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), _make_module([result_dict]), ["TCS.NS"])
    assert report.matched_stocks == 1
    assert report.results[0]["symbol"] == "TCS.NS"
    assert report.results[0]["signal_date"] == "2024-01-31"


def test_run_with_scanner_result_instance(dm):
    res = ScannerResult(symbol="TCS.NS", signal_date="2024-01-31", metrics={"rsi": 70.0}, notes="ok")
    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), _make_module([res]), ["TCS.NS"])
    assert report.matched_stocks == 1
    assert report.results[0]["metrics"]["rsi"] == 70.0


def test_run_insufficient_coverage(dm):
    runner = ScannerRunner(dm)
    meta   = _make_meta(required=9999)   # impossible requirement
    report = runner.run(meta, _make_module(), ["TCS.NS"])
    assert report.execution_status == "skipped"


def test_run_never_synced(dm):
    runner = ScannerRunner(dm)
    meta = _make_meta(required=20)
    report = runner.run(meta, _make_module(), ["UNSYNCED.NS"])
    assert report.execution_status == "skipped"
    assert len(report.errors) > 0


def test_run_exception_in_run_function(dm):
    m = _make_module()
    m.run = lambda data, config: (_ for _ in ()).throw(RuntimeError("boom"))
    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), m, ["TCS.NS"])
    # Should not raise; execution_status may be success with 0 matches
    assert report.matched_stocks == 0


def test_run_invalid_result_dict(dm):
    # Result dict missing 'signal_date'
    m = _make_module([{"symbol": "TCS.NS"}])
    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), m, ["TCS.NS"])
    assert report.matched_stocks == 0
    assert len(report.errors) > 0


def test_run_duration_recorded(dm):
    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), _make_module(), ["TCS.NS"])
    assert report.execution_duration >= 0.0


def test_run_config_merge(dm):
    passed_configs = []

    def custom_run(data, config):
        passed_configs.append(config)
        return []

    m = _make_module()
    m.get_default_config = lambda: {"threshold": 1.0, "param": "default"}
    m.run = custom_run

    runner = ScannerRunner(dm)
    report = runner.run(_make_meta(), m, ["TCS.NS"], config={"threshold": 2.5})
    assert report.execution_status == "success"
    assert len(passed_configs) == 1
    assert passed_configs[0]["threshold"] == 2.5
    assert passed_configs[0]["param"] == "default"


def test_safe_run_edge_cases():
    m = types.ModuleType("dummy")
    # Returns None
    m.run = lambda d, c: None
    assert _safe_run(m, {}, {}, "dummy") == []

    # Returns non-list
    m.run = lambda d, c: "not-a-list"
    assert _safe_run(m, {}, {}, "dummy") == []

    # Raises exception
    def raiser(d, c):
        raise ValueError("error")
    m.run = raiser
    assert _safe_run(m, {}, {}, "dummy") == []


def test_validate_results_edge_cases():
    valid, errors = _validate_results([
        123,  # neither dict nor ScannerResult
        {"symbol": "TCS.NS"},  # missing signal_date
        {"symbol": "", "signal_date": "2024-01-01"},  # invalid symbol
        ScannerResult(symbol="", signal_date="2024-01-01"),  # invalid ScannerResult
        {"symbol": "INFY.NS", "signal_date": "invalid-date"},  # invalid date
        {"symbol": "RELIANCE.NS", "signal_date": "2024-01-01", "custom_metric": 42},  # extra field
    ], "test_scan")

    assert len(errors) == 5
    assert len(valid) == 1
    norm = _normalise_result(valid[0])
    assert norm["symbol"] == "RELIANCE.NS"
    assert norm["metrics"]["custom_metric"] == 42


# ---------------------------------------------------------------------------
# ExecutionManager tests
# ---------------------------------------------------------------------------

@pytest.fixture
def scanner_dir(tmp_path):
    d = tmp_path / "scanners"
    d.mkdir()
    (d / "test_scanner.py").write_text('''
SCANNER_ID            = "test_scanner"
SCANNER_NAME          = "Test"
DESCRIPTION           = "desc"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 20
def run(data, config): return []
''')
    return d


def test_available_scanners(dm, scanner_dir):
    em = ExecutionManager(dm)
    em._loader = __import__("core.scanner_loader", fromlist=["ScannerLoader"]).ScannerLoader(scanner_dir)
    metas = em.available_scanners()
    assert any(m.scanner_id == "test_scanner" for m in metas)


def test_run_all_no_scanners(dm, tmp_path):
    empty_dir = tmp_path / "empty_scanners"
    empty_dir.mkdir()
    em = ExecutionManager(dm)
    from core.scanner_loader import ScannerLoader
    em._loader = ScannerLoader(empty_dir)
    summary = em.run_all(["TCS.NS"])
    assert summary.total_scanners == 0


def test_one_failure_does_not_abort_others(dm, tmp_path):
    sdir = tmp_path / "scanners"
    sdir.mkdir()
    (sdir / "good.py").write_text('''
SCANNER_ID = "good"; SCANNER_NAME = "Good"; DESCRIPTION = "ok"
VERSION = "1.0.0"; REQUIRED_HISTORY_DAYS = 20
def run(d, c): return []
''')
    (sdir / "bad.py").write_text('''
SCANNER_ID = "bad"; SCANNER_NAME = "Bad"; DESCRIPTION = "fails"
VERSION = "1.0.0"; REQUIRED_HISTORY_DAYS = 20
def run(d, c): raise RuntimeError("intentional failure")
''')
    from core.scanner_loader import ScannerLoader
    em = ExecutionManager(dm)
    em._loader = ScannerLoader(sdir)
    em._runner = ScannerRunner(dm)
    summary = em.run_all(["TCS.NS"])
    assert summary.total_scanners == 2
    # Both ran without the application crashing
    assert len(summary.reports) == 2


def test_run_one_success_and_not_found(dm, scanner_dir):
    from core.scanner_loader import ScannerLoader
    em = ExecutionManager(dm)
    em._loader = ScannerLoader(scanner_dir)

    # Found
    report = em.run_one("test_scanner", ["TCS.NS"])
    assert report.execution_status == "success"

    # Not found
    missing_report = em.run_one("non_existent", ["TCS.NS"])
    assert missing_report.execution_status == "failed"
    assert "not found" in missing_report.errors[0]


def test_run_selected(dm, scanner_dir):
    from core.scanner_loader import ScannerLoader
    em = ExecutionManager(dm)
    em._loader = ScannerLoader(scanner_dir)

    summary = em.run_selected(["test_scanner", "non_existent"], ["TCS.NS"])
    assert summary.total_scanners == 2
    assert summary.successful == 1
    assert summary.failed == 1
    assert len(summary.reports) == 2


def test_store_report_and_get_history(dm, db):
    em = ExecutionManager(dm, db_path=db)
    meta = _make_meta(required=20)
    module = _make_module([{"symbol": "TCS.NS", "signal_date": "2024-01-31", "metrics": {"rsi": 65}}])

    report = em._runner.run(meta, module, ["TCS.NS"], universe_name="test_universe")
    em._store_report(report, "test_universe")

    history = em.get_history(limit=10)
    assert len(history) == 1
    row = history[0]
    assert row["scanner_id"] == "test_scan"
    assert row["scanner_name"] == "Test Scan"
    assert row["execution_status"] == "success"
    assert row["stock_universe"] == "test_universe"
    assert row["matched_stocks"] == 1
    assert row["stocks_processed"] == 1

    # Verify results table
    conn = get_connection(db)
    res_rows = conn.execute("SELECT * FROM scanner_results WHERE execution_id=?", (report.execution_id,)).fetchall()
    assert len(res_rows) == 1
    assert res_rows[0]["symbol"] == "TCS.NS"
    assert res_rows[0]["signal_date"] == "2024-01-31"
    conn.close()
    em.close()


def test_context_manager(dm, db):
    with ExecutionManager(dm, db_path=db) as em:
        assert em.get_history() == []
    assert em._conn is None
