"""
shared/statistics
=================
Statistical calculations, returns, performance ratios, and comparison operations.
"""

from shared.statistics.comparison import (
    absolute_difference,
    compare_date_range_extremes,
    equal,
    greater_than,
    greater_than_or_equal,
    less_than,
    less_than_or_equal,
    percentage_difference,
    percentage_distance,
    relative_difference,
)
from shared.statistics.performance import (
    annualized_volatility,
    average_negative_return,
    average_positive_return,
    max_drawdown,
    sharpe_ratio,
    sortino_ratio,
    volatility,
    win_rate,
)
from shared.statistics.returns import (
    annualized_returns,
    compounded_returns,
    cumulative_returns,
    daily_returns,
    monthly_returns,
    n_day_returns,
    rolling_returns,
    weekly_returns,
)
from shared.statistics.rolling import (
    rolling_high,
    rolling_low,
    rolling_max,
    rolling_mean,
    rolling_median,
    rolling_min,
    rolling_percentile,
    rolling_rank,
    rolling_std,
    rolling_sum,
    rolling_zscore,
)

__all__ = [
    # Rolling Statistics
    "rolling_high",
    "rolling_low",
    "rolling_max",
    "rolling_min",
    "rolling_mean",
    "rolling_sum",
    "rolling_std",
    "rolling_median",
    "rolling_percentile",
    "rolling_rank",
    "rolling_zscore",
    # Returns
    "daily_returns",
    "n_day_returns",
    "rolling_returns",
    "cumulative_returns",
    "compounded_returns",
    "weekly_returns",
    "monthly_returns",
    "annualized_returns",
    # Performance & Risk
    "max_drawdown",
    "volatility",
    "annualized_volatility",
    "sharpe_ratio",
    "sortino_ratio",
    "win_rate",
    "average_positive_return",
    "average_negative_return",
    # Comparisons
    "greater_than",
    "less_than",
    "greater_than_or_equal",
    "less_than_or_equal",
    "equal",
    "percentage_difference",
    "absolute_difference",
    "relative_difference",
    "percentage_distance",
    "compare_date_range_extremes",
]
