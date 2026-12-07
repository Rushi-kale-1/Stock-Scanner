"""
shared
======
Centralized quantitative, technical analysis, and financial calculation library
for the Indian Stock Screener application.

Modules:
- `shared.indicators`: Moving averages, momentum, volatility, volume, trend, and price indicators.
- `shared.statistics`: Rolling statistics, returns, risk/performance metrics, and comparison utilities.
- `shared.utilities`: Input validation, dates, formatting, and scaling helpers.
- `shared.constants`: Financial market and default numerical constants.
"""

from shared import constants, indicators, statistics, utilities

__all__ = [
    "constants",
    "indicators",
    "statistics",
    "utilities",
]
