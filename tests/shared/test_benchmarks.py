"""
tests/shared/test_benchmarks.py
Performance benchmarks across dataset sizes:
- 500 bars (~2 years daily data)
- 2,000 bars (~8 years)
- 5,000 bars (~20 years)
- 10,000 bars
"""

from __future__ import annotations

import time
import numpy as np
import pandas as pd
import pytest

from shared.indicators.momentum import macd, rsi
from shared.indicators.moving_averages import ema, sma
from shared.indicators.volatility import atr, bollinger_bands
from shared.statistics.rolling import rolling_high, rolling_low


def _generate_synthetic_ohlcv(n_bars: int) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series, pd.Series]:
    np.random.seed(42)
    # Generate random walk price series
    returns = np.random.normal(0.0005, 0.015, n_bars)
    price = 100.0 * np.exp(np.cumsum(returns))

    high = price * (1.0 + np.abs(np.random.normal(0.005, 0.005, n_bars)))
    low = price * (1.0 - np.abs(np.random.normal(0.005, 0.005, n_bars)))
    open_p = low + (high - low) * np.random.uniform(0.1, 0.9, n_bars)
    close = low + (high - low) * np.random.uniform(0.1, 0.9, n_bars)
    volume = np.random.randint(10000, 500000, n_bars).astype(float)

    dates = pd.date_range("2010-01-01", periods=n_bars, freq="B")
    return (
        pd.Series(open_p, index=dates),
        pd.Series(high, index=dates),
        pd.Series(low, index=dates),
        pd.Series(close, index=dates),
        pd.Series(volume, index=dates),
    )


@pytest.mark.parametrize("n_bars", [500, 2000, 5000, 10000])
def test_benchmark_indicators(n_bars: int):
    open_p, high, low, close, volume = _generate_synthetic_ohlcv(n_bars)

    # 1. SMA (20 period)
    t0 = time.perf_counter()
    res_sma = sma(close, period=20)
    t_sma = time.perf_counter() - t0
    assert len(res_sma) == n_bars

    # 2. EMA (20 period)
    t0 = time.perf_counter()
    res_ema = ema(close, period=20)
    t_ema = time.perf_counter() - t0
    assert len(res_ema) == n_bars

    # 3. RSI (14 period)
    t0 = time.perf_counter()
    res_rsi = rsi(close, period=14)
    t_rsi = time.perf_counter() - t0
    assert len(res_rsi) == n_bars

    # 4. MACD (12, 26, 9)
    t0 = time.perf_counter()
    res_macd = macd(close)
    t_macd = time.perf_counter() - t0
    assert len(res_macd) == n_bars

    # 5. ATR (14 period)
    t0 = time.perf_counter()
    res_atr = atr(high, low, close, period=14)
    t_atr = time.perf_counter() - t0
    assert len(res_atr) == n_bars

    # 6. Bollinger Bands (20 period, 2.0 std)
    t0 = time.perf_counter()
    res_bb = bollinger_bands(close, period=20, num_std=2.0)
    t_bb = time.perf_counter() - t0
    assert len(res_bb) == n_bars

    # 7. Rolling High / Low (50 period)
    t0 = time.perf_counter()
    res_rh = rolling_high(high, period=50)
    res_rl = rolling_low(low, period=50)
    t_roll = time.perf_counter() - t0
    assert len(res_rh) == n_bars
    assert len(res_rl) == n_bars

    # All individual indicator operations should execute in under 50ms even for 10,000 bars
    # In vectorized numpy/pandas, typical times are 0.1ms to 2ms
    assert t_sma < 0.05, f"SMA took too long: {t_sma * 1000:.2f}ms"
    assert t_ema < 0.05, f"EMA took too long: {t_ema * 1000:.2f}ms"
    assert t_rsi < 0.05, f"RSI took too long: {t_rsi * 1000:.2f}ms"
    assert t_macd < 0.05, f"MACD took too long: {t_macd * 1000:.2f}ms"
    assert t_atr < 0.05, f"ATR took too long: {t_atr * 1000:.2f}ms"
    assert t_bb < 0.05, f"Bollinger Bands took too long: {t_bb * 1000:.2f}ms"
    assert t_roll < 0.05, f"Rolling High/Low took too long: {t_roll * 1000:.2f}ms"
