"""
tests/exporters/test_export_manager.py
Unit tests for ExportManager.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import pytest

from core.exporters.export_manager import ExportManager
from core.scanner_interface import ScannerResult
from core.scanner_runner import ExecutionReport


def test_export_manager_with_execution_report(tmp_path):
    mgr = ExportManager(excel_dir=tmp_path / "excel", csv_dir=tmp_path / "csv")

    report = ExecutionReport(
        execution_id="test_exec_001",
        scanner_id="date_range_comparison",
        scanner_name="Date Range Comparison",
        execution_status="success",
        stocks_processed=10,
        matched_stocks=2,
        results=[
            {"symbol": "RELIANCE.NS", "signal_date": "2026-11-14", "metrics": {"val_a": 450, "val_b": 475, "pct_diff": 5.56}},
            {"symbol": "TCS.NS", "signal_date": "2026-11-14", "metrics": {"val_a": 3200, "val_b": 3300, "pct_diff": 3.12}},
        ],
    )

    t = datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
    out = mgr.export_both(report, export_time=t)

    assert out["excel"] is not None
    assert out["excel"].exists()
    assert out["excel"].name == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.xlsx"

    assert out["csv"] is not None
    assert out["csv"].exists()
    assert out["csv"].name == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.csv"


def test_export_manager_metric_detection():
    mgr = ExportManager()
    sample = [
        {"symbol": "TCS.NS", "metrics": {"rsi": 72.5, "pct_diff": 5.2, "volume_ratio": 2.1}},
    ]

    metrics = mgr.get_available_chart_metrics(sample)
    assert "rsi" in metrics
    assert "pct_diff" in metrics
    assert "volume_ratio" in metrics

    # Default detection prefers pct_diff
    default_metric = mgr.detect_default_chart_metric(sample)
    assert default_metric == "pct_diff"


def test_export_manager_with_scanner_results(tmp_path):
    mgr = ExportManager(excel_dir=tmp_path, csv_dir=tmp_path)
    sr_list = [
        ScannerResult(symbol="INFY.NS", signal_date="2026-11-14", metrics={"pct_diff": 3.45}),
    ]

    p_excel = mgr.export_excel(sr_list, "My Scanner")
    assert p_excel is not None
    assert p_excel.exists()

    p_csv = mgr.export_csv(sr_list, "My Scanner")
    assert p_csv is not None
    assert p_csv.exists()

    p_fyers = mgr.export_fyers_csv(sr_list, "My Scanner")
    assert p_fyers is not None
    assert p_fyers.read_text(encoding="utf-8") == "NSE:INFY-EQ\n"


def test_export_manager_empty(tmp_path):
    mgr = ExportManager(excel_dir=tmp_path, csv_dir=tmp_path)
    assert mgr.export_excel([], "Empty") is None
    assert mgr.export_csv([], "Empty") is None
    out = mgr.export_both([], "Empty")
    assert out["excel"] is None
    assert out["csv"] is None


def test_delete_all_exports_removes_csv_excel_and_log_files(tmp_path):
    csv_dir = tmp_path / "csv"
    excel_dir = tmp_path / "excel"
    csv_dir.mkdir()
    excel_dir.mkdir()
    (csv_dir / "results.csv").write_text("symbol\nRELIANCE.NS\n", encoding="utf-8")
    (excel_dir / "results.xlsx").write_bytes(b"xlsx")
    (excel_dir / "legacy.xls").write_bytes(b"xls")
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "app.log").write_text("remove", encoding="utf-8")
    keep_file = tmp_path / "database" / "stock_data.db"
    keep_file.parent.mkdir()
    keep_file.write_text("keep", encoding="utf-8")

    deleted = ExportManager(
        excel_dir=excel_dir, csv_dir=csv_dir, log_dir=log_dir,
    ).delete_all_exports()

    assert deleted == {"csv": 1, "excel": 2, "log": 1}
    assert not (csv_dir / "results.csv").exists()
    assert not (excel_dir / "results.xlsx").exists()
    assert not (excel_dir / "legacy.xls").exists()
    assert not (log_dir / "app.log").exists()
    assert keep_file.exists()
