"""
tests/shared/test_comparison.py
Unit tests for comparison functions and date-range extreme comparisons.
"""

from __future__ import annotations

import math
from datetime import date
import numpy as np
import pandas as pd
import pytest

from shared.statistics.comparison import (
    absolute_difference,
    compare_date_range_extremes,
    equal,
    greater_than,
    greater_than_or_equal,
    less_than,
    less_than_or_equal,
    percentage_difference,
    percentage_distance,
    relative_difference,
)


def test_scalar_comparisons_and_tolerances():
    assert greater_than(10.5, 10.2)
    assert not greater_than(10.2, 10.5)

    assert less_than(5.0, 5.1)
    assert not less_than(5.1, 5.0)

    # Floating point close values
    assert equal(1.000000001, 1.000000002)
    assert greater_than_or_equal(10.0, 10.0)
    assert greater_than_or_equal(10.00000001, 10.0)
    assert less_than_or_equal(10.0, 10.0)
    assert less_than_or_equal(9.99999999, 10.0)


def test_series_comparisons():
    s1 = pd.Series([10.0, 20.0, 30.0])
    s2 = pd.Series([15.0, 20.0, 25.0])

    gt = greater_than(s1, s2)
    lt = less_than(s1, s2)
    eq = equal(s1, s2)

    assert list(gt) == [False, False, True]
    assert list(lt) == [True, False, False]
    assert list(eq) == [False, True, False]


def test_percentage_and_relative_difference():
    # A to B: 100 to 110 -> +10%
    assert pytest.approx(percentage_difference(100.0, 110.0), rel=1e-4) == 10.0
    assert pytest.approx(percentage_distance(100.0, 110.0), rel=1e-4) == 10.0

    # Division by zero returns nan
    assert math.isnan(percentage_difference(0.0, 10.0))

    # Absolute difference
    assert absolute_difference(50.0, 40.0) == 10.0

    # Relative difference: |110 - 90| / ((110 + 90) / 2) = 20 / 100 = 0.20
    assert pytest.approx(relative_difference(90.0, 110.0), rel=1e-4) == 0.20

    # Series vectorized percentage difference
    s_a = pd.Series([100.0, 200.0])
    s_b = pd.Series([120.0, 180.0])
    pct_s = percentage_difference(s_a, s_b)
    assert pytest.approx(pct_s.iloc[0], rel=1e-4) == 20.0
    assert pytest.approx(pct_s.iloc[1], rel=1e-4) == -10.0


def test_compare_date_range_extremes():
    dates = pd.date_range("2025-01-01", periods=10, freq="D")
    df = pd.DataFrame(
        {
            "date": dates.strftime("%Y-%m-%d"),
            "open": [100.0, 102.0, 104.0, 103.0, 105.0, 108.0, 110.0, 112.0, 115.0, 120.0],
            "high": [105.0, 106.0, 107.0, 106.0, 108.0, 112.0, 114.0, 116.0, 120.0, 125.0],
            "low": [98.0, 99.0, 100.0, 101.0, 102.0, 106.0, 108.0, 109.0, 112.0, 118.0],
            "close": [103.0, 104.0, 105.0, 104.0, 107.0, 110.0, 113.0, 114.0, 118.0, 122.0],
            "volume": [1000] * 10,
        }
    )

    range_a = ("2025-01-01", "2025-01-04")
    range_b = ("2025-01-06", "2025-01-09")

    # Range A lowest low = 98.0
    # Range B lowest low = 106.0
    # Condition: Range A lowest low < Range B lowest low (98.0 < 106.0 -> True)
    res = compare_date_range_extremes(
        df,
        range_a=range_a,
        range_b=range_b,
        metric_a="lowest_low",
        metric_b="lowest_low",
        operator="<",
    )

    assert res["valid"] is True
    assert res["satisfied"] is True
    assert res["val_a"] == 98.0
    assert res["val_b"] == 106.0
    # pct diff = ((106 - 98) / 98) * 100 ~ 8.163%
    assert pytest.approx(res["pct_diff"], rel=1e-3) == 8.163

    # With min_pct filter = 10% -> Should fail since 8.16% < 10%
    res_filtered = compare_date_range_extremes(
        df,
        range_a=range_a,
        range_b=range_b,
        metric_a="lowest_low",
        metric_b="lowest_low",
        operator="<",
        min_pct=10.0,
    )
    assert res_filtered["valid"] is True
    assert res_filtered["satisfied"] is False

    # Invalid range test (start > end)
    bad_res = compare_date_range_extremes(
        df,
        range_a=("2025-01-10", "2025-01-01"),
        range_b=range_b,
    )
    assert bad_res["valid"] is False
    assert "Date range error" in bad_res["error"]
