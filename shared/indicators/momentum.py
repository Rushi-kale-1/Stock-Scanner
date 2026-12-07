"""
shared/indicators/momentum.py
=============================
Momentum indicators for identifying speed, rate of change, and reversal conditions.

Implements:
- Relative Strength Index (RSI - Wilder's smoothing)
- Moving Average Convergence Divergence (MACD)
- Rate of Change (ROC)
- Price Momentum
- Stochastic Oscillator (%K and %D)
- Williams %R
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.indicators.moving_averages import ema
from shared.utilities.validation import (
    validate_compatible_series,
    validate_period,
    validate_series,
)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """
    Calculate Relative Strength Index (RSI) using J. Welles Wilder's smoothing method.

    Formula:
        delta = close - close_{t-1}
        gain = max(delta, 0), loss = max(-delta, 0)
        avg_gain = Wilder_Smooth(gain, period)
        avg_loss = Wilder_Smooth(loss, period)
        RS = avg_gain / avg_loss
        RSI = 100 - (100 / (1 + RS))

    Parameters
    ----------
    close  : pd.Series
        Closing price series.
    period : int, default 14
        RSI calculation window.

    Returns
    -------
    pd.Series
        RSI values ranging [0, 100]. Initial `period` rows will be NaN.
    """
    p = validate_period(period, "period")
    c = validate_series(close, "close", min_periods=p + 1)

    delta = c.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)

    # Wilder's smoothing is an EMA with alpha = 1 / period (span = 2 * period - 1)
    # Using adjust=False replicates Wilder's recursive formula:
    # smooth_val_t = (smooth_val_{t-1} * (period - 1) + current_val) / period
    avg_gain = gain.ewm(alpha=1.0 / p, adjust=False, min_periods=p).mean()
    avg_loss = loss.ewm(alpha=1.0 / p, adjust=False, min_periods=p).mean()

    # Avoid zero division
    rs = avg_gain / avg_loss
    res = 100.0 - (100.0 / (1.0 + rs))

    # Boundary conditions when loss or gain is exactly zero
    res = res.mask(avg_loss == 0.0, 100.0)
    res = res.mask(avg_gain == 0.0, 0.0)

    # Mask initial period where calculation is not fully formed
    res.iloc[:p] = np.nan
    return res


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """
    Calculate Moving Average Convergence Divergence (MACD).

    Formula:
        MACD Line = EMA(close, fast) - EMA(close, slow)
        Signal Line = EMA(MACD Line, signal)
        Histogram = MACD Line - Signal Line

    Parameters
    ----------
    close  : pd.Series
        Closing price series.
    fast   : int, default 12
    slow   : int, default 26 (must be > fast)
    signal : int, default 9

    Returns
    -------
    pd.DataFrame
        Columns: ["macd", "signal", "histogram"]
    """
    f = validate_period(fast, "fast")
    s = validate_period(slow, "slow")
    sig = validate_period(signal, "signal")

    if f >= s:
        raise ValueError(f"'fast' ({f}) must be strictly less than 'slow' ({s})")

    c = validate_series(close, "close", min_periods=s)

    fast_ema = ema(c, period=f)
    slow_ema = ema(c, period=s)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line, period=sig)
    hist = macd_line - signal_line

    return pd.DataFrame({
        "macd": macd_line,
        "signal": signal_line,
        "histogram": hist,
    }, index=c.index)


def roc(close: pd.Series, period: int = 10) -> pd.Series:
    """
    Calculate Rate of Change (ROC).

    Formula:
        ROC_t = ((Close_t - Close_{t-period}) / Close_{t-period}) * 100
    """
    p = validate_period(period, "period")
    c = validate_series(close, "close", min_periods=p + 1)
    prev = c.shift(p)
    return ((c - prev) / prev) * 100.0


def momentum(close: pd.Series, period: int = 10) -> pd.Series:
    """
    Calculate Price Momentum (absolute point difference).

    Formula:
        Mom_t = Close_t - Close_{t-period}
    """
    p = validate_period(period, "period")
    c = validate_series(close, "close", min_periods=p + 1)
    return c - c.shift(p)


def stochastic(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    k_period: int = 14,
    d_period: int = 3,
    slowing: int = 1,
) -> pd.DataFrame:
    """
    Calculate Stochastic Oscillator (%K and %D).

    Formula:
        %K = ((Close - Lowest_Low(k_period)) / (Highest_High(k_period) - Lowest_Low(k_period))) * 100
        %D = SMA(%K, d_period)

    Parameters
    ----------
    high, low, close : pd.Series
    k_period         : int, lookback for price extremes (default 14)
    d_period         : int, smoothing window for %D (default 3)
    slowing          : int, smoothing for %K (default 1 = Fast Stochastic)

    Returns
    -------
    pd.DataFrame with columns: ["k", "d"]
    """
    kp = validate_period(k_period, "k_period")
    dp = validate_period(d_period, "d_period")
    sp = validate_period(slowing, "slowing")

    h = validate_series(high, "high", min_periods=kp)
    l = validate_series(low, "low", min_periods=kp)
    c = validate_series(close, "close", min_periods=kp)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"))

    lowest_low = l.rolling(window=kp, min_periods=kp).min()
    highest_high = h.rolling(window=kp, min_periods=kp).max()

    span = highest_high - lowest_low
    # Avoid zero division when high equals low over the window
    fast_k = ((c - lowest_low) / span.replace(0.0, np.nan)) * 100.0

    if sp > 1:
        k_line = fast_k.rolling(window=sp, min_periods=sp).mean()
    else:
        k_line = fast_k

    d_line = k_line.rolling(window=dp, min_periods=dp).mean()

    return pd.DataFrame({
        "k": k_line,
        "d": d_line,
    }, index=c.index)


def williams_r(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    period: int = 14,
) -> pd.Series:
    """
    Calculate Williams %R oscillator.

    Formula:
        %R = ((Highest_High(period) - Close) / (Highest_High(period) - Lowest_Low(period))) * -100

    Range: [-100, 0]
    """
    p = validate_period(period, "period")
    h = validate_series(high, "high", min_periods=p)
    l = validate_series(low, "low", min_periods=p)
    c = validate_series(close, "close", min_periods=p)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"))

    highest_high = h.rolling(window=p, min_periods=p).max()
    lowest_low = l.rolling(window=p, min_periods=p).min()

    span = highest_high - lowest_low
    res = ((highest_high - c) / span.replace(0.0, np.nan)) * -100.0
    return res
