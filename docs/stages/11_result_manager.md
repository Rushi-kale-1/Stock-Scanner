# Stage 11 — Result Manager (CSV, Excel, Logs)

## Goal

Implement `core/result_manager.py` — the generic export layer that writes scanner results to CSV and Excel files with timestamped filenames, without knowing anything about specific screening strategies.

---

## Files to Create

```
core/
└── result_manager.py
```

---

## 11.1 — Design Principles

| Rule | Why |
|---|---|
| Timestamped filenames | Never overwrite a previous run's results |
| Extensible column schema | No hardcoded strategy-specific columns |
| Scanner-agnostic | Works for any scanner result dict |
| Separate directories | `results/csv/`, `results/excel/`, `results/logs/` |
| Error isolation | An export failure does not crash the execution engine |

---

## 11.2 — `core/result_manager.py`

```python
"""
core/result_manager.py
======================
Generic result export layer for the Indian Stock Screener.

Responsibilities
----------------
- Export scanner results to CSV files.
- Export scanner results to Excel files.
- Write structured execution logs.
- Use timestamped filenames — never overwrite previous exports.
- Accept any list of result dicts without hardcoded column names.
- Support multiple scanner results in a single Excel workbook (one sheet per scanner).

NOT responsible for
-------------------
- Database writes (handled by execution_manager.py).
- Rendering results to the terminal (handled by terminal_ui.py).
- Running or evaluating scanners.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import CSV_DIR, EXCEL_DIR, LOG_DIR, EXCEL_ENGINE

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def export_csv(
    results:        list[dict[str, Any]],
    scanner_id:     str,
    universe_name:  str = "",
) -> Path | None:
    """
    Export scanner results to a timestamped CSV file.

    Parameters
    ----------
    results      : List of result dicts. Each dict must have at least
                   "symbol" and "signal_date". Additional keys become columns.
    scanner_id   : Used as part of the filename.
    universe_name: Optional label appended to the filename.

    Returns
    -------
    Path of the written CSV file, or None if export failed or results empty.
    """
    if not results:
        logger.info("[%s] No results to export (CSV skipped).", scanner_id)
        return None

    path = _make_path(CSV_DIR, scanner_id, universe_name, "csv")
    flat = [_flatten_result(r) for r in results]

    try:
        CSV_DIR.mkdir(parents=True, exist_ok=True)
        fieldnames = _merged_fieldnames(flat)
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(flat)
        logger.info("[%s] CSV exported: %s", scanner_id, path)
        return path
    except Exception as exc:
        logger.error("[%s] CSV export failed: %s", scanner_id, exc)
        return None


def export_excel(
    results_by_scanner: dict[str, list[dict[str, Any]]],
    universe_name:      str = "",
    workbook_label:     str = "scanner_results",
) -> Path | None:
    """
    Export results for one or more scanners into a single Excel workbook.
    Each scanner gets its own worksheet.

    Parameters
    ----------
    results_by_scanner : dict mapping scanner_id -> list of result dicts.
    universe_name      : Optional label for the filename.
    workbook_label     : Prefix used in the filename.

    Returns
    -------
    Path of the written Excel file, or None if export failed.
    """
    non_empty = {sid: res for sid, res in results_by_scanner.items() if res}
    if not non_empty:
        logger.info("No results to export (Excel skipped).")
        return None

    path = _make_path(EXCEL_DIR, workbook_label, universe_name, "xlsx")

    try:
        EXCEL_DIR.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(path, engine=EXCEL_ENGINE) as writer:
            for scanner_id, results in non_empty.items():
                flat = [_flatten_result(r) for r in results]
                df = pd.DataFrame(flat, columns=_merged_fieldnames(flat))
                # Sheet names are limited to 31 characters in Excel.
                sheet_name = scanner_id[:31]
                df.to_excel(writer, sheet_name=sheet_name, index=False)
                _autofit_columns(writer, sheet_name, df)
        logger.info("Excel exported: %s", path)
        return path
    except Exception as exc:
        logger.error("Excel export failed: %s", exc)
        return None


def write_execution_log(
    report_dicts: list[dict[str, Any]],
    universe_name: str = "",
) -> Path | None:
    """
    Write a JSON-format execution log containing full execution details.

    Parameters
    ----------
    report_dicts  : List of ExecutionReport.to_history_record() dicts.
    universe_name : Label used in the filename.

    Returns
    -------
    Path of the written log file, or None on failure.
    """
    if not report_dicts:
        return None

    path = _make_path(LOG_DIR, "execution_log", universe_name, "json")

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report_dicts, indent=2, default=str),
            encoding="utf-8",
        )
        logger.info("Execution log written: %s", path)
        return path
    except Exception as exc:
        logger.error("Execution log write failed: %s", exc)
        return None


def export_all(
    execution_reports: list[Any],   # list[ExecutionReport]
    universe_name: str = "",
) -> dict[str, Path | None]:
    """
    Convenience function: export CSV per scanner, one combined Excel workbook,
    and a JSON execution log — all from a list of ExecutionReport objects.

    Parameters
    ----------
    execution_reports : list of ExecutionReport (from scanner_runner.py).
    universe_name     : Label for filenames.

    Returns
    -------
    dict with keys: "csv_files" (list), "excel", "log"
    """
    csv_paths: list[Path] = []
    results_by_scanner: dict[str, list[dict]] = {}
    history_records: list[dict] = []

    for report in execution_reports:
        if report.results:
            csv_path = export_csv(report.results, report.scanner_id, universe_name)
            if csv_path:
                csv_paths.append(csv_path)
            results_by_scanner[report.scanner_id] = report.results

        if hasattr(report, "to_history_record"):
            history_records.append(report.to_history_record(universe=universe_name))

    excel_path = export_excel(results_by_scanner, universe_name=universe_name)
    log_path   = write_execution_log(history_records, universe_name=universe_name)

    return {
        "csv_files": csv_paths,
        "excel":     excel_path,
        "log":       log_path,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _make_path(directory: Path, prefix: str, label: str, extension: str) -> Path:
    """Build a timestamped file path."""
    ts    = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    label = label.replace(" ", "_").replace("/", "-") if label else ""
    name  = f"{prefix}_{label}_{ts}.{extension}" if label else f"{prefix}_{ts}.{extension}"
    return directory / name


def _flatten_result(result: dict[str, Any]) -> dict[str, Any]:
    """
    Flatten a scanner result dict for tabular export.

    The "metrics" sub-dict is flattened into the top level with
    "metric_" prefix to avoid column name collisions.
    """
    flat: dict[str, Any] = {}

    # Priority columns first
    for key in ("symbol", "signal_date", "notes"):
        if key in result:
            flat[key] = result[key]

    # Flatten metrics
    metrics = result.get("metrics", {}) or {}
    if isinstance(metrics, str):
        # Already JSON-serialized (from DB retrieval)
        try:
            metrics = json.loads(metrics)
        except (json.JSONDecodeError, TypeError):
            metrics = {}

    for k, v in metrics.items():
        flat[f"metric_{k}"] = v

    # Any remaining keys
    for key, val in result.items():
        if key not in ("symbol", "signal_date", "notes", "metrics") and key not in flat:
            flat[key] = val

    return flat


def _merged_fieldnames(flat_records: list[dict[str, Any]]) -> list[str]:
    """Return a stable ordered list of all column names across all records."""
    seen: dict[str, int] = {}
    for rec in flat_records:
        for k in rec.keys():
            if k not in seen:
                seen[k] = len(seen)
    return sorted(seen.keys(), key=lambda k: seen[k])


def _autofit_columns(writer: pd.ExcelWriter, sheet_name: str, df: pd.DataFrame) -> None:
    """Approximate column width auto-fit for openpyxl."""
    try:
        ws = writer.sheets[sheet_name]
        for col_idx, col_name in enumerate(df.columns, 1):
            max_len = max(
                len(str(col_name)),
                df[col_name].astype(str).str.len().max() if not df.empty else 0,
            )
            ws.column_dimensions[
                ws.cell(row=1, column=col_idx).column_letter
            ].width = min(max_len + 2, 50)
    except Exception:
        pass   # Auto-fit is cosmetic; never fail an export over it.
```

