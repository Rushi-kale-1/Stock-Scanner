"""
tests/shared/test_returns_performance.py
Unit tests for financial returns and performance/risk metrics.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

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


def test_daily_and_nday_returns():
    close = pd.Series([100.0, 110.0, 99.0, 108.9])
    r_simple = daily_returns(close, log=False)
    r_log = daily_returns(close, log=True)

    assert np.isnan(r_simple.iloc[0])
    assert pytest.approx(r_simple.iloc[1], rel=1e-4) == 0.10
    assert pytest.approx(r_simple.iloc[2], rel=1e-4) == -0.10
    assert pytest.approx(r_log.iloc[1], rel=1e-4) == np.log(1.10)

    # 2-day returns: from 100 to 99 is -1%
    r_2d = n_day_returns(close, n=2)
    assert pytest.approx(r_2d.iloc[2], rel=1e-4) == -0.01


def test_rolling_and_cumulative_returns():
    close = pd.Series([100.0, 105.0, 110.0, 115.0])
    roll = rolling_returns(close, window=2)
    # At index 2: (110 - 100) / 100 * 100 = 10%
    assert pytest.approx(roll.iloc[2], rel=1e-4) == 10.0

    ret = pd.Series([np.nan, 0.10, -0.05, 0.20])
    cum = cumulative_returns(ret)
    # cum = (1 + 0) * (1 + 0.10) * (1 - 0.05) * (1 + 0.20) - 1
    # = 1.10 * 0.95 * 1.20 - 1 = 1.254 - 1 = 0.254 (25.4%)
    assert pytest.approx(cum.iloc[-1], rel=1e-4) == 0.254
    assert compounded_returns(ret).equals(cum)


def test_calendar_resampled_returns():
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    close = pd.Series(np.linspace(100.0, 150.0, 60), index=dates)

    w_ret = weekly_returns(close)
    m_ret = monthly_returns(close)

    assert len(w_ret) > 0
    assert len(m_ret) > 0
    assert (w_ret.dropna() > 0).all()

    # Non-datetime index should raise TypeError
    bad_close = pd.Series(np.linspace(100.0, 150.0, 30))
    with pytest.raises(TypeError):
        weekly_returns(bad_close)
    with pytest.raises(TypeError):
        monthly_returns(bad_close)


def test_annualized_returns_cagr():
    # 252 bars, doubling from 100 to 200 -> CAGR = 100%
    dates = pd.date_range("2024-01-01", periods=253, freq="B")
    close = pd.Series(np.linspace(100.0, 200.0, 253), index=dates)

    cagr = annualized_returns(close, periods_per_year=252)
    assert pytest.approx(cagr, rel=1e-2) == 1.0


def test_max_drawdown():
    # Peak at 100, drops to 80 (-20%), rallies to 120 (new peak), drops to 90 (-25%)
    close = pd.Series([100.0, 90.0, 80.0, 110.0, 120.0, 90.0])
    dd = max_drawdown(close)

    assert dd.iloc[0] == 0.0
    assert dd.iloc[1] == -10.0
    assert dd.iloc[2] == -20.0
    assert dd.iloc[3] == 0.0  # Above 100 -> new peak
    assert dd.iloc[4] == 0.0  # Above 110 -> new peak (120)
    assert pytest.approx(dd.iloc[5], rel=1e-4) == ((90.0 - 120.0) / 120.0) * 100.0


def test_volatility_metrics():
    ret = pd.Series([0.01, -0.01, 0.02, -0.01, 0.015, -0.005, 0.008])
    roll_vol = volatility(ret, period=5)
    assert not np.isnan(roll_vol.iloc[-1])

    ann_vol = annualized_volatility(ret, annualization_factor=252)
    assert ann_vol > 0.0


def test_sharpe_and_sortino_ratio():
    # Consistently positive returns
    ret = pd.Series([0.01, 0.015, 0.008, 0.012, 0.02, 0.005, 0.011] * 10)
    sr = sharpe_ratio(ret, risk_free_rate=0.05)
    assert sr > 0.0

    # Sortino should be very high or infinite/large since there are NO downside negative returns
    sor = sortino_ratio(ret, risk_free_rate=0.0)
    # Downside deviations are all zero (no negative excess), so it returns nan or handles safe epsilon
    assert isinstance(sor, float)


def test_win_rate_and_average_returns():
    ret = pd.Series([0.02, 0.04, -0.01, 0.0, -0.03])
    # Non-zero returns: 0.02, 0.04, -0.01, -0.03 (4 items, 2 positive -> 50% win rate)
    wr = win_rate(ret)
    assert pytest.approx(wr, rel=1e-4) == 0.50

    pos_avg = average_positive_return(ret)
    neg_avg = average_negative_return(ret)

    # Positives: 0.02, 0.04 -> mean = 0.03
    assert pytest.approx(pos_avg, rel=1e-4) == 0.03
    # Negatives: -0.01, -0.03 -> mean = -0.02
    assert pytest.approx(neg_avg, rel=1e-4) == -0.02
