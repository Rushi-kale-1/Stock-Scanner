# Central Technical Analysis and Financial Calculation Library (`shared/`)

A centralized, vectorized, high-performance quantitative calculation library for the modular Indian Stock Screener application.

This library eliminates calculation duplication across screening plugins, guarantees zero look-ahead bias, preserves DataFrame and Series indexing, and provides sub-millisecond execution times across thousands of historical bars.

---

## 1. Directory Structure

```
shared/
│
├── __init__.py               # Top-level namespace exports
├── constants.py              # Financial constants, tolerances, defaults
│
├── indicators/               # Core technical indicators (Vectorized NumPy/Pandas)
│   ├── __init__.py
│   ├── moving_averages.py    # SMA, EMA, WMA, VWMA, CMA, MA comparisons
│   ├── momentum.py           # RSI (Wilder's smoothing), MACD, ROC, Stochastic, Williams %R
│   ├── volatility.py         # ATR, True Range, Bollinger Bands, Historical Volatility, ADR
│   ├── volume.py             # Volume MA, Relative Volume, OBV, A/D Line, MFI, VWAP
│   ├── trend.py              # Price vs MA, MA slope (OLS), Crossovers, Consecutive rising/falling
│   └── price.py              # % Change, 52-week High/Low distance, Gaps, Candle morphology
│
├── statistics/               # Quantitative & financial statistics
│   ├── __init__.py
│   ├── rolling.py            # Rolling High/Low/Mean/Sum/Std/Median/Percentile/Rank/Z-Score
│   ├── returns.py            # Daily, N-day, Rolling, Cumulative, Weekly, Monthly, CAGR
│   ├── performance.py        # Max Drawdown, Annualized Volatility, Sharpe, Sortino, Win Rate
│   └── comparison.py         # Operators, Percentage/Relative Difference, Date-range extremes
│
└── utilities/                # Helper utilities and data guards
    ├── __init__.py
    ├── validation.py         # Input validation, period checks, index compatibility
    ├── dates.py              # Date parsing, window validation, DataFrame slicing
    ├── normalization.py      # Z-score normalization, min-max rescaling
    └── formatting.py         # Metric and percentage string formatting for terminal display
```

---

## 2. Indicator & Calculation Reference Table

### Moving Averages (`shared.indicators.moving_averages`)
| Function | Parameters | Returns | Mathematical Formulation | Warm-Up Period |
| :--- | :--- | :--- | :--- | :--- |
| `sma` | `series`, `period=20` | `pd.Series` | Rolling arithmetic mean: `rolling(p).mean()` | `period - 1` |
| `ema` | `series`, `period=20` | `pd.Series` | Exponential moving average: `ewm(span=p, adjust=False).mean()` | `period - 1` |
| `wma` | `series`, `period=20` | `pd.Series` | Linearly weighted moving average with weights `1..p` | `period - 1` |
| `vwma` | `close`, `volume`, `period=20` | `pd.Series` | `rolling_sum(close * volume, p) / rolling_sum(volume, p)` | `period - 1` |
| `cma` | `series` | `pd.Series` | Cumulative running average: `series.expanding().mean()` | `0` |
| `compare_moving_averages` | `short_ma`, `long_ma` | `pd.DataFrame` | Spread, spread %, is_above, bullish_cross, bearish_cross | `0` |

### Momentum Indicators (`shared.indicators.momentum`)
| Function | Parameters | Returns | Mathematical Formulation | Warm-Up Period |
| :--- | :--- | :--- | :--- | :--- |
| `rsi` | `close`, `period=14` | `pd.Series` | J. Welles Wilder's exact smoothing: `ewm(alpha=1/period)` | `period` |
| `macd` | `close`, `fast=12`, `slow=26`, `signal=9` | `pd.DataFrame` | `macd_line`, `signal_line`, `histogram` | `slow + signal` |
| `roc` | `close`, `period=12` | `pd.Series` | Rate of Change: `((Close_t - Close_{t-p}) / Close_{t-p}) * 100` | `period` |
| `momentum` | `close`, `period=10` | `pd.Series` | Absolute price difference: `Close_t - Close_{t-p}` | `period` |
| `stochastic` | `high`, `low`, `close`, `k_period=14`, `d_period=3` | `pd.DataFrame` | Fast `%K` and smoothed `%D` moving average | `k_period` |
| `williams_r` | `high`, `low`, `close`, `period=14` | `pd.Series` | `((Highest_High - Close) / (Highest_High - Lowest_Low)) * -100` | `period` |

