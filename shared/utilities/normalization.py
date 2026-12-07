"""
shared/utilities/normalization.py
=================================
Statistical normalization and scaling functions for price and indicator series.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from shared.constants import EPSILON


def zscore(series: pd.Series, ddof: int = 0) -> pd.Series:
    """Compute standard z-score normalization: (x - mean) / std."""
    mean = series.mean()
    std = series.std(ddof=ddof)
    if std == 0 or np.isnan(std):
        return pd.Series(0.0, index=series.index, dtype=np.float64)
    return (series - mean) / std


def rescale(series: pd.Series, min_val: float = 0.0, max_val: float = 1.0) -> pd.Series:
    """Rescale a series into the [min_val, max_val] interval."""
    s_min = series.min()
    s_max = series.max()
    span = s_max - s_min
    if span <= EPSILON or np.isnan(span):
        return pd.Series(min_val, index=series.index, dtype=np.float64)
    return min_val + ((series - s_min) / span) * (max_val - min_val)
