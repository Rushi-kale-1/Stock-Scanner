"""
shared/constants.py
===================
Shared numerical and market constants for the technical analysis library.
"""

from __future__ import annotations

# Annualization factors for daily data (NSE trading sessions per year)
TRADING_DAYS_PER_YEAR = 252

# Default indicator parameter constants
DEFAULT_RSI_PERIOD = 14
DEFAULT_MACD_FAST = 12
DEFAULT_MACD_SLOW = 26
DEFAULT_MACD_SIGNAL = 9

DEFAULT_BB_PERIOD = 20
DEFAULT_BB_NUM_STD = 2.0

DEFAULT_ATR_PERIOD = 14
DEFAULT_STOCH_K_PERIOD = 14
DEFAULT_STOCH_D_PERIOD = 3
DEFAULT_WILLIAMS_PERIOD = 14
DEFAULT_MFI_PERIOD = 14

DEFAULT_VOLUME_PERIOD = 20
DEFAULT_52W_PERIOD = 252

# Common moving average periods in trading and quantitative research
COMMON_MA_PERIODS: list[int] = [5, 10, 20, 50, 100, 150, 200]

# Numerical tolerance for zero division and floating-point comparisons
EPSILON = 1e-12
FLOAT_COMPARISON_TOLERANCE = 1e-5