### Volatility Indicators (`shared.indicators.volatility`)
| Function | Parameters | Returns | Mathematical Formulation | Warm-Up Period |
| :--- | :--- | :--- | :--- | :--- |
| `true_range` | `high`, `low`, `close` | `pd.Series` | `max(H - L, |H - C_{t-1}|, |L - C_{t-1}|)` | `1` |
| `atr` | `high`, `low`, `close`, `period=14` | `pd.Series` | Wilder's smoothed True Range: `ewm(alpha=1/period)` | `period` |
| `bollinger_bands` | `close`, `period=20`, `num_std=2.0` | `pd.DataFrame` | `upper`, `middle`, `lower`, `bandwidth`, `pct_b` | `period - 1` |
| `historical_volatility` | `close`, `period=20`, `annualized=True` | `pd.Series` | Sample standard deviation of log returns $\times \sqrt{252}$ | `period` |
| `average_daily_range` | `high`, `low`, `period=14` | `pd.Series` | Simple rolling mean of daily high-low ranges | `period - 1` |

### Volume Indicators (`shared.indicators.volume`)
| Function | Parameters | Returns | Mathematical Formulation | Warm-Up Period |
| :--- | :--- | :--- | :--- | :--- |
| `average_volume` | `volume`, `period=20` | `pd.Series` | Rolling arithmetic mean of volume: `rolling(p).mean()` | `period - 1` |
| `relative_volume` | `volume`, `period=20` | `pd.Series` | Ratio of current volume to average volume: `volume / average_volume` | `period - 1` |
| `obv` | `close`, `volume` | `pd.Series` | On-Balance Volume running cumulative direction sum | `0` |
| `accumulation_distribution` | `high`, `low`, `close`, `volume` | `pd.Series` | Chaikin A/D cumulative money flow volume line | `0` |
| `money_flow_index` | `high`, `low`, `close`, `volume`, `period=14` | `pd.Series` | Volume-weighted RSI of typical price: `(H + L + C) / 3` | `period` |
| `vwap` | `high`, `low`, `close`, `volume` | `pd.Series` | Cumulative volume-weighted average price | `0` |

### Trend & Price Metrics (`shared.indicators.trend` & `shared.indicators.price`)
| Function | Parameters | Returns | Description |
| :--- | :--- | :--- | :--- |
| `price_above_ma` | `close`, `ma` | `pd.Series[bool]` | Vectorized boolean mask: `Close > MA` |
| `price_below_ma` | `close`, `ma` | `pd.Series[bool]` | Vectorized boolean mask: `Close < MA` |
| `ma_slope` | `ma`, `period=5` | `pd.Series[float]` | Vectorized ordinary least squares (OLS) linear slope |
| `ma_crossover` | `fast_ma`, `slow_ma` | `pd.Series[int]` | `+1` = Golden Cross, `-1` = Death Cross, `0` = Neutral |
| `distance_from_52w_high`| `high`, `close`, `period=252` | `pd.Series[float]` | `((Close - Rolling_High) / Rolling_High) * 100` |
| `distance_from_52w_low` | `low`, `close`, `period=252` | `pd.Series[float]` | `((Close - Rolling_Low) / Rolling_Low) * 100` |
| `gap_percentage` | `open_price`, `close` | `pd.Series[float]` | `((Open_t - Close_{t-1}) / Close_{t-1}) * 100` |
| `candle_body_percentage`| `open`, `high`, `low`, `close` | `pd.Series[float]` | `(|Close - Open| / (High - Low)) * 100` |
| `upper_shadow` / `lower_shadow` | `high`, `low`, `open`, `close` | `pd.Series[float]` | Upper / lower candlestick wick absolute length |

### Rolling & Performance Statistics (`shared.statistics.*`)
| Function | Parameters | Returns | Description |
| :--- | :--- | :--- | :--- |
| `rolling_high` / `rolling_low` | `series`, `period`, `exclude_current` | `pd.Series` | Rolling extrema; `exclude_current=True` prevents lookahead bias |
| `rolling_rank` / `rolling_zscore` | `series`, `period`, `exclude_current` | `pd.Series` | Rolling percentile rank [0..1] and rolling standard score |
| `daily_returns` / `n_day_returns` | `close`, `n`, `log=False` | `pd.Series` | Simple percentage or logarithmic price returns |
| `cumulative_returns` | `returns` | `pd.Series` | Wealth index compounding: `cumprod(1 + r) - 1.0` |
| `annualized_returns` | `close`, `periods_per_year=252` | `float` | Compound Annual Growth Rate (CAGR) |
| `max_drawdown` | `close` | `pd.Series[float]` | Percentage drawdown relative to all-time cumulative peak |
| `sharpe_ratio` / `sortino_ratio`| `returns`, `risk_free_rate` | `float` | Annualized risk-adjusted return ratios |
| `percentage_difference` | `a`, `b` (scalars or Series) | `float | pd.Series`| Directional percentage change `((B - A) / A) * 100` |
| `compare_date_range_extremes`| `df`, `range_a`, `range_b`, `metric` | `dict` | Evaluates comparison conditions across two date windows |

---

## 3. Performance Benchmarks

All indicators are implemented using vectorized NumPy arrays and Pandas rolling/exponential primitives. No pure-Python loops or nested iterations are used.

### Benchmark Results (MacBook / Apple Silicon, Single Thread)

