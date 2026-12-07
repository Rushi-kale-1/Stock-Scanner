"""
shared/indicators/volatility.py
===============================
Volatility indicators for assessing price dispersion, range expansion, and uncertainty.

Implements:
- True Range (TR)
- Average True Range (ATR - Wilder's Smoothing)
- Bollinger Bands (Upper, Middle, Lower, Bandwidth, %B)
- Historical Volatility (Close-to-Close Annualized)
- Average Daily Range (ADR)
- Average True Range Percentage (ATR%)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.constants import TRADING_DAYS_PER_YEAR
from shared.indicators.moving_averages import sma
from shared.utilities.validation import (
    validate_compatible_series,
    validate_period,
    validate_series,
)


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """
    Calculate True Range (TR) for each bar.

    Formula:
        TR_t = max(
            High_t - Low_t,
            |High_t - Close_{t-1}|,
            |Low_t - Close_{t-1}|
        )
    For the first observation where Close_{t-1} is unavailable, TR = High - Low.
    """
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"))

    prev_close = c.shift(1)
    hl = h - l
    h_pc = (h - prev_close).abs()
    l_pc = (l - prev_close).abs()

    tr = pd.concat([hl, h_pc, l_pc], axis=1).max(axis=1)
    # Ensure first element is High - Low rather than NaN
    if not hl.empty and np.isnan(tr.iloc[0]):
        tr.iloc[0] = hl.iloc[0]

    return tr


def atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14,
) -> pd.Series:
    """
    Calculate Average True Range (ATR) using Wilder's smoothing.

    Formula:
        ATR_t = (ATR_{t-1} * (period - 1) + TR_t) / period
        Implemented via EWM with alpha = 1 / period and adjust=False.

    Parameters
    ----------
    high, low, close : pd.Series
    period           : int, default 14

    Returns
    -------
    pd.Series with initial `period - 1` values as NaN.
    """
    p = validate_period(period, "period")
    tr = true_range(high, low, close)

    # Wilder's smoothing of True Range
    res = tr.ewm(alpha=1.0 / p, adjust=False, min_periods=p).mean()
    return res


def bollinger_bands(
    close: pd.Series,
    period: int = 20,
    num_std: float = 2.0,
) -> pd.DataFrame:
    """
    Calculate Bollinger Bands.

    Formula:
        Middle Band = SMA(Close, period)
        StdDev      = Rolling Standard Deviation(Close, period)
        Upper Band  = Middle + num_std * StdDev
        Lower Band  = Middle - num_std * StdDev
        Bandwidth   = (Upper - Lower) / Middle * 100
        %B          = (Close - Lower) / (Upper - Lower)

    Parameters
    ----------
    close   : pd.Series
    period  : int, default 20
    num_std : float, default 2.0

    Returns
    -------
    pd.DataFrame with columns: ["upper", "middle", "lower", "bandwidth", "pct_b"]
    """
    p = validate_period(period, "period")
    c = validate_series(close, "close", min_periods=p)
    if num_std <= 0:
        raise ValueError(f"'num_std' must be positive, got {num_std}")

    middle = sma(c, period=p)
    rolling_std = c.rolling(window=p, min_periods=p).std()

    upper = middle + (num_std * rolling_std)
    lower = middle - (num_std * rolling_std)

    band_span = upper - lower
    bandwidth = (band_span / middle.replace(0.0, np.nan)) * 100.0
    pct_b = (c - lower) / band_span.replace(0.0, np.nan)

    return pd.DataFrame({
        "upper": upper,
        "middle": middle,
        "lower": lower,
        "bandwidth": bandwidth,
        "pct_b": pct_b,
    }, index=c.index)


def historical_volatility(
    close: pd.Series,
    period: int = 20,
    annualization_factor: int = TRADING_DAYS_PER_YEAR,
) -> pd.Series:
    """
    Calculate Annualized Historical Volatility (Close-to-Close).

    Formula:
        r_t = ln(Close_t / Close_{t-1})
        HV = std(r, period) * sqrt(annualization_factor) * 100
    """
    p = validate_period(period, "period")
    c = validate_series(close, "close", min_periods=p + 1)
    af = validate_period(annualization_factor, "annualization_factor")

    # Guard against non-positive prices in log returns
    safe_c = c.where(c > 0, np.nan)
    log_returns = np.log(safe_c / safe_c.shift(1))

    hv = log_returns.rolling(window=p, min_periods=p).std() * np.sqrt(af) * 100.0
    return hv


def average_daily_range(
    high: pd.Series,
    low: pd.Series,
    period: int = 20,
) -> pd.Series:
    """
    Calculate Average Daily Range (ADR) in absolute currency points.

    Formula:
        ADR = SMA(High - Low, period)
    """
    p = validate_period(period, "period")
    h = validate_series(high, "high", min_periods=p)
    l = validate_series(low, "low", min_periods=p)
    validate_compatible_series((h, "high"), (l, "low"))

    hl_range = h - l
    return hl_range.rolling(window=p, min_periods=p).mean()


# Alias for brevity
adr = average_daily_range


def atr_percentage(atr_val: pd.Series, close: pd.Series) -> pd.Series:
    """
    Calculate ATR as a percentage of close price: (ATR / Close) * 100.
    """
    a = validate_series(atr_val, "atr", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((a, "atr"), (c, "close"))

    return (a / c.replace(0.0, np.nan)) * 100.0
