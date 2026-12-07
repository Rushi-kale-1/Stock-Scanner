"""
shared/indicators
=================
Centralized, optimized technical analysis indicator library.
"""

from shared.indicators.momentum import (
    macd,
    momentum,
    roc,
    rsi,
    stochastic,
    williams_r,
)
from shared.indicators.moving_averages import (
    cma,
    compare_moving_averages,
    ema,
    sliding_window_sma,
    sma,
    vwma,
    wma,
)
from shared.indicators.price import (
    abs_price_change,
    candle_body_percentage,
    daily_pct_change,
    daily_range,
    daily_range_percentage,
    distance_from_52w_high,
    distance_from_52w_low,
    gap_percentage,
    lower_shadow,
    pct_distance_from_ma,
    previous_close,
    upper_shadow,
)
from shared.indicators.trend import (
    consecutive_falling,
    consecutive_rising,
    ma_crossover,
    ma_pct_change,
    ma_slope,
    price_above_ma,
    price_below_ma,
)
from shared.indicators.volatility import (
    adr,
    atr,
    atr_percentage,
    average_daily_range,
    bollinger_bands,
    historical_volatility,
    true_range,
)
from shared.indicators.volume import (
    accumulation_distribution,
    average_volume,
    money_flow_index,
    obv,
    relative_volume,
    volume_ratio,
    vwap,
)

__all__ = [
    # Moving Averages
    "sma",
    "sliding_window_sma",
    "ema",
    "wma",
    "vwma",
    "cma",
    "compare_moving_averages",
    # Momentum
    "rsi",
    "macd",
    "roc",
    "momentum",
    "stochastic",
    "williams_r",
    # Volatility
    "true_range",
    "atr",
    "bollinger_bands",
    "historical_volatility",
    "average_daily_range",
    "atr_percentage",
    # Volume
    "average_volume",
    "relative_volume",
    "volume_ratio",
    "obv",
    "accumulation_distribution",
    "money_flow_index",
    "vwap",
    # Trend
    "price_above_ma",
    "price_below_ma",
    "ma_slope",
    "ma_pct_change",
    "ma_crossover",
    "consecutive_rising",
    "consecutive_falling",
    # Price
    "daily_pct_change",
    "abs_price_change",
    "pct_distance_from_ma",
    "distance_from_52w_high",
    "distance_from_52w_low",
    "previous_close",
    "gap_percentage",
    "daily_range",
    "daily_range_percentage",
    "candle_body_percentage",
    "upper_shadow",
    "lower_shadow",
]
