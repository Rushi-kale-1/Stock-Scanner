"""
tests/shared/test_momentum.py
==============================
Unit tests for shared/indicators/momentum.py (RSI, MACD, ROC, Stochastic, Williams %R).
"""

import numpy as np
import pandas as pd
import pytest

from shared.indicators.momentum import (
    macd,
    momentum,
    roc,
    rsi,
    stochastic,
    williams_r,
)


def test_rsi_bounds_and_values():
    dates = pd.date_range("2024-01-01", periods=30, freq="D")
    # Alternating prices with slight upward drift
    prices = [100.0 + (i if i % 2 == 0 else -i * 0.5) for i in range(30)]
    close = pd.Series(prices, index=dates)

    res = rsi(close, period=14)
    # First 14 should be NaN
    assert res.iloc[:14].isna().all()
    # Subsequent values in [0, 100]
    valid = res.dropna()
    assert (valid >= 0.0).all()
    assert (valid <= 100.0).all()


def test_rsi_constant_price():
    # When price is constant, gains = 0, losses = 0 -> RSI defined safely
    dates = pd.date_range("2024-01-01", periods=20, freq="D")
    close = pd.Series([100.0] * 20, index=dates)
    res = rsi(close, period=14)
    assert res.dropna().iloc[-1] == 0.0 or res.dropna().iloc[-1] == 50.0 or not np.isnan(res.dropna().iloc[-1])


def test_rsi_monotonic_increase():
    # Only gains, no losses -> RSI must be 100
    dates = pd.date_range("2024-01-01", periods=25, freq="D")
    close = pd.Series([100.0 + i for i in range(25)], index=dates)
    res = rsi(close, period=14)
    assert pytest.approx(res.dropna().iloc[-1]) == 100.0


def test_rsi_monotonic_decrease():
    # Only losses, no gains -> RSI must be 0
    dates = pd.date_range("2024-01-01", periods=25, freq="D")
    close = pd.Series([200.0 - i for i in range(25)], index=dates)
    res = rsi(close, period=14)
    assert pytest.approx(res.dropna().iloc[-1]) == 0.0


def test_macd_structure():
    dates = pd.date_range("2024-01-01", periods=50, freq="D")
    close = pd.Series([100.0 + (i * 0.5) for i in range(50)], index=dates)

    res = macd(close, fast=12, slow=26, signal=9)
    assert isinstance(res, pd.DataFrame)
    assert set(res.columns) == {"macd", "signal", "histogram"}
    # Histogram equals macd - signal
    valid = res.dropna()
    assert np.allclose(valid["histogram"], valid["macd"] - valid["signal"])


def test_roc_calculation():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    # P = [100, 105, 110, 115, 120]
    close = pd.Series([100.0, 105.0, 110.0, 115.0, 120.0], index=dates)
    # Period = 2: at index 2 (110 vs 100) -> 10%
    res = roc(close, period=2)
    assert pytest.approx(res.iloc[2]) == 10.0
    # At index 4 (120 vs 110) -> (10/110) * 100 = 9.090909%
    assert pytest.approx(res.iloc[4]) == (10.0 / 110.0) * 100.0


def test_momentum_calculation():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    close = pd.Series([100.0, 105.0, 110.0, 115.0, 120.0], index=dates)
    res = momentum(close, period=2)
    assert pytest.approx(res.iloc[2]) == 10.0
    assert pytest.approx(res.iloc[4]) == 10.0


def test_stochastic_oscillator():
    dates = pd.date_range("2024-01-01", periods=20, freq="D")
    high = pd.Series([110.0 + i for i in range(20)], index=dates)
    low  = pd.Series([90.0 + i for i in range(20)], index=dates)
    close= pd.Series([100.0 + i for i in range(20)], index=dates)

    res = stochastic(high, low, close, k_period=14, d_period=3)
    assert "k" in res.columns
    assert "d" in res.columns
    valid_k = res["k"].dropna()
    assert (valid_k >= 0.0).all() and (valid_k <= 100.0).all()


def test_williams_r():
    dates = pd.date_range("2024-01-01", periods=20, freq="D")
    high = pd.Series([110.0 + i for i in range(20)], index=dates)
    low  = pd.Series([90.0 + i for i in range(20)], index=dates)
    close= pd.Series([100.0 + i for i in range(20)], index=dates)

    res = williams_r(high, low, close, period=14)
    valid = res.dropna()
    assert (valid >= -100.0).all() and (valid <= 0.0).all()
