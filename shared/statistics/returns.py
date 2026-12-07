"""
shared/statistics/returns.py
============================
Historical return calculations across various sampling frequencies.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.constants import TRADING_DAYS_PER_YEAR
from shared.utilities.validation import validate_period, validate_series


def daily_returns(close: pd.Series, log: bool = False) -> pd.Series:
    """
    Calculate 1-day historical returns.

    Parameters
    ----------
    close : pd.Series
    log   : bool, default False
        If True, calculates logarithmic returns ln(P_t / P_{t-1}).
        If False, calculates simple percentage returns (P_t - P_{t-1}) / P_{t-1}.
    """
    c = validate_series(close, "close", min_periods=2)
    if log:
        safe_c = c.where(c > 0, np.nan)
        return np.log(safe_c / safe_c.shift(1))
    return c.pct_change()


def n_day_returns(close: pd.Series, n: int = 5, log: bool = False) -> pd.Series:
    """Calculate N-session historical returns: (P_t - P_{t-n}) / P_{t-n}."""
    p = validate_period(n, "n")
    c = validate_series(close, "close", min_periods=p + 1)
    if log:
        safe_c = c.where(c > 0, np.nan)
        return np.log(safe_c / safe_c.shift(p))
    return c.pct_change(periods=p)


def rolling_returns(close: pd.Series, window: int = 20) -> pd.Series:
    """
    Calculate rolling N-session percentage returns:
        ((Close_t - Close_{t-window}) / Close_{t-window}) * 100
    """
    p = validate_period(window, "window")
    c = validate_series(close, "close", min_periods=p + 1)
    prev = c.shift(p)
    return ((c - prev) / prev.replace(0.0, np.nan)) * 100.0


def cumulative_returns(returns: pd.Series) -> pd.Series:
    """
    Calculate compounded cumulative wealth index starting from base 1.0.
    Formula: cumprod(1 + returns) - 1.0
    """
    r = validate_series(returns, "returns", min_periods=1)
    clean_r = r.fillna(0.0)
    return (1.0 + clean_r).cumprod() - 1.0


def compounded_returns(returns: pd.Series) -> pd.Series:
    """Alias for cumulative_returns."""
    return cumulative_returns(returns)


def weekly_returns(close: pd.Series) -> pd.Series:
    """
    Resample daily prices to weekly closes (ending Friday) and calculate weekly returns.
    Requires DatetimeIndex.
    """
    c = validate_series(close, "close", min_periods=5)
    if not isinstance(c.index, pd.DatetimeIndex):
        raise TypeError("weekly_returns requires a Series with pd.DatetimeIndex")
    weekly_close = c.resample("W-FRI").last().dropna()
    return weekly_close.pct_change()


def monthly_returns(close: pd.Series) -> pd.Series:
    """
    Resample daily prices to monthly closes and calculate monthly returns.
    Requires DatetimeIndex.
    """
    c = validate_series(close, "close", min_periods=20)
    if not isinstance(c.index, pd.DatetimeIndex):
        raise TypeError("monthly_returns requires a Series with pd.DatetimeIndex")
    monthly_close = c.resample("ME").last().dropna()
    return monthly_close.pct_change()


def annualized_returns(
    close: pd.Series,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """
    Calculate Compound Annual Growth Rate (CAGR).

    Formula:
        CAGR = (End_Value / Start_Value) ** (periods_per_year / total_observations) - 1
    """
    c = validate_series(close, "close", min_periods=2)
    clean = c.dropna()
    if len(clean) < 2:
        return float("nan")

    start_val = clean.iloc[0]
    end_val = clean.iloc[-1]
    n_bars = len(clean) - 1

    if start_val <= 0 or end_val <= 0:
        return float("nan")

    years = n_bars / periods_per_year
    if years <= 0:
        return float("nan")

    return float((end_val / start_val) ** (1.0 / years) - 1.0)
