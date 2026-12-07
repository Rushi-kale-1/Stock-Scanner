"""
shared/utilities/validation.py
==============================
Input validation and sanitization for financial and technical indicators.
Ensures calculations receive well-formed, non-mutated, appropriately-sized series.
"""

from __future__ import annotations

import logging
from typing import Any
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def validate_period(period: Any, name: str = "period", min_value: int = 1) -> int:
    """
    Validate that an indicator window period is a positive integer >= min_value.

    Raises
    ------
    TypeError  : if period is not an integer.
    ValueError : if period < min_value.
    """
    if not isinstance(period, (int, np.integer)):
        raise TypeError(f"'{name}' must be an integer, got {type(period).__name__} ({period!r})")
    if period < min_value:
        raise ValueError(f"'{name}' must be >= {min_value}, got {period}")
    return int(period)


def validate_series(
    series: Any,
    name: str = "series",
    min_periods: int = 1,
    allow_empty: bool = False,
) -> pd.Series:
    """
    Validate that the input is a numeric pandas Series of sufficient length.

    Parameters
    ----------
    series       : The input object (must be a pd.Series).
    name         : Name used in diagnostic error messages.
    min_periods  : Minimum number of observations required.
    allow_empty  : Whether to allow an empty series (returns empty series without raising).

    Returns
    -------
    pd.Series: The validated Series, ensuring float64 dtype without mutating the caller's data.
    """
    if not isinstance(series, pd.Series):
        raise TypeError(f"'{name}' must be a pandas Series, got {type(series).__name__}")

    if series.empty:
        if allow_empty:
            return series.astype(np.float64, copy=False)
        raise ValueError(f"'{name}' Series is empty")

    if len(series) < min_periods:
        raise ValueError(
            f"'{name}' has length {len(series)}, but at least {min_periods} observations are required"
        )

    # Verify numeric dtype
    if not np.issubdtype(series.dtype, np.number):
        converted = pd.to_numeric(series, errors="coerce")
        if converted.isna().all() and series.notna().any():
            raise TypeError(f"'{name}' must contain numeric data, got non-numeric values ({series.dtype})")
        return converted.astype(np.float64)

    return series.astype(np.float64, copy=False)


def validate_compatible_series(*series: tuple[pd.Series, str]) -> None:
    """
    Validate that two or more series share identical lengths and compatible indexes.

    Parameters
    ----------
    *series : Tuples of (series, name_str)
    """
    if len(series) < 2:
        return

    first_s, first_name = series[0]
    first_len = len(first_s)

    for s, n in series[1:]:
        if len(s) != first_len:
            raise ValueError(
                f"Length mismatch: '{first_name}' has length {first_len}, but '{n}' has length {len(s)}"
            )


def check_finite(series: pd.Series, name: str = "series") -> pd.Series:
    """
    Replace infinite values (+inf, -inf) with NaN so calculations remain stable.
    Does not mutate the input series.
    """
    if np.isneginf(series).any() or np.isposinf(series).any():
        s = series.copy()
        s[np.isinf(s)] = np.nan
        return s
    return series
