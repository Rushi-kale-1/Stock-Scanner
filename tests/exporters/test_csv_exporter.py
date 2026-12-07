"""
tests/exporters/test_csv_exporter.py
Unit tests for structured CSV exporter.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from core.exporters.csv_exporter import (
    CsvExporter,
    FyersCsvExporter,
    generate_export_filename,
    sanitize_scanner_name,
    to_fyers_symbol,
)


def test_sanitize_scanner_name():
    assert sanitize_scanner_name("Date Range Comparison") == "DATE_RANGE_COMPARISON"
    assert sanitize_scanner_name("scanner_date_range_comparison.py") == "SCANNER_DATE_RANGE_COMPARISON_PY"
    assert sanitize_scanner_name("RSI / MACD & Volume!!") == "RSI_MACD_VOLUME"
    assert sanitize_scanner_name("") == "SCANNER"


def test_generate_export_filename_format(tmp_path):
    t = datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
    fname, path = generate_export_filename("Date Range Comparison", "csv", base_dir=tmp_path, export_time=t)

    assert fname == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.csv"
    assert path == tmp_path / "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.csv"


def test_generate_export_filename_no_overwrite(tmp_path):
    t = datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
    fname1, path1 = generate_export_filename("Test Scanner", "xlsx", base_dir=tmp_path, export_time=t)
    path1.touch()

    # Second invocation with same timestamp must not overwrite
    fname2, path2 = generate_export_filename("Test Scanner", "xlsx", base_dir=tmp_path, export_time=t)
    assert fname2 == "2026-11-14_17-30-45_IST_TEST_SCANNER_1.xlsx"
    assert path2 != path1


def test_csv_export_content_and_sorting(tmp_path):
    exporter = CsvExporter(output_dir=tmp_path)
    sample_results = [
        {
            "symbol": "RELIANCE.NS",
            "signal_date": "2026-11-14",
            "metrics": {"val_a": 450.0, "val_b": 475.0, "pct_diff": 5.56},
        },
        {
            "symbol": "TCS.NS",
            "signal_date": "2026-11-14",
            "metrics": {"val_a": 3200.0, "val_b": 3300.0, "pct_diff": 3.12},
        },
        {
            "symbol": "INFY.NS",
            "signal_date": "2026-11-14",
            "metrics": {"val_a": 1450.0, "val_b": 1500.0, "pct_diff": 3.45},
        },
        # Duplicate symbol check
        {
            "symbol": "TCS.NS",
            "signal_date": "2026-11-14",
            "metrics": {"val_a": 3200.0, "val_b": 3300.0, "pct_diff": 3.12},
        },
    ]

    p = exporter.export(sample_results, "Date Range Comparison")
    assert p is not None
    assert p.exists()

    with open(p, mode="r", encoding="utf-8") as f:
        reader = list(csv.DictReader(f))

    # Exact universe format columns: symbol, company_name, sector
    assert list(reader[0].keys()) == ["symbol", "company_name", "sector"]
    # No report columns in CSV
    assert "val_a" not in reader[0]
    assert "Difference %" not in reader[0]
    assert "pct_diff" not in reader[0]

    # Deduplicated: 3 records
    assert len(reader) == 3

    # Verify alphabetical sorting: Sector, then Company Name
    # Information Technology before Oil Gas & Consumable Fuels
    # Within IT: Infosys Ltd. before Tata Consultancy Services Ltd.
    assert reader[0]["symbol"] == "INFY.NS"
    assert reader[1]["symbol"] == "TCS.NS"
    assert reader[2]["symbol"] == "RELIANCE.NS"

    # Verify direct loading by universe_manager
    from config.universe_manager import load_universe_file, load_symbols_from_file
    records = load_universe_file(p)
    assert len(records) == 3
    assert records[0].symbol == "INFY.NS"
    assert load_symbols_from_file(p) == ["INFY.NS", "TCS.NS", "RELIANCE.NS"]


def test_csv_export_empty_results(tmp_path):
    exporter = CsvExporter(output_dir=tmp_path)
    p = exporter.export([], "Empty Scanner")
    assert p is None


def test_fyers_symbol_conversion():
    assert to_fyers_symbol("RELIANCE.NS") == "NSE:RELIANCE-EQ"
    assert to_fyers_symbol("HDFCBANK.BO") == "BSE:HDFCBANK-A"
    assert to_fyers_symbol("NSE:TATAMOTORS-EQ") == "NSE:TATAMOTORS-EQ"


def test_fyers_csv_export_matches_sample_layout(tmp_path):
    exporter = FyersCsvExporter(output_dir=tmp_path)
    p = exporter.export(
        [
            {"symbol": "RELIANCE.NS"},
            {"symbol": "TCS.NS"},
            {"symbol": "RELIANCE.NS"},
        ],
        "Stage 2 Trend",
        export_time=datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata")),
    )

    assert p is not None
    assert p.name == "2026-11-14_17-30-45_IST_STAGE_2_TREND_FYERS_COMPATIBLE.csv"
    assert p.read_text(encoding="utf-8") == "NSE:RELIANCE-EQ,NSE:TCS-EQ\n"
