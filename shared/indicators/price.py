"""
shared/indicators/price.py
==========================
Price-action and candlestick morphological calculations.
Purely numerical computations without subjective trading signals.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.constants import DEFAULT_52W_PERIOD
from shared.utilities.validation import (
    validate_compatible_series,
    validate_period,
    validate_series,
)


def daily_pct_change(close: pd.Series) -> pd.Series:
    """Calculate 1-day percentage price change: ((Close_t - Close_{t-1}) / Close_{t-1}) * 100."""
    c = validate_series(close, "close", min_periods=2)
    return c.pct_change() * 100.0


def abs_price_change(close: pd.Series) -> pd.Series:
    """Calculate absolute point difference: Close_t - Close_{t-1}."""
    c = validate_series(close, "close", min_periods=2)
    return c.diff()


def pct_distance_from_ma(close: pd.Series, ma: pd.Series) -> pd.Series:
    """
    Calculate percentage distance of close from moving average:
        ((Close - MA) / MA) * 100
    """
    c = validate_series(close, "close", min_periods=1)
    m = validate_series(ma, "ma", min_periods=1)
    validate_compatible_series((c, "close"), (m, "ma"))
    return ((c - m) / m.replace(0.0, np.nan)) * 100.0


def distance_from_52w_high(
    high: pd.Series,
    close: pd.Series,
    period: int = DEFAULT_52W_PERIOD,
) -> pd.Series:
    """
    Calculate percentage distance from the 52-week (or N-period) rolling high:
        ((Close - Rolling_High) / Rolling_High) * 100
    A value of -3.0 means the close is 3% below the rolling high.
    """
    p = validate_period(period, "period")
    h = validate_series(high, "high", min_periods=p)
    c = validate_series(close, "close", min_periods=p)
    validate_compatible_series((h, "high"), (c, "close"))

    rolling_h = h.rolling(window=p, min_periods=p).max()
    return ((c - rolling_h) / rolling_h.replace(0.0, np.nan)) * 100.0


def distance_from_52w_low(
    low: pd.Series,
    close: pd.Series,
    period: int = DEFAULT_52W_PERIOD,
) -> pd.Series:
    """
    Calculate percentage distance above the 52-week (or N-period) rolling low:
        ((Close - Rolling_Low) / Rolling_Low) * 100
    A value of +25.0 means the close is 25% above the rolling low.
    """
    p = validate_period(period, "period")
    l = validate_series(low, "low", min_periods=p)
    c = validate_series(close, "close", min_periods=p)
    validate_compatible_series((l, "low"), (c, "close"))

    rolling_l = l.rolling(window=p, min_periods=p).min()
    return ((c - rolling_l) / rolling_l.replace(0.0, np.nan)) * 100.0


def previous_close(close: pd.Series, shift: int = 1) -> pd.Series:
    """Return historical close shifted by N sessions without look-ahead bias."""
    s = validate_period(shift, "shift")
    c = validate_series(close, "close", min_periods=1)
    return c.shift(s)


def gap_percentage(open_price: pd.Series, close_price: pd.Series) -> pd.Series:
    """
    Calculate opening gap percentage relative to previous day's close:
        ((Open_t - Close_{t-1}) / Close_{t-1}) * 100
    """
    o = validate_series(open_price, "open_price", min_periods=2)
    c = validate_series(close_price, "close_price", min_periods=2)
    validate_compatible_series((o, "open_price"), (c, "close_price"))

    prev_c = c.shift(1)
    return ((o - prev_c) / prev_c.replace(0.0, np.nan)) * 100.0


def daily_range(high: pd.Series, low: pd.Series) -> pd.Series:
    """Calculate absolute high-low candle range: High - Low."""
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    validate_compatible_series((h, "high"), (l, "low"))
    return h - l


def daily_range_percentage(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Calculate daily range as percentage of close: ((High - Low) / Close) * 100."""
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"))

    return ((h - l) / c.replace(0.0, np.nan)) * 100.0


def candle_body_percentage(
    open_price: pd.Series,
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
) -> pd.Series:
    """
    Calculate the real body size as a percentage of total candle range:
        (|Close - Open| / (High - Low)) * 100
    """
    o = validate_series(open_price, "open_price", min_periods=1)
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((o, "open_price"), (h, "high"), (l, "low"), (c, "close"))

    body = (c - o).abs()
    hl_span = h - l
    return (body / hl_span.replace(0.0, np.nan)) * 100.0


def upper_shadow(
    high: pd.Series,
    open_price: pd.Series,
    close: pd.Series,
) -> pd.Series:
    """
    Calculate upper wick/shadow length:
        High - max(Open, Close)
    """
    h = validate_series(high, "high", min_periods=1)
    o = validate_series(open_price, "open_price", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((h, "high"), (o, "open_price"), (c, "close"))

    body_top = pd.concat([o, c], axis=1).max(axis=1)
    return h - body_top


def lower_shadow(
    low: pd.Series,
    open_price: pd.Series,
    close: pd.Series,
) -> pd.Series:
    """
    Calculate lower wick/shadow length:
        min(Open, Close) - Low
    """
    l = validate_series(low, "low", min_periods=1)
    o = validate_series(open_price, "open_price", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    validate_compatible_series((l, "low"), (o, "open_price"), (c, "close"))

    body_bottom = pd.concat([o, c], axis=1).min(axis=1)
    return body_bottom - l
