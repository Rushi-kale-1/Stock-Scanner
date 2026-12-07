"""
shared/indicators/trend.py
==========================
Trend identification, moving average relationships, slopes, and crossover calculations.
Purely numerical calculations without hardcoded trading strategies.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.utilities.validation import (
    validate_compatible_series,
    validate_period,
    validate_series,
)


def price_above_ma(close: pd.Series, ma: pd.Series) -> pd.Series:
    """Return boolean Series: True where Close > MA."""
    c = validate_series(close, "close", min_periods=1)
    m = validate_series(ma, "ma", min_periods=1)
    validate_compatible_series((c, "close"), (m, "ma"))
    return (c > m).fillna(False)


def price_below_ma(close: pd.Series, ma: pd.Series) -> pd.Series:
    """Return boolean Series: True where Close < MA."""
    c = validate_series(close, "close", min_periods=1)
    m = validate_series(ma, "ma", min_periods=1)
    validate_compatible_series((c, "close"), (m, "ma"))
    return (c < m).fillna(False)


def ma_pct_change(ma: pd.Series, period: int = 5) -> pd.Series:
    """
    Calculate moving average percentage change over N sessions:
    ((MA_t - MA_{t-n}) / MA_{t-n}) * 100
    """
    p = validate_period(period, "period")
    m = validate_series(ma, "ma", min_periods=p + 1)
    prev = m.shift(p)
    return ((m - prev) / prev.replace(0.0, np.nan)) * 100.0


def ma_slope(ma: pd.Series, period: int = 5) -> pd.Series:
    """
    Calculate ordinary least-squares slope of a moving average over a rolling window.
    Vectorized using standard OLS closed form:
        slope = sum((x - x_mean) * (y - y_mean)) / sum((x - x_mean)^2)
    """
    p = validate_period(period, "period", min_value=2)
    m = validate_series(ma, "ma", min_periods=p)

    x = np.arange(p, dtype=np.float64)
    x_mean = (p - 1.0) / 2.0
    x_dev = x - x_mean
    x_var = np.sum(x_dev ** 2)

    def _calc_slope(window: np.ndarray) -> float:
        if np.isnan(window).any():
            return np.nan
        y_dev = window - np.mean(window)
        return float(np.sum(x_dev * y_dev) / x_var)

    return m.rolling(window=p, min_periods=p).apply(_calc_slope, raw=True)


def ma_crossover(fast_ma: pd.Series, slow_ma: pd.Series) -> pd.Series:
    """
    Detect moving average crossovers without look-ahead bias.

    Returns
    -------
    pd.Series with values:
        +1 : Golden Cross (fast crosses strictly above slow on current bar)
        -1 : Death Cross  (fast crosses strictly below slow on current bar)
         0 : No crossover on current bar
    """
    f = validate_series(fast_ma, "fast_ma", min_periods=1)
    s = validate_series(slow_ma, "slow_ma", min_periods=1)
    validate_compatible_series((f, "fast_ma"), (s, "slow_ma"))

    above = f > s
    prev_above = above.shift(1, fill_value=False)

    cross = pd.Series(0, index=f.index, dtype=np.int32)
    cross[above & (~prev_above)] = 1
    cross[(~above) & prev_above] = -1
    return cross


def consecutive_rising(series: pd.Series, min_periods: int = 3) -> pd.Series:
    """
    Identify bars that have risen consecutively for at least min_periods sessions:
        Series_t > Series_{t-1} > ... > Series_{t-min_periods}
    Returns boolean Series.
    """
    mp = validate_period(min_periods, "min_periods")
    s = validate_series(series, "series", min_periods=mp)

    diff = s.diff()
    is_rising = (diff > 0).astype(int)

    # Rolling sum of is_rising equals min_periods when strictly rising for min_periods consecutive bars
    count = is_rising.rolling(window=mp, min_periods=mp).sum()
    return count == mp


def consecutive_falling(series: pd.Series, min_periods: int = 3) -> pd.Series:
    """
    Identify bars that have fallen consecutively for at least min_periods sessions:
        Series_t < Series_{t-1} < ... < Series_{t-min_periods}
    Returns boolean Series.
    """
    mp = validate_period(min_periods, "min_periods")
    s = validate_series(series, "series", min_periods=mp)

    diff = s.diff()
    is_falling = (diff < 0).astype(int)

    count = is_falling.rolling(window=mp, min_periods=mp).sum()
    return count == mp
