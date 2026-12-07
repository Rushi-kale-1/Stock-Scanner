"""
tests/test_scanner_date_range_comparison.py
===========================================
Unit tests for the Date Range High/Low Price Comparison scanner plugin:
scanners/scanner_date_range_comparison.py

Covers:
1. Lowest Low comparison
2. Highest High comparison
3. Lowest Low versus Highest High
4. All comparison operators (<, >, =, <=, >=)
5. Percentage difference (formula, min/max thresholds)
6. Arbitrary custom date ranges
7. Multiple conditions with AND
8. Multiple conditions with OR
9. Empty date ranges / empty slice
10. Invalid dates / reversed start-end
11. Missing stock data / empty DataFrames
12. Incomplete historical coverage (no bars in range)
13. Stocks that satisfy conditions
14. Stocks that fail conditions
15. Metric types (open, high, low, close)
16. Default configuration & sorting
"""

import math
from datetime import date, datetime
import numpy as np
import pandas as pd
import pytest

from scanners import scanner_date_range_comparison as sdc


# ---------------------------------------------------------------------------
# Fixtures & Data Builders
# ---------------------------------------------------------------------------
def _build_df(date_price_map: dict[str, tuple[float, float, float, float]]) -> pd.DataFrame:
    """
    Build OHLCV dataframe from a dict:
    date_str -> (open, high, low, close)
    """
    dates = sorted(date_price_map.keys())
    idx = pd.to_datetime(dates)
    data = {
        "open": [date_price_map[d][0] for d in dates],
        "high": [date_price_map[d][1] for d in dates],
        "low":  [date_price_map[d][2] for d in dates],
        "close":[date_price_map[d][3] for d in dates],
        "adjusted_close": [date_price_map[d][3] for d in dates],
        "volume": [1_000_000 for _ in dates],
    }
    return pd.DataFrame(data, index=idx)


@pytest.fixture
def sample_dataset():
    """
    Create synthetic stocks covering two date ranges:
    Range A: 2024-01-01 to 2024-01-31
    Range B: 2024-02-01 to 2024-02-29
    """
    # STOCK_UP:
    # Range A: Low=100.0, High=110.0, Open=102.0, Close=108.0
    # Range B: Low=120.0, High=130.0, Open=122.0, Close=128.0
    # Range A Lowest Low (100) < Range B Lowest Low (120) -> True (+20% diff)
    stock_up_data = {
        "2024-01-10": (105.0, 110.0, 100.0, 108.0),
        "2024-01-15": (108.0, 109.0, 102.0, 107.0),
        "2024-02-10": (125.0, 130.0, 120.0, 128.0),
        "2024-02-15": (128.0, 129.0, 122.0, 127.0),
    }

    # STOCK_DOWN:
    # Range A: Low=150.0, High=160.0
    # Range B: Low=110.0, High=120.0
    # Range A Lowest Low (150) < Range B Lowest Low (110) -> False (-26.67% diff)
    stock_down_data = {
        "2024-01-10": (155.0, 160.0, 150.0, 158.0),
        "2024-02-10": (115.0, 120.0, 110.0, 118.0),
    }

    # STOCK_FLAT:
    # Range A: Low=100.0, High=105.0
    # Range B: Low=100.0, High=105.0
    stock_flat_data = {
        "2024-01-10": (102.0, 105.0, 100.0, 104.0),
        "2024-02-10": (102.0, 105.0, 100.0, 104.0),
    }

    return {
        "STOCK_UP.NS":   _build_df(stock_up_data),
        "STOCK_DOWN.NS": _build_df(stock_down_data),
        "STOCK_FLAT.NS": _build_df(stock_flat_data),
    }


# ---------------------------------------------------------------------------
# 1. Lowest Low Comparison
# ---------------------------------------------------------------------------
def test_lowest_low_comparison(sample_dataset):
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_low",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "lowest_low",
        "operator": "<",
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    symbols = [r["symbol"] for r in results]
    assert "STOCK_UP.NS" in symbols
    assert "STOCK_DOWN.NS" not in symbols
    assert "STOCK_FLAT.NS" not in symbols


