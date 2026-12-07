"""
tests/exporters/test_scanner_date_range_export_integration.py
End-to-end integration test verifying that scanner_date_range_comparison results
are exported with sector charts, stock details, and the correct naming conventions.
"""

from __future__ import annotations

import csv
from datetime import datetime
from zoneinfo import ZoneInfo
import openpyxl
import pandas as pd
import pytest

from core.exporters.export_manager import ExportManager
from scanners import scanner_date_range_comparison as sdc


def _make_stock_df(prices: list[tuple[str, float, float, float, float]]) -> pd.DataFrame:
    records = []
    for d_str, o, h, l, c in prices:
        records.append({
            "date": d_str,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 100000,
        })
    df = pd.DataFrame(records)
    df.index = pd.to_datetime(df["date"])
    return df


def test_date_range_comparison_export_integration(tmp_path):
    # Setup mock data for 3 stocks across multiple sectors
    # Range A: 2024-01-01 to 2024-01-31
    # Range B: 2024-02-01 to 2024-02-29
    # Condition: Lowest Low in Range A < Lowest Low in Range B
    data = {
        # Sector: Oil Gas & Consumable Fuels
        "RELIANCE.NS": _make_stock_df([
            ("2024-01-10", 2400.0, 2450.0, 2380.0, 2420.0),
            ("2024-02-10", 2500.0, 2550.0, 2480.0, 2520.0), # Low 2380 < 2480 -> Match! (+4.20%)
        ]),
        # Sector: Information Technology
        "TCS.NS": _make_stock_df([
            ("2024-01-10", 3500.0, 3550.0, 3450.0, 3520.0),
            ("2024-02-10", 3600.0, 3650.0, 3580.0, 3620.0), # Low 3450 < 3580 -> Match! (+3.77%)
        ]),
        # Sector: Information Technology
        "INFY.NS": _make_stock_df([
            ("2024-01-10", 1500.0, 1530.0, 1480.0, 1510.0),
            ("2024-02-10", 1550.0, 1580.0, 1520.0, 1560.0), # Low 1480 < 1520 -> Match! (+2.70%)
        ]),
    }

    config = {
        "conditions": [
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "lowest_low",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "lowest_low",
                "operator": "<",
            }
        ],
        "show_table": False,
    }

    # 1. Run scanner
    results = sdc.run(data, config)
    assert len(results) == 3

    # 2. Export results using ExportManager
    mgr = ExportManager(excel_dir=tmp_path / "excel", csv_dir=tmp_path / "csv")
    t = datetime(2026, 11, 14, 17, 30, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
    out = mgr.export_both(results, scanner_name="Date Range Comparison", export_time=t)

    excel_p = out["excel"]
    csv_p = out["csv"]

    # 3. Verify Filenames
    assert excel_p.name == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.xlsx"
    assert csv_p.name == "2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.csv"

    # 4. Verify Excel Content & Charts
    wb = openpyxl.load_workbook(excel_p)
    ws_main = wb["Sector Analysis & Details"]
    # One descending sector ranking chart: Information Technology (2), Oil Gas (1).
    assert len(ws_main._charts) == 1
    assert ws_main._charts[0].type == "bar"

    # Verify Stock Details sheet has frozen row and auto-filter
    ws_details = wb["Stock Details"]
    assert ws_details.freeze_panes == "A2"
    assert ws_details.auto_filter.ref is not None

    # Verify rows sorted by sector, then company name
    details_rows = list(ws_details.iter_rows(values_only=True))
    header = details_rows[0]
    assert header[0] == "Company Name"
    assert header[1] == "Ticker Symbol"
    assert header[2] == "Sector"
    assert "Difference %" in header

    # Row 1: INFY.NS (Infosys Ltd. under Information Technology)
    assert details_rows[1][1] == "INFY.NS"
    assert details_rows[1][2] == "Information Technology"
    # Row 2: TCS.NS (Tata Consultancy Services Ltd. under Information Technology)
    assert details_rows[2][1] == "TCS.NS"
    assert details_rows[2][2] == "Information Technology"
    # Row 3: RELIANCE.NS (Reliance Industries Ltd. under Oil Gas & Consumable Fuels)
    assert details_rows[3][1] == "RELIANCE.NS"

    # 5. Verify CSV Content: Pure stock universe format for reuse in next scanner
    with open(csv_p, mode="r", encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))

    assert len(csv_rows) == 3
    assert list(csv_rows[0].keys()) == ["symbol", "company_name", "sector"]
    assert "Difference %" not in csv_rows[0]
    assert csv_rows[0]["symbol"] == "INFY.NS"
    assert csv_rows[1]["symbol"] == "TCS.NS"
    assert csv_rows[2]["symbol"] == "RELIANCE.NS"

    # 6. Verify that another scanner or universe_manager can load it directly as a universe!
    from config.universe_manager import load_symbols_from_file
    symbols_for_next_scanner = load_symbols_from_file(csv_p)
    assert symbols_for_next_scanner == ["INFY.NS", "TCS.NS", "RELIANCE.NS"]
