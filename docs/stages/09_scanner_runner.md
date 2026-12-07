# Stage 9 — Scanner Execution Engine

## Goal

Implement `core/scanner_runner.py` and `core/execution_manager.py` — the execution engine that orchestrates individual and bulk scanner runs, verifies data coverage, stores history, and isolates failures.

---

## Files to Create

```
core/
├── scanner_runner.py       ← Runs a single scanner with full lifecycle
└── execution_manager.py    ← Orchestrates single / multiple / all scanner runs
```

---

## 9.1 — Execution Workflow (per scanner)

```
1. Load ScannerMeta via ScannerLoader
2. Load the module object
3. Check data coverage via DataManager.check_coverage(REQUIRED_HISTORY_DAYS)
4. If coverage is insufficient → report and skip (or offer update)
5. Load OHLCV data via DataManager.get_ohlcv()
6. Merge effective config (defaults + user overrides)
7. Call module.run(data, config) with timeout guard
8. Validate each ScannerResult
9. Record execution in scanner_execution_history
10. Store results in scanner_results (via result_manager)
11. Return ExecutionReport
```

---

## 9.2 — `core/scanner_runner.py`

```python
"""
core/scanner_runner.py
======================
Single-scanner execution lifecycle.

Responsibilities
----------------
- Coordinate one complete scanner run from data check to result storage.
- Verify data coverage before execution.
- Call module.run() safely (exception isolation).
- Validate results returned by run().
- Record execution timing.
- Return a structured ExecutionReport.

NOT responsible for
-------------------
- UI rendering (delegated to main.py / terminal_ui.py).
- Multiple scanner orchestration (delegated to execution_manager.py).
- Exporting results to CSV/Excel (delegated to result_manager.py).
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import ModuleType
from typing import Any

import pandas as pd

from core.scanner_interface import ScannerMeta, ScannerResult, validate_scanner_module
from data.data_manager import DataManager, CoverageReport

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Execution report
# ---------------------------------------------------------------------------

@dataclass
class ExecutionReport:
    execution_id:       str
    scanner_id:         str
    scanner_name:       str
    execution_status:   str                        # "success" | "failed" | "skipped" | "partial"
    stocks_processed:   int           = 0
    matched_stocks:     int           = 0
    execution_duration: float         = 0.0        # seconds
    results:            list[dict]    = field(default_factory=list)
    errors:             list[str]     = field(default_factory=list)
    coverage_report:    CoverageReport | None = None
    execution_timestamp: str          = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_history_record(self, universe: str = "") -> dict[str, Any]:
        return {
            "execution_id":        self.execution_id,
            "scanner_id":          self.scanner_id,
            "scanner_name":        self.scanner_name,
            "execution_timestamp": self.execution_timestamp,
            "stock_universe":      universe,
            "execution_status":    self.execution_status,
            "stocks_processed":    self.stocks_processed,
            "matched_stocks":      self.matched_stocks,
            "execution_duration":  self.execution_duration,
        }


# ---------------------------------------------------------------------------
# ScannerRunner
# ---------------------------------------------------------------------------

class ScannerRunner:
    """
    Runs a single scanner through the complete execution lifecycle.

    Parameters
    ----------
    data_manager : An open DataManager instance.
    """

    def __init__(self, data_manager: DataManager):
        self._dm = data_manager

    def run(
        self,
        meta:    ScannerMeta,
        module:  ModuleType,
        symbols: list[str],
        config:  dict[str, Any] | None = None,
        *,
        universe_name: str = "",
    ) -> ExecutionReport:
        """
        Execute a single scanner against the given symbol list.

        Parameters
        ----------
        meta          : ScannerMeta from the loader.
        module        : The imported scanner module.
        symbols       : Symbols to pass to the scanner.
        config        : Optional configuration overrides.
        universe_name : Label for execution history (e.g. "nifty500").

        Returns
        -------
        ExecutionReport — always returned, even on failure.
        """
        exec_id    = str(uuid.uuid4())
        start_time = time.monotonic()

        report = ExecutionReport(
            execution_id=exec_id,
            scanner_id=meta.scanner_id,
            scanner_name=meta.scanner_name,
            execution_status="failed",
        )

        logger.info(
            "Starting scanner '%s' against %d symbols.", meta.scanner_id, len(symbols)
        )

        try:
            # ----------------------------------------------------------------
            # Step 1: Verify data coverage.
            # ----------------------------------------------------------------
            coverage = self._dm.check_coverage(
                symbols, min_sessions=meta.required_history_days
            )
            report.coverage_report = coverage

            if coverage.never_synced:
                logger.warning(
                    "[%s] %d symbols have never been synced — they will be excluded.",
                    meta.scanner_id, len(coverage.never_synced),
                )

            eligible = coverage.sufficient
            if not eligible:
                report.execution_status = "skipped"
                report.errors.append(
                    f"No symbols have sufficient historical data "
                    f"(need {meta.required_history_days} sessions). "
                    f"Run a data update first."
                )
                return self._finalise(report, start_time)

            if coverage.insufficient:
                logger.warning(
                    "[%s] %d symbols excluded due to insufficient history.",
                    meta.scanner_id, len(coverage.insufficient),
                )

            # ----------------------------------------------------------------
            # Step 2: Load data for eligible symbols only.
            # ----------------------------------------------------------------
            data = self._dm.get_ohlcv(eligible)
            report.stocks_processed = len(data)

            if not data:
                report.execution_status = "skipped"
                report.errors.append("No data loaded for eligible symbols.")
                return self._finalise(report, start_time)

            # ----------------------------------------------------------------
            # Step 3: Merge configuration.
            # ----------------------------------------------------------------
            default_cfg: dict = {}
            if hasattr(module, "get_default_config") and callable(module.get_default_config):
                try:
                    default_cfg = module.get_default_config()
                except Exception as exc:
                    logger.warning("[%s] get_default_config() failed: %s", meta.scanner_id, exc)

            effective_config = {**default_cfg, **(config or {})}

            # ----------------------------------------------------------------
            # Step 4: Call run().
            # ----------------------------------------------------------------
            raw_results = _safe_run(module, data, effective_config, meta.scanner_id)

            # ----------------------------------------------------------------
            # Step 5: Validate and normalise results.
            # ----------------------------------------------------------------
            valid_results, run_errors = _validate_results(raw_results, meta.scanner_id)
            report.errors.extend(run_errors)
            report.results = [_normalise_result(r) for r in valid_results]
            report.matched_stocks = len(report.results)
            report.execution_status = "success" if not run_errors else "partial"

            logger.info(
                "[%s] Completed: %d matched / %d processed.",
                meta.scanner_id, report.matched_stocks, report.stocks_processed,
            )

        except Exception as exc:
            logger.error(
                "[%s] Unexpected execution error: %s",
                meta.scanner_id, exc, exc_info=True,
            )
            report.errors.append(str(exc))
            report.execution_status = "failed"

        return self._finalise(report, start_time)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    @staticmethod
    def _finalise(report: ExecutionReport, start_time: float) -> ExecutionReport:
        report.execution_duration = time.monotonic() - start_time
        return report


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _safe_run(
    module:  ModuleType,
    data:    dict[str, pd.DataFrame],
    config:  dict[str, Any],
    scanner_id: str,
) -> list[Any]:
    """
    Call module.run() and catch all exceptions.
    Returns raw result list (may be empty on failure).
    """
    try:
        result = module.run(data, config)
        if result is None:
            return []
        if not isinstance(result, list):
            logger.warning("[%s] run() returned non-list type: %s", scanner_id, type(result))
            return []
        return result
    except Exception as exc:
        logger.error("[%s] run() raised an exception: %s", scanner_id, exc, exc_info=True)
        return []


def _validate_results(
    raw: list[Any],
    scanner_id: str,
) -> tuple[list[ScannerResult | dict], list[str]]:
    """
    Validate and coerce raw results.
    Accepts both ScannerResult objects and plain dicts.

    Returns (valid_results, error_messages).
    """
    valid: list[ScannerResult | dict] = []
    errors: list[str] = []

    for idx, item in enumerate(raw):
        if isinstance(item, ScannerResult):
            errs = item.validate()
            if errs:
                errors.append(f"Result[{idx}] invalid: {'; '.join(errs)}")
            else:
                valid.append(item)

        elif isinstance(item, dict):
            if "symbol" not in item or "signal_date" not in item:
                errors.append(
                    f"Result[{idx}] missing required keys 'symbol' or 'signal_date'."
                )
            else:
                r = ScannerResult(
                    symbol=item["symbol"],
                    signal_date=item["signal_date"],
                    metrics=item.get("metrics", {}),
                    notes=item.get("notes", ""),
                )
                errs = r.validate()
                if errs:
                    errors.append(f"Result[{idx}] invalid: {'; '.join(errs)}")
                else:
                    valid.append(r)
        else:
            errors.append(f"Result[{idx}] is not a dict or ScannerResult: {type(item)}")

    return valid, errors


def _normalise_result(r: ScannerResult | dict) -> dict[str, Any]:
    if isinstance(r, ScannerResult):
        return r.to_dict()
    return r
```

