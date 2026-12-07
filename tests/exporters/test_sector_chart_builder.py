"""
tests/exporters/test_sector_chart_builder.py
Unit tests for SectorChartBuilder.
"""

from __future__ import annotations

import openpyxl
import pytest

from core.exporters.sector_chart_builder import SectorChartBuilder


def test_sector_chart_builder_basic():
    wb = openpyxl.Workbook()
    ws_main = wb.active
    ws_main.title = "Sector Analysis"
    ws_data = wb.create_sheet(title="_ChartData")

    builder = SectorChartBuilder()

    sector_groups = {
        "Information Technology": [
            {"Ticker Symbol": "INFY.NS", "Difference %": 3.45},
            {"Ticker Symbol": "TCS.NS", "Difference %": 3.12},
        ],
        "Financial Services": [
            {"Ticker Symbol": "HDFCBANK.NS", "Difference %": 5.20},
        ],
    }

    next_row = builder.build_sector_charts(
        wb=wb,
        ws_target=ws_main,
        ws_data=ws_data,
        sector_groups=sector_groups,
        metric_key="Difference %",
        metric_label="Difference %",
        start_row=4,
    )

    assert next_row > 4
    # A report always has one simple sector-ranking chart.
    assert len(ws_main._charts) == 1

    chart = ws_main._charts[0]
    assert chart.title.text.rich.paragraphs[0].r[0].t == "Qualifying Stocks by Sector"
    assert chart.type == "bar"
    assert ws_data.cell(row=2, column=1).value == "Information Technology"
    assert ws_data.cell(row=2, column=2).value == 2
    assert ws_data.cell(row=3, column=1).value == "Financial Services"
    assert ws_data.cell(row=3, column=2).value == 1


def test_sector_chart_builder_includes_unclassified_in_stock_count_ranking():
    wb = openpyxl.Workbook()
    ws_main = wb.active
    ws_data = wb.create_sheet(title="_ChartData")

    builder = SectorChartBuilder()

    # Sector counts are charted even when a scanner has no numerical metrics.
    sector_groups = {
        "Unclassified": [
            {"Ticker Symbol": "FOO.NS", "Difference %": float("nan")},
        ]
    }

    builder.build_sector_charts(
        wb=wb,
        ws_target=ws_main,
        ws_data=ws_data,
        sector_groups=sector_groups,
        metric_key="Difference %",
        metric_label="Difference %",
        start_row=4,
    )

    assert len(ws_main._charts) == 1
    assert ws_data.cell(row=2, column=1).value == "Unclassified"
    assert ws_data.cell(row=2, column=2).value == 1
