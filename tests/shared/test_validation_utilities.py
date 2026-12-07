"""
tests/shared/test_validation_utilities.py
Unit tests for validation, date parsing, normalization, and formatting utilities.
"""

from __future__ import annotations

import datetime
import numpy as np
import pandas as pd
import pytest

from shared.utilities.dates import parse_date, slice_by_dates, validate_date_window
from shared.utilities.formatting import format_metric, format_pct
from shared.utilities.normalization import rescale, zscore
from shared.utilities.validation import (
    check_finite,
    validate_compatible_series,
    validate_period,
    validate_series,
)


def test_validate_period():
    assert validate_period(14, "period") == 14
    with pytest.raises(TypeError):
        validate_period("20", "period")

    with pytest.raises(ValueError):
        validate_period(0, "period")

    with pytest.raises(ValueError):
        validate_period(-5, "period")

    with pytest.raises(TypeError):
        validate_period("not_a_number", "period")

    with pytest.raises(ValueError):
        validate_period(1, "period", min_value=2)


def test_validate_series():
    s = pd.Series([10.0, 20.0, 30.0])
    validated = validate_series(s, "test_s", min_periods=2)
    assert len(validated) == 3
    assert validated.dtype == np.float64

    # Non-series raises TypeError
    with pytest.raises(TypeError):
        validate_series([1, 2, 3], "test_list")  # type: ignore

    # Insufficient length raises ValueError
    with pytest.raises(ValueError):
        validate_series(s, "test_s", min_periods=5)

    # Empty series raises ValueError
    with pytest.raises(ValueError):
        validate_series(pd.Series([], dtype=float), "empty_s")

    # Non-numeric series raises TypeError
    with pytest.raises(TypeError):
        validate_series(pd.Series(["a", "b", "c"]), "str_s")


def test_validate_compatible_series():
    s1 = pd.Series([1.0, 2.0, 3.0])
    s2 = pd.Series([4.0, 5.0, 6.0])
    s3 = pd.Series([7.0, 8.0])

    # Should not raise for identical lengths
    validate_compatible_series((s1, "s1"), (s2, "s2"))

    # Should raise for mismatched lengths
    with pytest.raises(ValueError, match="Length mismatch"):
        validate_compatible_series((s1, "s1"), (s3, "s3"))


def test_check_finite():
    s = pd.Series([1.0, np.inf, 3.0, -np.inf, 5.0])
    clean = check_finite(s)
    assert np.isnan(clean.iloc[1])
    assert np.isnan(clean.iloc[3])
    assert clean.iloc[0] == 1.0
    assert clean.iloc[4] == 5.0
    # Original series not mutated
    assert np.isinf(s.iloc[1])


def test_dates_parsing_and_window():
    d = datetime.date(2025, 1, 15)
    dt = datetime.datetime(2025, 1, 15, 10, 30)
    ts = pd.Timestamp("2025-01-15")

    assert parse_date(d) == d
    assert parse_date(dt) == d
    assert parse_date(ts) == d
    assert parse_date("2025-01-15") == d
    assert parse_date("2025/01/15") == d
    assert parse_date("15-01-2025") == d
    assert parse_date("invalid") is None

    s_dt, e_dt = validate_date_window("2025-01-01", "2025-01-31")
    assert s_dt == datetime.date(2025, 1, 1)
    assert e_dt == datetime.date(2025, 1, 31)

    # Reversed dates raise ValueError
    with pytest.raises(ValueError, match="cannot be after end date"):
        validate_date_window("2025-02-01", "2025-01-01")


def test_slice_by_dates_variants():
    # Variant 1: DatetimeIndex
    dates = pd.date_range("2025-01-01", periods=10, freq="D")
    df_idx = pd.DataFrame({"close": range(10)}, index=dates)
    s_idx = slice_by_dates(df_idx, "2025-01-03", "2025-01-05")
    assert len(s_idx) == 3

    # Variant 2: 'date' string column
    df_col = pd.DataFrame({
        "date": [d.strftime("%Y-%m-%d") for d in dates],
        "close": range(10),
    })
    s_col = slice_by_dates(df_col, "2025-01-03", "2025-01-05")
    assert len(s_col) == 3

    # Empty DataFrame
    assert slice_by_dates(pd.DataFrame(), "2025-01-01", "2025-01-05").empty


def test_normalization():
    # zscore
    s = pd.Series([10.0, 20.0, 30.0, 40.0, 50.0])
    z = zscore(s)
    assert pytest.approx(z.mean(), abs=1e-6) == 0.0

    # Constant series
    const_s = pd.Series([5.0, 5.0, 5.0])
    z_const = zscore(const_s)
    assert (z_const == 0.0).all()

    # rescale
    scaled = rescale(s, min_val=0.0, max_val=100.0)
    assert scaled.min() == 0.0
    assert scaled.max() == 100.0

    scaled_const = rescale(const_s, min_val=10.0, max_val=20.0)
    assert (scaled_const == 10.0).all()


def test_formatting():
    assert format_metric(1234.5678, precision=2) == "1234.57"
    assert format_metric(50, prefix="₹", suffix=" Cr") == "₹50.00 Cr"
    assert format_metric(None) == "—"
    assert format_metric(float("nan")) == "—"
    assert format_metric(float("inf")) == "—"

    assert format_pct(5.2) == "+5.20%"
    assert format_pct(-3.14159) == "-3.14%"
    assert format_pct(0.0) == "+0.00%"
    assert format_pct(None) == "—"
    assert format_pct(float("nan")) == "—"
