"""
shared/indicators/volume.py
===========================
Volume-based technical indicators and participation metrics.

Implements:
- Average Volume
- Relative Volume (RVOL)
- Volume Ratio
- On-Balance Volume (OBV)
- Accumulation/Distribution Line (A/D)
- Money Flow Index (MFI)
- Cumulative Volume Weighted Average Price (VWAP)
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.utilities.validation import (
    validate_compatible_series,
    validate_period,
    validate_series,
)


def average_volume(volume: pd.Series, period: int = 20) -> pd.Series:
    """
    Calculate Simple Moving Average of Volume.
    """
    p = validate_period(period, "period")
    v = validate_series(volume, "volume", min_periods=p)
    return v.rolling(window=p, min_periods=p).mean()


def relative_volume(volume: pd.Series, avg_volume: pd.Series) -> pd.Series:
    """
    Calculate Relative Volume (RVOL): Volume / Average_Volume.
    A value of 2.0 indicates trading at 200% of average volume.
    """
    v = validate_series(volume, "volume", min_periods=1)
    av = validate_series(avg_volume, "avg_volume", min_periods=1)
    validate_compatible_series((v, "volume"), (av, "avg_volume"))

    return v / av.replace(0.0, np.nan)


def volume_ratio(current_volume: pd.Series, avg_volume: pd.Series) -> pd.Series:
    """
    Alias / synonym for relative volume: current_volume / avg_volume.
    """
    return relative_volume(current_volume, avg_volume)


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """
    Calculate On-Balance Volume (OBV).

    Formula:
        direction = +1 if close > close_{t-1}
                    -1 if close < close_{t-1}
                     0 if close == close_{t-1}
        OBV_t = OBV_{t-1} + (direction * volume_t)
    """
    c = validate_series(close, "close", min_periods=1)
    v = validate_series(volume, "volume", min_periods=1)
    validate_compatible_series((c, "close"), (v, "volume"))

    diff = c.diff()
    direction = pd.Series(0.0, index=c.index)
    direction[diff > 0] = 1.0
    direction[diff < 0] = -1.0
    # First bar direction defaults to 0
    direction.iloc[0] = 0.0

    obv_flow = direction * v
    return obv_flow.cumsum()


def accumulation_distribution(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
) -> pd.Series:
    """
    Calculate Accumulation/Distribution (A/D) Line.

    Formula:
        CLV (Close Location Value) = ((Close - Low) - (High - Close)) / (High - Low)
        Money Flow Volume = CLV * Volume
        A/D Line = Cumulative Sum(Money Flow Volume)
    """
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    v = validate_series(volume, "volume", min_periods=1)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"), (v, "volume"))

    hl_span = h - l
    clv = ((c - l) - (h - c)) / hl_span.replace(0.0, np.nan)
    # When High == Low, CLV is defined as 0
    clv = clv.fillna(0.0)

    mfv = clv * v
    return mfv.cumsum()


def money_flow_index(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
    period: int = 14,
) -> pd.Series:
    """
    Calculate Money Flow Index (MFI).

    Formula:
        Typical Price (TP) = (High + Low + Close) / 3
        Raw Money Flow = TP * Volume
        Positive Flow = RMF if TP > TP_{t-1} else 0
        Negative Flow = RMF if TP < TP_{t-1} else 0
        Money Ratio = sum(Positive Flow, period) / sum(Negative Flow, period)
        MFI = 100 - (100 / (1 + Money Ratio))
    """
    p = validate_period(period, "period")
    h = validate_series(high, "high", min_periods=p + 1)
    l = validate_series(low, "low", min_periods=p + 1)
    c = validate_series(close, "close", min_periods=p + 1)
    v = validate_series(volume, "volume", min_periods=p + 1)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"), (v, "volume"))

    tp = (h + l + c) / 3.0
    tp_diff = tp.diff()
    rmf = tp * v

    pos_flow = pd.Series(0.0, index=tp.index)
    neg_flow = pd.Series(0.0, index=tp.index)

    pos_flow[tp_diff > 0] = rmf[tp_diff > 0]
    neg_flow[tp_diff < 0] = rmf[tp_diff < 0]

    pos_mf = pos_flow.rolling(window=p, min_periods=p).sum()
    neg_mf = neg_flow.rolling(window=p, min_periods=p).sum()

    mr = pos_mf / neg_mf.replace(0.0, np.nan)
    mfi = 100.0 - (100.0 / (1.0 + mr))

    # Boundary handling when neg_mf is zero
    mfi = mfi.mask(neg_mf == 0.0, 100.0)
    mfi = mfi.mask(pos_mf == 0.0, 0.0)
    return mfi


def vwap(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
) -> pd.Series:
    """
    Calculate Cumulative Volume-Weighted Average Price (VWAP) over the supplied daily dataset.

    Note: This is cumulative daily VWAP across the provided historical period,
    not intraday reset VWAP (since daily bars are supplied).

    Formula:
        Typical Price = (High + Low + Close) / 3
        VWAP = cumsum(Typical Price * Volume) / cumsum(Volume)
    """
    h = validate_series(high, "high", min_periods=1)
    l = validate_series(low, "low", min_periods=1)
    c = validate_series(close, "close", min_periods=1)
    v = validate_series(volume, "volume", min_periods=1)
    validate_compatible_series((h, "high"), (l, "low"), (c, "close"), (v, "volume"))

    tp = (h + l + c) / 3.0
    cum_pv = (tp * v).cumsum()
    cum_vol = v.cumsum()

    return cum_pv / cum_vol.replace(0.0, np.nan)
