"""
shared/statistics/rolling.py
============================
Optimized rolling window statistical calculations.

Supports optional exclusion of the current observation via `exclude_current=True`
(achieved by applying a 1-bar historical shift) to prevent look-ahead bias
when evaluating breakout levels, stop losses, or prior ranges.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.utilities.validation import validate_period, validate_series


def _prepare_series(series: pd.Series, period: int, exclude_current: bool) -> tuple[pd.Series, int]:
    p = validate_period(period, "period")
    s = validate_series(series, "series", min_periods=p if not exclude_current else p + 1)
    if exclude_current:
        s = s.shift(1)
    return s, p


def rolling_high(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """Calculate rolling maximum value over a window."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).max()


def rolling_low(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """Calculate rolling minimum value over a window."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).min()


# Aliases
rolling_max = rolling_high
rolling_min = rolling_low


def rolling_mean(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """Calculate rolling arithmetic mean."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).mean()


def rolling_sum(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """Calculate rolling sum."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).sum()


def rolling_std(
    series: pd.Series,
    period: int = 20,
    ddof: int = 1,
    exclude_current: bool = False,
) -> pd.Series:
    """Calculate rolling sample standard deviation."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).std(ddof=ddof)


def rolling_median(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """Calculate rolling 50th percentile (median)."""
    s, p = _prepare_series(series, period, exclude_current)
    return s.rolling(window=p, min_periods=p).median()


def rolling_percentile(
    series: pd.Series,
    period: int = 20,
    percentile: float = 50.0,
    exclude_current: bool = False,
) -> pd.Series:
    """
    Calculate rolling arbitrary percentile [0.0, 100.0].
    """
    if not (0.0 <= percentile <= 100.0):
        raise ValueError(f"'percentile' must be between 0.0 and 100.0, got {percentile}")
    s, p = _prepare_series(series, period, exclude_current)
    q = percentile / 100.0
    return s.rolling(window=p, min_periods=p).quantile(q)


def rolling_rank(series: pd.Series, period: int = 20, exclude_current: bool = False) -> pd.Series:
    """
    Calculate the percentile rank of the latest value relative to its rolling window [0.0 to 1.0].
    """
    s, p = _prepare_series(series, period, exclude_current)

    def _rank(window: np.ndarray) -> float:
        val = window[-1]
        return float(np.sum(window <= val) / len(window))

    return s.rolling(window=p, min_periods=p).apply(_rank, raw=True)


def rolling_zscore(
    series: pd.Series,
    period: int = 20,
    ddof: int = 1,
    exclude_current: bool = False,
) -> pd.Series:
    """
    Calculate rolling z-score: (value - rolling_mean) / rolling_std.
    """
    s, p = _prepare_series(series, period, exclude_current)
    r_mean = s.rolling(window=p, min_periods=p).mean()
    r_std = s.rolling(window=p, min_periods=p).std(ddof=ddof)
    return (s - r_mean) / r_std.replace(0.0, np.nan)
