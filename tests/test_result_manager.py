"""Unit tests for core/result_manager.py"""
import csv
import json
import pytest
from pathlib import Path
from unittest.mock import patch

from core.result_manager import (
    export_csv, export_excel, write_execution_log, export_all,
    _flatten_result, _merged_fieldnames, _make_path,
)
from core.scanner_interface import ScannerResult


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

def test_flatten_result_malformed_json_metrics():
    r = {"symbol": "X.NS", "signal_date": "2024-01-01", "metrics": "{invalid json"}
    flat = _flatten_result(r)
    assert flat["symbol"] == "X.NS"

def test_flatten_result_scanner_result_object():
    sr = ScannerResult(symbol="INFY.NS", signal_date="2024-01-15", metrics={"rsi": 55.0}, notes="test")
    flat = _flatten_result(sr)
    assert flat["symbol"] == "INFY.NS"
    assert flat["metric_rsi"] == 55.0
    assert flat["notes"] == "test"


# --- _merged_fieldnames ---

def test_merged_fieldnames_stable():
    records = [{"a": 1, "b": 2}, {"a": 1, "c": 3}]
    names = _merged_fieldnames(records)
    assert set(names) == {"a", "b", "c"}
    # First seen order is preserved
    assert names.index("a") < names.index("b")


# --- _make_path ---

def test_make_path_sanitizes_label(tmp_path):
    p = _make_path(tmp_path, "prefix", "hello world / test", "csv")
    assert "hello_world_-_test" in p.name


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

def test_export_csv_handles_exception(monkeypatch):
    import core.result_manager as rm
    def raise_err(*args, **kwargs):
        raise PermissionError("Access denied")
    monkeypatch.setattr("builtins.open", raise_err)
    path = export_csv(SAMPLE_RESULTS, "scanner_a")
    assert path is None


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

def test_export_excel_long_sheet_name():
    import openpyxl
    long_name = "very_long_scanner_name_exceeding_thirty_one_chars"
    path = export_excel({long_name: SAMPLE_RESULTS})
    wb = openpyxl.load_workbook(path)
    assert long_name[:31] in wb.sheetnames

def test_export_excel_empty():
    path = export_excel({})
    assert path is None

def test_export_excel_all_empty_results():
    path = export_excel({"scanner_a": [], "scanner_b": []})
    assert path is None

def test_export_excel_handles_exception(monkeypatch):
    import pandas as pd
    def raise_err(*args, **kwargs):
        raise RuntimeError("Excel writer failed")
    monkeypatch.setattr(pd, "ExcelWriter", raise_err)
    path = export_excel({"scanner_a": SAMPLE_RESULTS})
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

def test_write_execution_log_handles_exception(monkeypatch):
    def raise_err(*args, **kwargs):
        raise OSError("Disk full")
    monkeypatch.setattr(Path, "write_text", raise_err)
    path = write_execution_log([{"test": 1}])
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