| Dataset Size | Historical Span | SMA (20) | EMA (20) | RSI (14) | MACD (12,26,9) | ATR (14) | BB (20,2) | Rolling H/L |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **500 bars** | ~2 years | **0.04 ms** | **0.04 ms** | **0.53 ms** | **0.20 ms** | **0.34 ms** | **0.29 ms** | **0.08 ms** |
| **2,000 bars** | ~8 years | **0.05 ms** | **0.04 ms** | **0.53 ms** | **0.21 ms** | **0.39 ms** | **0.32 ms** | **0.09 ms** |
| **5,000 bars** | ~20 years | **0.05 ms** | **0.05 ms** | **0.55 ms** | **0.24 ms** | **0.53 ms** | **0.36 ms** | **0.16 ms** |
| **10,000 bars** | ~40 years | **0.08 ms** | **0.06 ms** | **0.60 ms** | **0.29 ms** | **0.76 ms** | **0.44 ms** | **0.29 ms** |

*All key indicators execute in under **1 millisecond** even for 10,000 daily bars, allowing a universe of 500 stocks to be scanned in a fraction of a second.*

---

## 4. Best Practices for Scanner Developers

### A. Preventing Look-Ahead Bias
When screening for breakout setups (e.g. today's close breaking above a 20-day high or stop loss breaches), never include the current bar in the historical comparison window. Pass `exclude_current=True`:

```python
from shared.statistics.rolling import rolling_high

# INCORRECT: Current bar is included in the window, so High can never exceed rolling_high!
resistance = rolling_high(df["high"], period=20, exclude_current=False)

# CORRECT: Current bar is excluded via 1-session shift (t-20 to t-1).
resistance = rolling_high(df["high"], period=20, exclude_current=True)
is_breakout = df["close"].iloc[-1] > resistance.iloc[-1]
```

### B. Index and Dtype Preservation
All functions in `shared/` strictly preserve the input Series index (including `pd.DatetimeIndex`) and maintain `float64` dtypes. Return objects can be directly attached back to the stock's DataFrame or compared against other columns.

### C. Reusing Intermediate Calculations
Avoid re-calculating the same moving average or ATR multiple times in a screening loop. Compute each indicator once per symbol:

```python
from shared.indicators.moving_averages import sma
from shared.indicators.volatility import atr

# Efficient: Compute once per stock DataFrame
ma20 = sma(df["close"], 20)
ma50 = sma(df["close"], 50)
volatility_atr = atr(df["high"], df["low"], df["close"], 14)
```

---

## 5. Usage Example: Building a Screener Plugin

Here is how a new scanner imports and uses functions directly from `shared/`:

```python
from typing import Any
import pandas as pd
from shared.indicators.moving_averages import sma, compare_moving_averages
from shared.indicators.momentum import rsi
from shared.indicators.volume import relative_volume
from shared.statistics.rolling import rolling_high

SCANNER_ID = "momentum_breakout"
SCANNER_NAME = "Momentum Breakout Scanner"
VERSION = "1.0.0"
REQUIRED_HISTORY_DAYS = 50

def run(data: dict[str, pd.DataFrame], config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    results = []
    
    for symbol, df in data.items():
        if df is None or len(df) < REQUIRED_HISTORY_DAYS:
            continue
            
        close = df["close"]
        high = df["high"]
        volume = df["volume"]
        
        # 1. Moving Average Trend
        ma20 = sma(close, 20)
        ma50 = sma(close, 50)
        ma_comp = compare_moving_averages(ma20, ma50)
        
        # 2. RSI Momentum
        rsi_series = rsi(close, period=14)
        
        # 3. Volume Surge
        rvol = relative_volume(volume, period=20)
        
        # 4. 20-day High Breakout (Zero look-ahead bias)
        prior_20d_high = rolling_high(high, period=20, exclude_current=True)
        
        # Condition Check on the latest bar
        latest_c = close.iloc[-1]
        if (
            ma_comp["is_above"].iloc[-1]
            and rsi_series.iloc[-1] > 55.0
            and rvol.iloc[-1] > 1.5
            and latest_c > prior_20d_high.iloc[-1]
        ):
            results.append({
                "symbol": symbol,
                "signal_date": str(df.index[-1].date()) if hasattr(df.index[-1], "date") else str(df["date"].iloc[-1]),
                "metrics": {
                    "close": latest_c,
                    "rsi": float(rsi_series.iloc[-1]),
                    "rvol": float(rvol.iloc[-1]),
                    "breakout_level": float(prior_20d_high.iloc[-1]),
                },
                "notes": "20-day breakout with RSI > 55 and Volume > 1.5x",
            })
            
    return results
```

---

## 6. Testing

The shared library includes a comprehensive unit test suite in `tests/shared/`:
- `test_moving_averages.py`
- `test_momentum.py`
- `test_volatility.py`
- `test_volume.py`
- `test_trend_price.py`
- `test_rolling.py`
- `test_returns_performance.py`
- `test_comparison.py`
- `test_validation_utilities.py`
- `test_benchmarks.py`

Run the test suite with:
```bash
.venv/bin/pytest tests/shared/ -v
```
