"""
shared/utilities
================
Validation, normalization, date handling, and formatting utilities.
"""

from shared.utilities.dates import parse_date, slice_by_dates, validate_date_window
from shared.utilities.formatting import format_metric, format_pct
from shared.utilities.normalization import rescale, zscore
from shared.utilities.validation import (
    check_finite,
    validate_compatible_series,
    validate_period,
    validate_series,
)

__all__ = [
    "validate_period",
    "validate_series",
    "validate_compatible_series",
    "check_finite",
    "parse_date",
    "validate_date_window",
    "slice_by_dates",
    "zscore",
    "rescale",
    "format_metric",
    "format_pct",
]