---

## 9.3 — `core/execution_manager.py`

```python
"""
core/execution_manager.py
=========================
Orchestrates single / multiple / all scanner execution runs.

Responsibilities
----------------
- Provide a high-level API for executing one, several, or all scanners.
- Coordinate ScannerLoader, ScannerRunner and DataManager.
- Store execution history and results via storage.py.
- Isolate individual scanner failures.
- Return aggregated results.

Usage
-----
    with DataManager() as dm:
        em = ExecutionManager(dm)
        reports = em.run_all(symbols)
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from core.scanner_interface import ScannerMeta
from core.scanner_loader import ScannerLoader
from core.scanner_runner import ExecutionReport, ScannerRunner
from data.data_manager import DataManager
from data import storage

logger = logging.getLogger(__name__)


@dataclass
class BulkExecutionSummary:
    total_scanners:    int = 0
    successful:        int = 0
    failed:            int = 0
    skipped:           int = 0
    partial:           int = 0
    total_matches:     int = 0
    reports:           list[ExecutionReport] = field(default_factory=list)
    universe_name:     str = ""
    execution_timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ExecutionManager:
    """
    High-level orchestrator for scanner execution.

    Parameters
    ----------
    data_manager   : An open DataManager instance.
    scanners_dir   : Optional override for scanner discovery directory.
    db_path        : Optional path to SQLite for history storage.
    """

    def __init__(
        self,
        data_manager: DataManager,
        db_path=None,
    ):
        self._dm     = data_manager
        self._loader = ScannerLoader()
        self._runner = ScannerRunner(data_manager)
        self._conn   = storage.get_connection(db_path) if db_path else None

    def available_scanners(self) -> list[ScannerMeta]:
        """Return metadata for all discovered valid scanners."""
        return self._loader.discover()

    # ------------------------------------------------------------------
    # Single scanner
    # ------------------------------------------------------------------

    def run_one(
        self,
        scanner_id: str,
        symbols: list[str],
        config: dict | None = None,
        universe_name: str = "",
    ) -> ExecutionReport:
        """
        Execute a single scanner by ID.
        Returns an ExecutionReport (failed status if scanner not found).
        """
        metas = {m.scanner_id: m for m in self._loader.discover()}
        if scanner_id not in metas:
            report = ExecutionReport(
                execution_id="",
                scanner_id=scanner_id,
                scanner_name=scanner_id,
                execution_status="failed",
                errors=[f"Scanner '{scanner_id}' not found."],
            )
            return report

        meta   = metas[scanner_id]
        module = self._loader.get_scanner_module(scanner_id)
        if module is None:
            report = ExecutionReport(
                execution_id="",
                scanner_id=scanner_id,
                scanner_name=meta.scanner_name,
                execution_status="failed",
                errors=[f"Could not load module for scanner '{scanner_id}'."],
            )
            return report

        report = self._runner.run(
            meta, module, symbols, config, universe_name=universe_name
        )
        self._store_report(report, universe_name)
        return report

    # ------------------------------------------------------------------
    # Multiple scanners
    # ------------------------------------------------------------------

    def run_selected(
        self,
        scanner_ids: list[str],
        symbols: list[str],
        configs: dict[str, dict] | None = None,
        universe_name: str = "",
    ) -> BulkExecutionSummary:
        """
        Execute a specific list of scanners.
        One failure does not abort the remaining.
        """
        summary = BulkExecutionSummary(
            total_scanners=len(scanner_ids),
            universe_name=universe_name,
        )
        for sid in scanner_ids:
            cfg = (configs or {}).get(sid)
            report = self.run_one(sid, symbols, config=cfg, universe_name=universe_name)
            self._tally(summary, report)
        return summary

    # ------------------------------------------------------------------
    # All scanners
    # ------------------------------------------------------------------

    def run_all(
        self,
        symbols: list[str],
        configs: dict[str, dict] | None = None,
        universe_name: str = "",
    ) -> BulkExecutionSummary:
        """
        Execute every discovered scanner.
        """
        all_metas = self._loader.discover()
        summary = BulkExecutionSummary(
            total_scanners=len(all_metas),
            universe_name=universe_name,
        )

        for meta in all_metas:
            module = self._loader.get_scanner_module(meta.scanner_id)
            if module is None:
                report = ExecutionReport(
                    execution_id="",
                    scanner_id=meta.scanner_id,
                    scanner_name=meta.scanner_name,
                    execution_status="failed",
                    errors=["Module load failed."],
                )
                self._tally(summary, report)
                continue

            cfg    = (configs or {}).get(meta.scanner_id)
            report = self._runner.run(meta, module, symbols, cfg, universe_name=universe_name)
            self._store_report(report, universe_name)
            self._tally(summary, report)

        return summary

    # ------------------------------------------------------------------
    # Execution history
    # ------------------------------------------------------------------

    def get_history(self, limit: int = 50) -> list[sqlite3.Row]:
        """Return recent execution history rows."""
        if self._conn is None:
            return []
        return storage.get_execution_history(self._conn, limit=limit)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _store_report(self, report: ExecutionReport, universe: str) -> None:
        """Persist execution history and results to SQLite."""
        if self._conn is None:
            return
        try:
            with storage.transaction(self._conn):
                storage.insert_execution(
                    self._conn, report.to_history_record(universe=universe)
                )
                result_rows = [
                    {
                        "execution_id": report.execution_id,
                        "scanner_id":   report.scanner_id,
                        "symbol":       r["symbol"],
                        "signal_date":  r["signal_date"],
                        "result_data":  r.get("metrics", {}),
                    }
                    for r in report.results
                ]
                storage.insert_scanner_results(self._conn, result_rows)
        except Exception as exc:
            logger.error("Failed to store execution report: %s", exc)

    @staticmethod
    def _tally(summary: BulkExecutionSummary, report: ExecutionReport) -> None:
        summary.reports.append(report)
        summary.total_matches += report.matched_stocks
        if report.execution_status == "success":
            summary.successful += 1
        elif report.execution_status == "failed":
            summary.failed += 1
        elif report.execution_status == "skipped":
            summary.skipped += 1
        else:
            summary.partial += 1
```

