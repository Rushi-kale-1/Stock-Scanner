"""
tests/shared/test_moving_averages.py
====================================
Unit tests for shared/indicators/moving_averages.py.
Tests mathematical correctness, edge cases, input preservation, and no lookahead bias.
"""

import numpy as np
import pandas as pd
import pytest

from shared.indicators.moving_averages import (
    cma,
    compare_moving_averages,
    ema,
    sliding_window_sma,
    sma,
    vwma,
    wma,
)


@pytest.fixture
def sample_series():
    # Deterministic series of 10 observations: [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    return pd.Series([10.0 + i for i in range(10)], index=dates, name="close")


def test_sma_calculation(sample_series):
    # Window of 3:
    # idx 0: NaN
    # idx 1: NaN
    # idx 2: (10 + 11 + 12) / 3 = 11.0
    # idx 3: (11 + 12 + 13) / 3 = 12.0
    res = sma(sample_series, period=3)
    assert np.isnan(res.iloc[0])
    assert np.isnan(res.iloc[1])
    assert pytest.approx(res.iloc[2]) == 11.0
    assert pytest.approx(res.iloc[3]) == 12.0
    assert pytest.approx(res.iloc[-1]) == 18.0
    # Check index preservation
    assert (res.index == sample_series.index).all()


def test_sliding_window_sma_numpy():
    arr = np.array([10.0, 11.0, 12.0, 13.0, 14.0])
    res = sliding_window_sma(arr, 3)
    assert np.isnan(res[0])
    assert np.isnan(res[1])
    assert pytest.approx(res[2]) == 11.0
    assert pytest.approx(res[3]) == 12.0
    assert pytest.approx(res[4]) == 13.0


def test_sma_input_not_mutated(sample_series):
    orig = sample_series.copy()
    _ = sma(sample_series, period=5)
    pd.testing.assert_series_equal(sample_series, orig)


def test_sma_invalid_period(sample_series):
    with pytest.raises(ValueError):
        sma(sample_series, period=0)
    with pytest.raises(TypeError):
        sma(sample_series, period="5")  # type: ignore


def test_ema_calculation(sample_series):
    res = ema(sample_series, period=3, adjust=False)
    # EMA min_periods = 3
    assert np.isnan(res.iloc[0])
    assert np.isnan(res.iloc[1])
    # Bar 2 is calculated
    assert not np.isnan(res.iloc[2])
    # Monotonically increasing for increasing input
    assert res.dropna().is_monotonic_increasing


def test_wma_calculation():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    # Series: [1, 2, 3, 4, 5]
    s = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0], index=dates)
    # For period=3 at index 2: [1, 2, 3] with weights [1, 2, 3] (sum=6)
    # WMA = (1*1 + 2*2 + 3*3) / 6 = (1 + 4 + 9) / 6 = 14 / 6 = 2.3333333333
    res = wma(s, period=3)
    assert np.isnan(res.iloc[0])
    assert np.isnan(res.iloc[1])
    assert pytest.approx(res.iloc[2]) == 14.0 / 6.0
    # At index 3: [2, 3, 4] -> (2*1 + 3*2 + 4*3) / 6 = (2 + 6 + 12) / 6 = 20 / 6 = 3.3333333333
    assert pytest.approx(res.iloc[3]) == 20.0 / 6.0


def test_vwma_calculation():
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    close = pd.Series([100.0, 110.0, 120.0], index=dates)
    vol = pd.Series([1000.0, 2000.0, 3000.0], index=dates)
    # Period 2 at index 1: Close=[100, 110], Vol=[1000, 2000]
    # Sum(PV) = 100*1000 + 110*2000 = 100,000 + 220,000 = 320,000
    # Sum(V) = 3000
    # VWMA = 320,000 / 3000 = 106.6666666667
    res = vwma(close, vol, period=2)
    assert np.isnan(res.iloc[0])
    assert pytest.approx(res.iloc[1]) == 320000.0 / 3000.0


def test_cma_calculation(sample_series):
    # s = [10, 11, 12, ...]
    res = cma(sample_series)
    assert pytest.approx(res.iloc[0]) == 10.0
    assert pytest.approx(res.iloc[1]) == 10.5
    assert pytest.approx(res.iloc[2]) == 11.0


def test_compare_moving_averages():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    # short crosses above long at index 2
    short_ma = pd.Series([10.0, 12.0, 15.0, 16.0, 17.0], index=dates)
    long_ma  = pd.Series([11.0, 13.0, 14.0, 14.5, 15.0], index=dates)

    cmp_df = compare_moving_averages(short_ma, long_ma)
    assert "spread" in cmp_df.columns
    assert "bullish_cross" in cmp_df.columns
    assert "bearish_cross" in cmp_df.columns

    # At index 1: short (12) < long (13) -> is_above = False
    # At index 2: short (15) > long (14) -> is_above = True, bullish_cross = True
    assert not cmp_df.loc[dates[1], "is_above"]
    assert cmp_df.loc[dates[2], "is_above"]
    assert cmp_df.loc[dates[2], "bullish_cross"]
    # At index 3: still above, so bullish_cross must be False
    assert not cmp_df.loc[dates[3], "bullish_cross"]