---

## 11.3 — Tests — `tests/test_result_manager.py`

```python
"""Unit tests for core/result_manager.py"""
import csv
import json
import pytest
from pathlib import Path
from unittest.mock import patch

from core.result_manager import (
    export_csv, export_excel, write_execution_log, export_all,
    _flatten_result, _merged_fieldnames,
)


# --- Fixtures ---

SAMPLE_RESULTS = [
    {
        "symbol":      "RELIANCE.NS",
        "signal_date": "2024-01-15",
        "notes":       "Matched condition A",
        "metrics":     {"rsi": 72.5, "volume_ratio": 2.1},
    },
    {
        "symbol":      "TCS.NS",
        "signal_date": "2024-01-15",
        "notes":       "",
        "metrics":     {"rsi": 68.0, "volume_ratio": 1.8},
    },
]


@pytest.fixture(autouse=True)
def redirect_dirs(tmp_path, monkeypatch):
    """Redirect all output directories to temp paths for each test."""
    import core.result_manager as rm
    monkeypatch.setattr(rm, "CSV_DIR",   tmp_path / "csv")
    monkeypatch.setattr(rm, "EXCEL_DIR", tmp_path / "excel")
    monkeypatch.setattr(rm, "LOG_DIR",   tmp_path / "logs")
    return tmp_path


# --- _flatten_result ---

def test_flatten_result_basic():
    flat = _flatten_result(SAMPLE_RESULTS[0])
    assert flat["symbol"] == "RELIANCE.NS"
    assert flat["metric_rsi"] == 72.5
    assert flat["metric_volume_ratio"] == 2.1
    assert "notes" in flat

def test_flatten_result_empty_metrics():
    flat = _flatten_result({"symbol": "X.NS", "signal_date": "2024-01-01"})
    assert "symbol" in flat
    assert "signal_date" in flat

def test_flatten_result_json_metrics_string():
    """Metrics stored as JSON string (from DB retrieval) should be parsed."""
    r = {"symbol": "X.NS", "signal_date": "2024-01-01",
         "metrics": '{"pe": 15.0}'}
    flat = _flatten_result(r)
    assert flat.get("metric_pe") == 15.0


# --- _merged_fieldnames ---

def test_merged_fieldnames_stable():
    records = [{"a": 1, "b": 2}, {"a": 1, "c": 3}]
    names = _merged_fieldnames(records)
    assert set(names) == {"a", "b", "c"}
    # First seen order is preserved
    assert names.index("a") < names.index("b")


# --- export_csv ---

def test_export_csv_creates_file():
    path = export_csv(SAMPLE_RESULTS, "test_scanner", "nifty50")
    assert path is not None
    assert path.exists()
    assert path.suffix == ".csv"

def test_export_csv_content(redirect_dirs):
    path = export_csv(SAMPLE_RESULTS, "test_scanner")
    rows = list(csv.DictReader(open(path)))
    assert len(rows) == 2
    symbols = [r["symbol"] for r in rows]
    assert "RELIANCE.NS" in symbols
    assert "TCS.NS" in symbols
    assert "metric_rsi" in rows[0]

def test_export_csv_empty_results():
    path = export_csv([], "test_scanner")
    assert path is None

def test_export_csv_no_overwrite():
    path1 = export_csv(SAMPLE_RESULTS, "scanner_a")
    path2 = export_csv(SAMPLE_RESULTS, "scanner_a")
    assert path1 != path2   # different timestamps


# --- export_excel ---

def test_export_excel_creates_file():
    path = export_excel({"scanner_a": SAMPLE_RESULTS}, universe_name="nifty500")
    assert path is not None
    assert path.exists()
    assert path.suffix == ".xlsx"

def test_export_excel_multiple_sheets():
    import openpyxl
    path = export_excel({
        "scanner_a": SAMPLE_RESULTS,
        "scanner_b": [SAMPLE_RESULTS[0]],
    })
    wb = openpyxl.load_workbook(path)
    assert "scanner_a" in wb.sheetnames
    assert "scanner_b" in wb.sheetnames

def test_export_excel_empty():
    path = export_excel({})
    assert path is None

def test_export_excel_all_empty_results():
    path = export_excel({"scanner_a": [], "scanner_b": []})
    assert path is None


# --- write_execution_log ---

def test_write_execution_log():
    records = [{"execution_id": "abc", "scanner_id": "s1", "execution_status": "success"}]
    path = write_execution_log(records, universe_name="nifty50")
    assert path is not None
    assert path.exists()
    data = json.loads(path.read_text())
    assert data[0]["scanner_id"] == "s1"

def test_write_execution_log_empty():
    path = write_execution_log([])
    assert path is None


# --- export_all ---

class _FakeReport:
    def __init__(self, scanner_id, results):
        self.scanner_id    = scanner_id
        self.scanner_name  = scanner_id
        self.results       = results
        self.execution_status = "success"
        self.matched_stocks   = len(results)
        self.stocks_processed = len(results)
        self.execution_duration = 0.5
        self.execution_id  = "fake-id"

    def to_history_record(self, universe=""):
        return {"execution_id": self.execution_id, "scanner_id": self.scanner_id,
                "scanner_name": self.scanner_name, "stock_universe": universe,
                "execution_status": self.execution_status,
                "stocks_processed": self.stocks_processed,
                "matched_stocks": self.matched_stocks,
                "execution_duration": self.execution_duration,
                "execution_timestamp": "2024-01-15T10:00:00+00:00"}


def test_export_all(redirect_dirs):
    reports = [
        _FakeReport("scanner_a", SAMPLE_RESULTS),
        _FakeReport("scanner_b", []),
    ]
    out = export_all(reports, universe_name="nifty500")
    assert len(out["csv_files"]) == 1   # only scanner_a has results
    assert out["excel"] is not None
    assert out["log"] is not None
```

---

## Acceptance Tests for Stage 11

- [ ] `python3 -m pytest tests/test_result_manager.py -v` — all tests pass.
- [ ] Running a scanner with results creates a timestamped CSV in `results/csv/`.
- [ ] Running a scanner with results creates a timestamped `.xlsx` in `results/excel/`.
- [ ] Running the same scanner twice creates two distinct files (not an overwrite).
- [ ] An export failure (e.g. permission error) does not crash the application.
- [ ] Excel workbook has one sheet per scanner when multiple scanners ran.

---

## Stage Checklist

- [ ] `core/result_manager.py` created
- [ ] `export_csv()` creates timestamped CSV with flattened metrics columns
- [ ] `export_excel()` creates multi-sheet workbook
- [ ] `write_execution_log()` creates JSON log
- [ ] `export_all()` convenience wrapper works
- [ ] `tests/test_result_manager.py` created and passing

➡️ **Next: `12_testing.md`**
