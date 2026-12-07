"""
tests/exporters/test_excel_exporter.py
Unit tests for ExcelExporter.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import openpyxl
import pytest

from core.exporters.excel_exporter import ExcelExporter


def test_excel_exporter_structure(tmp_path):
    exporter = ExcelExporter(output_dir=tmp_path)
    sample_results = [
        {"symbol": "RELIANCE.NS", "metrics": {"val_a": 450.0, "val_b": 475.0, "pct_diff": 5.56}},
        {"symbol": "TCS.NS", "metrics": {"val_a": 3200.0, "val_b": 3300.0, "pct_diff": 3.12}},
        {"symbol": "INFY.NS", "metrics": {"val_a": 1450.0, "val_b": 1500.0, "pct_diff": 3.45}},
        {"symbol": "HDFCBANK.NS", "metrics": {"val_a": 1600.0, "val_b": 1680.0, "pct_diff": 5.00}},
    ]

    t = datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
    p = exporter.export(sample_results, "Date Range Comparison", export_time=t)

    assert p is not None
    assert p.exists()
    assert p.name == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.xlsx"

    wb = openpyxl.load_workbook(p)
    assert "Sector Analysis & Details" in wb.sheetnames
    assert "Stock Details" in wb.sheetnames
    assert "_ChartData" in wb.sheetnames

    # Primary sheet has one simple descending sector chart.
    ws_main = wb["Sector Analysis & Details"]
    assert len(ws_main._charts) == 1
    assert ws_main._charts[0].type == "bar"

    ws_data = wb["_ChartData"]
    sector_counts = [ws_data.cell(row=row, column=2).value for row in range(2, ws_data.max_row + 1)]
    assert sector_counts == sorted(sector_counts, reverse=True)

    # Secondary sheet has frozen row 1 and filters
    ws_details = wb["Stock Details"]
    assert ws_details.freeze_panes == "A2"
    assert ws_details.auto_filter.ref is not None


def test_excel_exporter_chart_metric_selection(tmp_path):
    exporter = ExcelExporter(output_dir=tmp_path)
    sample_results = [
        {"symbol": "TCS.NS", "metrics": {"rsi": 72.5, "pe": 28.0}},
        {"symbol": "INFY.NS", "metrics": {"rsi": 65.0, "pe": 24.5}},
    ]

    # Explicit user metric 'pe'
    p = exporter.export(sample_results, "RSI Scanner", chart_metric="pe")
    assert p is not None
    wb = openpyxl.load_workbook(p)
    ws_main = wb["Sector Analysis & Details"]
    assert len(ws_main._charts) == 1
    assert ws_main._charts[0].type == "bar"
    assert ws_main._charts[0].x_axis.title.text.rich.paragraphs[0].r[0].t == "Qualifying Stocks"


def test_excel_exporter_empty_results(tmp_path):
    exporter = ExcelExporter(output_dir=tmp_path)
    p = exporter.export([], "Empty Scanner")
    assert p is None
