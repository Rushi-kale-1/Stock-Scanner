"""
tests/shared/test_trend_price.py
Unit tests for trend indicators and price-action / candle metrics.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from shared.indicators.price import (
    abs_price_change,
    candle_body_percentage,
    daily_pct_change,
    daily_range,
    daily_range_percentage,
    distance_from_52w_high,
    distance_from_52w_low,
    gap_percentage,
    lower_shadow,
    pct_distance_from_ma,
    previous_close,
    upper_shadow,
)
from shared.indicators.trend import (
    consecutive_falling,
    consecutive_rising,
    ma_crossover,
    ma_pct_change,
    ma_slope,
    price_above_ma,
    price_below_ma,
)


def test_price_above_and_below_ma():
    close = pd.Series([100.0, 105.0, 95.0, 110.0])
    ma = pd.Series([102.0, 102.0, 102.0, 102.0])

    above = price_above_ma(close, ma)
    below = price_below_ma(close, ma)

    assert list(above) == [False, True, False, True]
    assert list(below) == [True, False, True, False]


def test_ma_pct_change():
    ma = pd.Series([100.0, 105.0, 110.0, 120.0, 130.0, 150.0])
    pct = ma_pct_change(ma, period=2)

    assert np.isnan(pct.iloc[0])
    assert np.isnan(pct.iloc[1])
    # Bar 2: (110 - 100) / 100 = 10%
    assert pytest.approx(pct.iloc[2], rel=1e-4) == 10.0
    # Bar 5: (150 - 120) / 120 = 25%
    assert pytest.approx(pct.iloc[5], rel=1e-4) == 25.0


def test_ma_slope():
    # Linear upward trend y = 2x + 10 -> slope = 2.0
    arr = np.array([10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0])
    ma = pd.Series(arr)
    slope = ma_slope(ma, period=4)

    assert np.isnan(slope.iloc[0])
    assert np.isnan(slope.iloc[2])
    for i in range(3, len(arr)):
        assert pytest.approx(slope.iloc[i], rel=1e-4) == 2.0

    # Constant values -> slope = 0.0
    flat_ma = pd.Series([50.0] * 10)
    flat_slope = ma_slope(flat_ma, period=5)
    assert pytest.approx(flat_slope.iloc[-1], abs=1e-6) == 0.0


def test_ma_crossover():
    # fast crosses above slow at index 2, below at index 5
    fast = pd.Series([9.0, 10.0, 12.0, 14.0, 13.0, 10.0, 9.0])
    slow = pd.Series([11.0, 11.0, 11.0, 11.0, 11.0, 11.0, 11.0])

    cross = ma_crossover(fast, slow)
    # index 0: fast < slow -> 0
    # index 1: fast < slow -> 0
    # index 2: fast > slow -> golden cross (+1)
    # index 3: fast > slow (persisting) -> 0
    # index 4: fast > slow (persisting) -> 0
    # index 5: fast < slow -> death cross (-1)
    # index 6: fast < slow (persisting) -> 0
    expected = [0, 0, 1, 0, 0, -1, 0]
    assert list(cross) == expected


def test_consecutive_rising_and_falling():
    # Monotonically increasing sequence
    rising_seq = pd.Series([10.0, 11.0, 12.0, 13.0, 12.0, 13.0, 14.0])
    cr = consecutive_rising(rising_seq, min_periods=3)

    # index 0: nan diff -> False
    # index 1: 1 rise -> False
    # index 2: 2 rises -> False
    # index 3: 3 rises -> True
    # index 4: dip -> False
    # index 5: 1 rise -> False
    # index 6: 2 rises -> False
    assert list(cr) == [False, False, False, True, False, False, False]

    # Monotonically falling
    falling_seq = pd.Series([20.0, 19.0, 18.0, 17.0, 17.5])
    cf = consecutive_falling(falling_seq, min_periods=3)
    assert list(cf) == [False, False, False, True, False]


def test_price_change_and_returns():
    close = pd.Series([100.0, 105.0, 102.0, 110.0])
    pct = daily_pct_change(close)
    diff = abs_price_change(close)

    assert np.isnan(pct.iloc[0])
    assert pytest.approx(pct.iloc[1], rel=1e-4) == 5.0
    assert pytest.approx(diff.iloc[1], rel=1e-4) == 5.0
    assert pytest.approx(diff.iloc[2], rel=1e-4) == -3.0


def test_pct_distance_from_ma():
    close = pd.Series([100.0, 110.0, 90.0])
    ma = pd.Series([100.0, 100.0, 100.0])

    dist = pct_distance_from_ma(close, ma)
    assert pytest.approx(dist.iloc[0], abs=1e-6) == 0.0
    assert pytest.approx(dist.iloc[1], rel=1e-4) == 10.0
    assert pytest.approx(dist.iloc[2], rel=1e-4) == -10.0


def test_52w_high_low_distance():
    # 5-period window test
    high = pd.Series([100.0, 120.0, 115.0, 110.0, 130.0])
    low = pd.Series([90.0, 95.0, 80.0, 85.0, 100.0])
    close = pd.Series([95.0, 110.0, 100.0, 105.0, 123.5])

    dist_high = distance_from_52w_high(high, close, period=5)
    dist_low = distance_from_52w_low(low, close, period=5)

    # At bar 4: max high = 130.0, min low = 80.0, close = 123.5
    # dist_high = (123.5 - 130) / 130 * 100 = -5.0%
    # dist_low = (123.5 - 80) / 80 * 100 = 54.375%
    assert pytest.approx(dist_high.iloc[-1], rel=1e-4) == -5.0
    assert pytest.approx(dist_low.iloc[-1], rel=1e-4) == 54.375


def test_gap_and_previous_close():
    close = pd.Series([100.0, 105.0, 110.0])
    open_p = pd.Series([100.0, 107.1, 108.9])

    prev = previous_close(close, shift=1)
    assert np.isnan(prev.iloc[0])
    assert prev.iloc[1] == 100.0

    gap = gap_percentage(open_p, close)
    # Bar 1: ((107.1 - 100.0) / 100.0) * 100 = 7.1%
    assert pytest.approx(gap.iloc[1], rel=1e-4) == 7.1
    # Bar 2: ((108.9 - 105.0) / 105.0) * 100 = 3.714%
    assert pytest.approx(gap.iloc[2], rel=1e-4) == 3.7142857


def test_candlestick_morphology():
    open_p = pd.Series([100.0, 110.0])
    high = pd.Series([115.0, 112.0])
    low = pd.Series([95.0, 98.0])
    close = pd.Series([110.0, 102.0])

    # Bar 0 (Bullish): O=100, H=115, L=95, C=110
    # Range = 115 - 95 = 20
    # Body = |110 - 100| = 10 -> Body% = 50%
    # Upper shadow = 115 - 110 = 5
    # Lower shadow = 100 - 95 = 5
    dr = daily_range(high, low)
    dr_pct = daily_range_percentage(high, low, close)
    body_pct = candle_body_percentage(open_p, high, low, close)
    u_shadow = upper_shadow(high, open_p, close)
    l_shadow = lower_shadow(low, open_p, close)

    assert dr.iloc[0] == 20.0
    assert pytest.approx(dr_pct.iloc[0], rel=1e-4) == (20.0 / 110.0) * 100.0
    assert pytest.approx(body_pct.iloc[0], rel=1e-4) == 50.0
    assert u_shadow.iloc[0] == 5.0
    assert l_shadow.iloc[0] == 5.0

    # Bar 1 (Bearish): O=110, H=112, L=98, C=102
    # Upper shadow = 112 - 110 = 2
    # Lower shadow = 102 - 98 = 4
    assert u_shadow.iloc[1] == 2.0
    assert l_shadow.iloc[1] == 4.0
