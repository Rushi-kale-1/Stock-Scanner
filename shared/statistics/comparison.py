"""
shared/statistics/comparison.py
===============================
Reusable price and statistical comparison functions.
Accepts scalars or pandas Series, allowing both point-in-time and vectorized comparisons.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any
import numpy as np
import pandas as pd

from shared.constants import FLOAT_COMPARISON_TOLERANCE
from shared.utilities.dates import slice_by_dates, validate_date_window


def greater_than(a: float | pd.Series, b: float | pd.Series) -> bool | pd.Series:
    """Return a > b."""
    return a > b


def less_than(a: float | pd.Series, b: float | pd.Series) -> bool | pd.Series:
    """Return a < b."""
    return a < b


def greater_than_or_equal(a: float | pd.Series, b: float | pd.Series) -> bool | pd.Series:
    """Return a >= b within numerical tolerance."""
    if isinstance(a, pd.Series) or isinstance(b, pd.Series):
        diff = a - b
        return (a >= b) | (diff.abs() < FLOAT_COMPARISON_TOLERANCE)
    return a >= b or math.isclose(a, b, rel_tol=FLOAT_COMPARISON_TOLERANCE, abs_tol=FLOAT_COMPARISON_TOLERANCE)


def less_than_or_equal(a: float | pd.Series, b: float | pd.Series) -> bool | pd.Series:
    """Return a <= b within numerical tolerance."""
    if isinstance(a, pd.Series) or isinstance(b, pd.Series):
        diff = a - b
        return (a <= b) | (diff.abs() < FLOAT_COMPARISON_TOLERANCE)
    return a <= b or math.isclose(a, b, rel_tol=FLOAT_COMPARISON_TOLERANCE, abs_tol=FLOAT_COMPARISON_TOLERANCE)


def equal(
    a: float | pd.Series,
    b: float | pd.Series,
    tolerance: float = FLOAT_COMPARISON_TOLERANCE,
) -> bool | pd.Series:
    """Check mathematical equality within configurable tolerance."""
    if isinstance(a, pd.Series) or isinstance(b, pd.Series):
        return (a - b).abs() <= tolerance
    return math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)


def percentage_difference(a: float | pd.Series, b: float | pd.Series) -> float | pd.Series:
    """
    Calculate directional percentage change from A to B:
        ((B - A) / A) * 100
    """
    if isinstance(a, (int, float, np.number)):
        if a == 0 or np.isnan(a):
            return float("nan")
        return float(((b - a) / a) * 100.0)

    # Pandas Series
    return ((b - a) / a.replace(0.0, np.nan)) * 100.0


def absolute_difference(a: float | pd.Series, b: float | pd.Series) -> float | pd.Series:
    """Calculate absolute difference: |B - A|."""
    return abs(b - a)


def relative_difference(a: float | pd.Series, b: float | pd.Series) -> float | pd.Series:
    """
    Calculate symmetric relative difference:
        |B - A| / ((|A| + |B|) / 2)
    """
    denom = (abs(a) + abs(b)) / 2.0
    if isinstance(denom, (int, float, np.number)):
        if denom == 0 or np.isnan(denom):
            return float("nan")
        return float(abs(b - a) / denom)
    return abs(b - a) / denom.replace(0.0, np.nan)


def percentage_distance(a: float | pd.Series, b: float | pd.Series) -> float | pd.Series:
    """Alias for percentage_difference."""
    return percentage_difference(a, b)


def compare_date_range_extremes(
    df: pd.DataFrame,
    range_a: tuple[date | str, date | str],
    range_b: tuple[date | str, date | str],
    metric_a: str = "lowest_low",
    metric_b: str = "lowest_low",
    operator: str = "<",
    min_pct: float | None = None,
    max_pct: float | None = None,
) -> dict[str, Any]:
    """
    Compare price extreme metrics between two date ranges on a stock DataFrame.

    Supported metrics:
    - "lowest_low", "highest_high", "lowest_open", "highest_open", "lowest_close", "highest_close"

    Supported operators:
    - "<", ">", "=", "==", "<=", ">="

    Returns
    -------
    dict with:
    - valid: bool
    - satisfied: bool
    - val_a, val_b: float
    - pct_diff: float
    - error: str
    """
    result = {
        "valid": False,
        "satisfied": False,
        "val_a": float("nan"),
        "val_b": float("nan"),
        "pct_diff": float("nan"),
        "error": "",
    }

    try:
        s_a, e_a = validate_date_window(range_a[0], range_a[1])
        s_b, e_b = validate_date_window(range_b[0], range_b[1])
    except Exception as exc:
        result["error"] = f"Date range error: {exc}"
        return result

    slice_a = slice_by_dates(df, s_a, e_a)
    slice_b = slice_by_dates(df, s_b, e_b)

    if slice_a.empty:
        result["error"] = f"No data in Range A [{s_a} to {e_a}]"
        return result
    if slice_b.empty:
        result["error"] = f"No data in Range B [{s_b} to {e_b}]"
        return result

    def _extract(slice_df: pd.DataFrame, metric_name: str) -> float:
        m = metric_name.lower().strip()
        if m in ("lowest_low", "min_low"):
            return float(slice_df["low"].min())
        if m in ("highest_high", "max_high"):
            return float(slice_df["high"].max())
        if m in ("lowest_open", "min_open"):
            return float(slice_df["open"].min())
        if m in ("highest_open", "max_open"):
            return float(slice_df["open"].max())
        if m in ("lowest_close", "min_close"):
            return float(slice_df["close"].min())
        if m in ("highest_close", "max_close"):
            return float(slice_df["close"].max())
        raise ValueError(f"Unknown metric name: {metric_name}")

    try:
        val_a = _extract(slice_a, metric_a)
        val_b = _extract(slice_b, metric_b)
    except Exception as exc:
        result["error"] = str(exc)
        return result

    if math.isnan(val_a) or math.isnan(val_b) or val_a <= 0 or val_b <= 0:
        result["error"] = f"Non-positive or NaN values (A={val_a}, B={val_b})"
        return result

    pct = percentage_difference(val_a, val_b)
    result["val_a"] = val_a
    result["val_b"] = val_b
    result["pct_diff"] = pct

    # Operator evaluation
    op = operator.strip()
    if op == "<":
        comp_ok = less_than(val_a, val_b)
    elif op == ">":
        comp_ok = greater_than(val_a, val_b)
    elif op in ("=", "=="):
        comp_ok = equal(val_a, val_b)
    elif op == "<=":
        comp_ok = less_than_or_equal(val_a, val_b)
    elif op == ">=":
        comp_ok = greater_than_or_equal(val_a, val_b)
    else:
        result["error"] = f"Unsupported operator: {operator}"
        return result

    pct_ok = True
    if min_pct is not None and pct < min_pct:
        pct_ok = False
    if max_pct is not None and pct > max_pct:
        pct_ok = False

    result["valid"] = True
    result["satisfied"] = bool(comp_ok and pct_ok)
    return result
