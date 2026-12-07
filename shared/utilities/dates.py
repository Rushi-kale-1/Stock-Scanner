"""
shared/utilities/dates.py
=========================
Date parsing, window validation, and DataFrame slicing utilities.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
import pandas as pd


def parse_date(val: Any) -> date | None:
    """Parse various date representations to a datetime.date object."""
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, pd.Timestamp):
        return val.date()
    if isinstance(val, str):
        cleaned = val.strip()
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
    return None


def validate_date_window(start: Any, end: Any) -> tuple[date, date]:
    """
    Validate that start and end dates form a proper, chronological window.

    Raises
    ------
    ValueError: if dates are invalid or start > end.
    """
    s_dt = parse_date(start)
    if s_dt is None:
        raise ValueError(f"Invalid start date: {start!r}")

    e_dt = parse_date(end)
    if e_dt is None:
        raise ValueError(f"Invalid end date: {end!r}")

    if s_dt > e_dt:
        raise ValueError(f"Start date ({s_dt}) cannot be after end date ({e_dt})")

    return s_dt, e_dt


def slice_by_dates(df: pd.DataFrame, start: date | str, end: date | str) -> pd.DataFrame:
    """
    Slice a DataFrame between start and end date inclusive.
    Supports DataFrames with pd.DatetimeIndex or a 'date' column.
    """
    if df.empty:
        return pd.DataFrame()

    s_dt, e_dt = validate_date_window(start, end)
    start_ts = pd.Timestamp(s_dt)
    end_ts = pd.Timestamp(e_dt) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)

    if isinstance(df.index, pd.DatetimeIndex):
        return df.loc[(df.index >= start_ts) & (df.index <= end_ts)]

    if "date" in df.columns:
        col = df["date"]
        if not pd.api.types.is_datetime64_any_dtype(col):
            s_str = s_dt.isoformat()
            e_str = e_dt.isoformat()
            mask = (col.astype(str) >= s_str) & (col.astype(str) <= e_str)
            return df[mask]
        else:
            return df[(col >= start_ts) & (col <= end_ts)]

    return pd.DataFrame()