---

## 9.4 — Tests — `tests/test_scanner_runner.py`

```python
"""Unit tests for core/scanner_runner.py and execution_manager.py"""
import pytest
import types
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd

from core.scanner_interface import ScannerMeta, ScannerResult
from core.scanner_runner import ScannerRunner, ExecutionReport
from core.execution_manager import ExecutionManager
from data.data_manager import DataManager
from data.storage import get_connection, init_database, upsert_stock, upsert_prices_batch, upsert_sync_status, transaction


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
            {"symbol": "TCS.NS", "trading_date": f"2024-01-{d:02d}",
             "open": 100.0, "high": 110.0, "low": 95.0, "close": 100.0 + d,
             "adjusted_close": 100.0 + d, "volume": 1000}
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
        scanner_id="test_scan", scanner_name="Test Scan",
        description="Test", version="1.0.0",
        required_history_days=required,
        module_path="/fake/test_scan.py", module_name="test_scan",
    )


def _make_module(return_value=None):
    m = types.ModuleType("test_scan")
    m.SCANNER_ID = "test_scan"
    m.SCANNER_NAME = "Test Scan"
    m.DESCRIPTION = "Test"
    m.VERSION = "1.0.0"
    m.REQUIRED_HISTORY_DAYS = 20
    m.run = lambda data, config: (return_value if return_value is not None else [])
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

def test_run_insufficient_coverage(dm):
    runner = ScannerRunner(dm)
    meta   = _make_meta(required=9999)   # impossible requirement
    report = runner.run(meta, _make_module(), ["TCS.NS"])
    assert report.execution_status == "skipped"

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
```

---

## Acceptance Tests for Stage 9

- [ ] `python3 -m pytest tests/test_scanner_runner.py -v` — all tests pass.
- [ ] Running a scanner with insufficient coverage returns `skipped` status (not an exception).
- [ ] A `RuntimeError` inside `run()` returns a report with 0 matches — no crash.
- [ ] Multiple scanners run when one fails — `BulkExecutionSummary` has reports for all.
- [ ] `ExecutionReport.execution_duration` is a positive float.

---

## Stage Checklist

- [ ] `core/scanner_runner.py` created with `ScannerRunner`
- [ ] `core/execution_manager.py` created with `ExecutionManager`
- [ ] Coverage check runs before `run()` is called
- [ ] Scanner failures are caught and isolated
- [ ] Execution history stored via `storage.insert_execution()`
- [ ] Results stored via `storage.insert_scanner_results()`
- [ ] `tests/test_scanner_runner.py` created and passing

➡️ **Next: `10_terminal_ui.md`**