# ---------------------------------------------------------------------------
# 2. Highest High Comparison
# ---------------------------------------------------------------------------
def test_highest_high_comparison(sample_dataset):
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "highest_high",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "highest_high",
        "operator": ">",
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    symbols = [r["symbol"] for r in results]
    # In Range A, STOCK_DOWN High is 160.0 > Range B High 120.0
    assert "STOCK_DOWN.NS" in symbols
    assert "STOCK_UP.NS" not in symbols


# ---------------------------------------------------------------------------
# 3. Cross-Metric: Lowest Low versus Highest High
# ---------------------------------------------------------------------------
def test_lowest_low_vs_highest_high(sample_dataset):
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_low",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "highest_high",
        "operator": "<",
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    # STOCK_UP Low A (100) < High B (130) -> True
    # STOCK_DOWN Low A (150) < High B (120) -> False
    symbols = [r["symbol"] for r in results]
    assert "STOCK_UP.NS" in symbols
    assert "STOCK_DOWN.NS" not in symbols


# ---------------------------------------------------------------------------
# 4. All Comparison Operators (<, >, =, <=, >=)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("op,expected_symbols", [
    ("<",  ["STOCK_UP.NS"]),
    (">",  ["STOCK_DOWN.NS"]),
    ("=",  ["STOCK_FLAT.NS"]),
    ("<=", ["STOCK_UP.NS", "STOCK_FLAT.NS"]),
    (">=", ["STOCK_DOWN.NS", "STOCK_FLAT.NS"]),
])
def test_all_comparison_operators(sample_dataset, op, expected_symbols):
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_low",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "lowest_low",
        "operator": op,
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    symbols = [r["symbol"] for r in results]
    assert sorted(symbols) == sorted(expected_symbols)


# ---------------------------------------------------------------------------
# 5. Percentage Difference Filters
# ---------------------------------------------------------------------------
def test_percentage_difference_filter(sample_dataset):
    # STOCK_UP has ((120 - 100) / 100) * 100 = +20.0%
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_low",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "lowest_low",
        "operator": "<",
        "min_pct_diff": 15.0,  # Needs >= 15%
        "max_pct_diff": 25.0,  # Needs <= 25%
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    symbols = [r["symbol"] for r in results]
    assert "STOCK_UP.NS" in symbols
    assert math.isclose(results[0]["metrics"]["pct_diff"], 20.0)

    # Exceeding max_pct_diff
    config["max_pct_diff"] = 15.0
    results_fail = sdc.run(sample_dataset, config)
    assert len(results_fail) == 0

    # Below min_pct_diff
    config["min_pct_diff"] = 25.0
    config["max_pct_diff"] = None
    results_fail_min = sdc.run(sample_dataset, config)
    assert len(results_fail_min) == 0


# ---------------------------------------------------------------------------
# 6. Arbitrary Custom Date Ranges
# ---------------------------------------------------------------------------
def test_custom_mid_month_date_ranges():
    # Dates spanning mid-month across different months
    data = {
        "MID.NS": _build_df({
            "2024-03-15": (100.0, 105.0, 95.0, 102.0),
            "2024-04-10": (120.0, 125.0, 115.0, 122.0),
        })
    }
    config = {
        "range_a": ("2024-03-10", "2024-03-20"),
        "range_b": ("2024-04-05", "2024-04-15"),
        "metric_a": "lowest_low",
        "metric_b": "lowest_low",
        "operator": "<",
        "show_table": False,
    }
    results = sdc.run(data, config)
    assert len(results) == 1
    assert results[0]["symbol"] == "MID.NS"


# ---------------------------------------------------------------------------
# 7. Multiple Conditions with AND
# ---------------------------------------------------------------------------
def test_multiple_conditions_with_and(sample_dataset):
    config = {
        "combine_logic": "AND",
        "conditions": [
            # Cond 1: Lowest Low A < Lowest Low B (STOCK_UP matches: 100 < 120)
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "lowest_low",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "lowest_low",
                "operator": "<",
            },
            # Cond 2: Highest High A < Highest High B (STOCK_UP matches: 110 < 130)
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "highest_high",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "highest_high",
                "operator": "<",
            },
        ],
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    assert len(results) == 1
    assert results[0]["symbol"] == "STOCK_UP.NS"

    # Add a 3rd failing condition for STOCK_UP
    config["conditions"].append({
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_low",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "lowest_low",
        "operator": ">",  # Fails for STOCK_UP
    })
    results_and_fail = sdc.run(sample_dataset, config)
    assert len(results_and_fail) == 0


