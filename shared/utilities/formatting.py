"""
shared/utilities/formatting.py
==============================
Format numerical values, percentages, and metrics for terminal and report displays.
"""

from __future__ import annotations

import math
from typing import Any


def format_metric(val: Any, precision: int = 2, prefix: str = "", suffix: str = "") -> str:
    """Format a floating point or integer metric value safely."""
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return "—"
    try:
        f_val = float(val)
        return f"{prefix}{f_val:.{precision}f}{suffix}"
    except (TypeError, ValueError):
        return str(val)


def format_pct(val: Any, precision: int = 2) -> str:
    """Format a percentage value with sign."""
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return "—"
    try:
        f_val = float(val)
        return f"{f_val:+.{precision}f}%"
    except (TypeError, ValueError):
        return str(val)
