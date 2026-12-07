"""
tests/shared/test_volatility.py
===============================
Unit tests for shared/indicators/volatility.py.
"""

import numpy as np
import pandas as pd
import pytest

from shared.indicators.volatility import (
    adr,
    atr,
    atr_percentage,
    average_daily_range,
    bollinger_bands,
    historical_volatility,
    true_range,
)


def test_true_range_calculation():
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    high  = pd.Series([110.0, 115.0, 105.0], index=dates)
    low   = pd.Series([100.0, 108.0, 95.0],  index=dates)
    close = pd.Series([105.0, 112.0, 98.0],  index=dates)

    # Bar 0: High - Low = 10.0
    # Bar 1: max(115 - 108 = 7, |115 - 105| = 10, |108 - 105| = 3) -> 10.0
    # Bar 2: max(105 - 95 = 10, |105 - 112| = 7, |95 - 112| = 17) -> 17.0
    tr = true_range(high, low, close)
    assert pytest.approx(tr.iloc[0]) == 10.0
    assert pytest.approx(tr.iloc[1]) == 10.0
    assert pytest.approx(tr.iloc[2]) == 17.0


def test_atr_positive_and_smoothed():
    dates = pd.date_range("2024-01-01", periods=20, freq="D")
    high  = pd.Series([100.0 + i + 5.0 for i in range(20)], index=dates)
    low   = pd.Series([100.0 + i - 5.0 for i in range(20)], index=dates)
    close = pd.Series([100.0 + i for i in range(20)], index=dates)

    res = atr(high, low, close, period=14)
    # Range is constant 10.0 every day
    # So ATR should converge to 10.0
    valid = res.dropna()
    assert len(valid) > 0
    assert pytest.approx(valid.iloc[-1], abs=0.1) == 10.0


def test_bollinger_bands():
    dates = pd.date_range("2024-01-01", periods=30, freq="D")
    close = pd.Series([100.0 + (i % 5) for i in range(30)], index=dates)

    bb = bollinger_bands(close, period=20, num_std=2.0)
    assert set(bb.columns) == {"upper", "middle", "lower", "bandwidth", "pct_b"}

    valid = bb.dropna()
    # Upper must be >= Middle >= Lower
    assert (valid["upper"] >= valid["middle"]).all()
    assert (valid["middle"] >= valid["lower"]).all()


def test_historical_volatility():
    dates = pd.date_range("2024-01-01", periods=25, freq="D")
    close = pd.Series([100.0 + i for i in range(25)], index=dates)

    hv = historical_volatility(close, period=20)
    valid = hv.dropna()
    assert (valid > 0.0).all()


def test_average_daily_range():
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    high = pd.Series([110.0] * 10, index=dates)
    low  = pd.Series([100.0] * 10, index=dates)

    res = average_daily_range(high, low, period=5)
    assert pytest.approx(res.dropna().iloc[-1]) == 10.0
    # Alias test
    res_alias = adr(high, low, period=5)
    pd.testing.assert_series_equal(res, res_alias)


def test_atr_percentage():
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    atr_val = pd.Series([5.0, 10.0, 15.0], index=dates)
    close   = pd.Series([100.0, 200.0, 300.0], index=dates)
    # (5 / 100) * 100 = 5%
    pct = atr_percentage(atr_val, close)
    assert pytest.approx(pct.iloc[0]) == 5.0
    assert pytest.approx(pct.iloc[1]) == 5.0
    assert pytest.approx(pct.iloc[2]) == 5.0