# ---------------------------------------------------------------------------
# 8. Multiple Conditions with OR
# ---------------------------------------------------------------------------
def test_multiple_conditions_with_or(sample_dataset):
    config = {
        "combine_logic": "OR",
        "conditions": [
            # Cond 1: Lowest Low A < Lowest Low B (STOCK_UP matches)
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "lowest_low",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "lowest_low",
                "operator": "<",
            },
            # Cond 2: Highest High A > Highest High B (STOCK_DOWN matches: 160 > 120)
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "highest_high",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "highest_high",
                "operator": ">",
            },
        ],
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    symbols = {r["symbol"] for r in results}
    assert "STOCK_UP.NS" in symbols
    assert "STOCK_DOWN.NS" in symbols
    assert "STOCK_FLAT.NS" not in symbols


# ---------------------------------------------------------------------------
# 9 & 10. Empty & Invalid Date Ranges
# ---------------------------------------------------------------------------
def test_invalid_date_format(sample_dataset):
    config = {
        "range_a": ("not-a-date", "2024-01-31"),
        "range_b": ("2024-02-01", "2024-02-29"),
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    assert results == []


def test_reversed_dates(sample_dataset):
    config = {
        "range_a": ("2024-01-31", "2024-01-01"),  # Start > End
        "range_b": ("2024-02-01", "2024-02-29"),
        "show_table": False,
    }
    results = sdc.run(sample_dataset, config)
    assert results == []


# ---------------------------------------------------------------------------
# 11 & 12. Missing Stock Data & Incomplete Coverage
# ---------------------------------------------------------------------------
def test_missing_stock_data_empty_df():
    data = {
        "EMPTY.NS": pd.DataFrame(),
        "NONE.NS": None,
    }
    results = sdc.run(data, sdc.get_default_config())
    assert results == []


def test_incomplete_coverage_missing_range_bars():
    # Stock has data in 2023, but requested range is 2024
    data = {
        "OLD_DATA.NS": _build_df({
            "2023-01-10": (100.0, 105.0, 95.0, 102.0),
        })
    }
    config = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "range_b": ("2024-02-01", "2024-02-29"),
        "show_table": False,
    }
    results = sdc.run(data, config)
    assert len(results) == 0


# ---------------------------------------------------------------------------
# 15. Other Metric Types (Open and Close)
# ---------------------------------------------------------------------------
def test_open_and_close_metrics():
    data = {
        "METRIC_TEST.NS": _build_df({
            "2024-01-10": (100.0, 120.0, 90.0, 115.0),
            "2024-02-10": (105.0, 130.0, 95.0, 110.0),
        })
    }
    # Highest Open A (100) < Highest Open B (105)
    cfg_open = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "highest_open",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "highest_open",
        "operator": "<",
        "show_table": False,
    }
    res_open = sdc.run(data, cfg_open)
    assert len(res_open) == 1

    # Lowest Close A (115) > Lowest Close B (110)
    cfg_close = {
        "range_a": ("2024-01-01", "2024-01-31"),
        "metric_a": "lowest_close",
        "range_b": ("2024-02-01", "2024-02-29"),
        "metric_b": "lowest_close",
        "operator": ">",
        "show_table": False,
    }
    res_close = sdc.run(data, cfg_close)
    assert len(res_close) == 1


# ---------------------------------------------------------------------------
# 16. Plugin Interface Compliance
# ---------------------------------------------------------------------------
def test_plugin_interface_compliance():
    from core.scanner_interface import validate_scanner_module, extract_scanner_meta
    errors = validate_scanner_module(sdc)
    assert errors == []

    meta = extract_scanner_meta(sdc, "/path/scanner_date_range_comparison.py")
    assert meta.scanner_id == "date_range_comparison"
    assert meta.scanner_name == "Date Range High/Low Comparison"
    assert meta.required_history_days >= 1
