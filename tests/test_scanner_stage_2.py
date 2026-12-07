"""
tests/test_scanner_stage_2.py
=============================
Unit tests for the Stage 2 Trend scanner plugin:
scanners/scanner_stage_2.py
"""

import numpy as np
import pandas as pd
import pytest

from core.scanner_loader import ScannerLoader
from scanners import scanner_stage_2 as s2


def _generate_synthetic_stock(
    n_days: int = 250,
    trend_type: str = "strong_uptrend",
    start_price: float = 100.0,
) -> pd.DataFrame:
    """Generate synthetic daily OHLCV data."""
    dates = pd.date_range("2024-01-01", periods=n_days, freq="D")
    
    if trend_type == "strong_uptrend":
        # Rapidly rising prices: SMA 50 > SMA 150 > SMA 200
        # Exponential curve so recent prices are much higher than past
        close_prices = [start_price * (1.003 ** i) for i in range(n_days)]
    elif trend_type == "downtrend":
        # Falling prices: SMA 50 < SMA 150 < SMA 200
        close_prices = [start_price * (0.997 ** i) for i in range(n_days)]
    elif trend_type == "sideways":
        # Flat prices around 100
        close_prices = [start_price + (i % 3) - 1.0 for i in range(n_days)]
    else:
        close_prices = [start_price for _ in range(n_days)]

    df = pd.DataFrame(
        {
            "open": close_prices,
            "high": [p * 1.01 for p in close_prices],
            "low": [p * 0.99 for p in close_prices],
            "close": close_prices,
            "adjusted_close": close_prices,
            "volume": [1_000_000 for _ in close_prices],
        },
        index=dates,
    )
    return df


def test_scanner_stage_2_metadata():
    """Verify scanner metadata complies with plugin contract."""
    assert s2.SCANNER_ID == "stage_2"
    assert s2.SCANNER_NAME == "Stage 2 Trend"
    assert s2.VERSION == "1.0.0"
    assert s2.REQUIRED_HISTORY_DAYS >= 200
    assert callable(s2.run)
    assert callable(s2.get_default_config)


def test_scanner_stage_2_discovery():
    """Verify scanner is discovered dynamically by ScannerLoader."""
    loader = ScannerLoader()
    discovered = loader.discover()
    ids = [meta.scanner_id for meta in discovered]
    assert "stage_2" in ids


def test_scanner_stage_2_matching_uptrend():
    """Verify strong uptrend stock matches Stage 2 condition."""
    df_uptrend = _generate_synthetic_stock(250, trend_type="strong_uptrend")
    df_downtrend = _generate_synthetic_stock(250, trend_type="downtrend")

    data = {
        "UPTREND.NS": df_uptrend,
        "DOWNTREND.NS": df_downtrend,
    }

    results = s2.run(data, config={"show_table": False})
    symbols = [r["symbol"] for r in results]

    assert "UPTREND.NS" in symbols
    assert "DOWNTREND.NS" not in symbols

    match = next(r for r in results if r["symbol"] == "UPTREND.NS")
    metrics = match["metrics"]
    assert metrics["sma_50"] > metrics["sma_150"] > metrics["sma_200"]
    assert metrics["diff_pct"] > 0
    assert metrics["close"] >= metrics["sma_50"]


def test_scanner_stage_2_short_history_excluded():
    """Stocks with fewer than required sessions must be safely excluded."""
    df_short = _generate_synthetic_stock(150, trend_type="strong_uptrend")
    data = {"SHORT.NS": df_short}

    results = s2.run(data, config={"show_table": False})
    assert len(results) == 0


def test_scanner_stage_2_uses_fixed_sma_periods_and_no_spread_filter():
    """Run-time config cannot change the fixed Stage 2 rules."""
    df_uptrend = _generate_synthetic_stock(250, trend_type="strong_uptrend")
    data = {"UPTREND.NS": df_uptrend}

    results = s2.run(
        data,
        config={
            "fast_period": 5,
            "mid_period": 10,
            "slow_period": 20,
            "min_diff_50_200_pct": 999.0,
            "show_table": False,
        },
    )
    assert len(results) == 1
    metrics = results[0]["metrics"]
    assert metrics["sma_50"] > metrics["sma_150"] > metrics["sma_200"]
    assert metrics["sma_200_trend_pct"] > 0


def test_scanner_stage_2_requires_the_200_sma_to_rise():
    """The SMA stack alone is insufficient when the 200 SMA has declined."""
    close_prices = [200.0] * 20 + [80.0] * 150 + [130.0] * 30 + [100.0] * 20
    dates = pd.date_range("2024-01-01", periods=len(close_prices), freq="D")
    df = pd.DataFrame({"close": close_prices}, index=dates)

    assert s2.run({"FALLING_200.NS": df}, config={"show_table": False}) == []


def test_scanner_stage_2_configuration_does_not_prompt():
    """Selecting Stage 2 goes straight on to the universe menu."""
    config = s2.configure_interactively()

    assert config["fast_period"] == 50
    assert config["mid_period"] == 150
    assert config["slow_period"] == 200
    assert config["require_sma200_trending_up"] is True


def test_scanner_stage_2_sorting():
    """Verify sorting options work correctly."""
    df1 = _generate_synthetic_stock(250, trend_type="strong_uptrend", start_price=100.0)
    df2 = _generate_synthetic_stock(250, trend_type="strong_uptrend", start_price=500.0)

    data = {"STOCK_B.NS": df2, "STOCK_A.NS": df1}

    # Alphabetical sorting
    res_alpha = s2.run(data, config={"sort_by": "symbol", "sort_ascending": True, "show_table": False})
    assert [r["symbol"] for r in res_alpha] == ["STOCK_A.NS", "STOCK_B.NS"]


def test_scanner_stage_2_empty_and_corrupt_data():
    """Verify robust handling of empty, None, or corrupt data."""
    data = {
        "EMPTY.NS": pd.DataFrame(),
        "CORRUPT.NS": pd.DataFrame({"dummy": [1, 2, 3]}),
    }
    results = s2.run(data, config={"show_table": False})
    assert results == []
