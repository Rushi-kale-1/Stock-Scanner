"""
shared/statistics/performance.py
================================
Quantitative performance, risk, and drawdown metrics.
All calculations operate on returns or price series without embedded trade logic.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from shared.constants import EPSILON, TRADING_DAYS_PER_YEAR
from shared.utilities.validation import validate_period, validate_series


def max_drawdown(close: pd.Series) -> pd.Series:
    """
    Calculate drawdown percentage from the running peak.

    Formula:
        Peak_t = max(Close_0 ... Close_t)
        DD_t = ((Close_t - Peak_t) / Peak_t) * 100
    Returns a negative percentage (e.g. -15.4 means 15.4% below prior peak).
    """
    c = validate_series(close, "close", min_periods=1)
    running_max = c.cummax()
    return ((c - running_max) / running_max.replace(0.0, np.nan)) * 100.0


def volatility(returns: pd.Series, period: int = 20) -> pd.Series:
    """Calculate rolling sample standard deviation of returns."""
    p = validate_period(period, "period")
    r = validate_series(returns, "returns", min_periods=p)
    return r.rolling(window=p, min_periods=p).std()


def annualized_volatility(
    returns: pd.Series,
    annualization_factor: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """
    Calculate annualized sample volatility of historical returns.
    Formula: std(returns) * sqrt(annualization_factor) * 100
    """
    r = validate_series(returns, "returns", min_periods=2)
    af = validate_period(annualization_factor, "annualization_factor")
    clean = r.dropna()
    if len(clean) < 2:
        return float("nan")
    return float(clean.std() * np.sqrt(af) * 100.0)


def sharpe_ratio(
    returns: pd.Series,
    risk_free_rate: float = 0.0,
    annualization_factor: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """
    Calculate annualized Sharpe Ratio.

    Formula:
        Excess_Returns = Returns - (Risk_Free_Rate / annualization_factor)
        Sharpe = (mean(Excess_Returns) / std(Excess_Returns)) * sqrt(annualization_factor)

    Parameters
    ----------
    returns              : pd.Series (fractional returns, e.g. 0.01 for 1%)
    risk_free_rate       : float, annualized risk-free interest rate (e.g. 0.06 for 6%)
    annualization_factor : int, trading periods per year (default 252)
    """
    r = validate_series(returns, "returns", min_periods=2)
    af = validate_period(annualization_factor, "annualization_factor")
    clean = r.dropna()
    if len(clean) < 2:
        return float("nan")

    rf_per_period = risk_free_rate / af
    excess = clean - rf_per_period
    std_dev = excess.std()

    if std_dev <= EPSILON or np.isnan(std_dev):
        return float("nan")

    return float((excess.mean() / std_dev) * np.sqrt(af))


def sortino_ratio(
    returns: pd.Series,
    risk_free_rate: float = 0.0,
    annualization_factor: int = TRADING_DAYS_PER_YEAR,
) -> float:
    """
    Calculate annualized Sortino Ratio (penalizes only downside volatility).

    Formula:
        Excess = Returns - (rf / annualization_factor)
        Downside_Dev = sqrt(mean(min(0, Excess)^2))
        Sortino = (mean(Excess) / Downside_Dev) * sqrt(annualization_factor)
    """
    r = validate_series(returns, "returns", min_periods=2)
    af = validate_period(annualization_factor, "annualization_factor")
    clean = r.dropna()
    if len(clean) < 2:
        return float("nan")

    rf_per_period = risk_free_rate / af
    excess = clean - rf_per_period
    downside = excess.clip(upper=0.0)
    downside_dev = np.sqrt(np.mean(downside ** 2))

    if downside_dev <= EPSILON or np.isnan(downside_dev):
        return float("nan")

    return float((excess.mean() / downside_dev) * np.sqrt(af))


def win_rate(returns: pd.Series) -> float:
    """Calculate the fraction of positive return sessions: count(r > 0) / count(r != 0)."""
    r = validate_series(returns, "returns", min_periods=1)
    clean = r.dropna()
    non_zero = clean[clean != 0.0]
    if non_zero.empty:
        return float("nan")
    return float((non_zero > 0.0).sum() / len(non_zero))


def average_positive_return(returns: pd.Series) -> float:
    """Calculate the arithmetic mean of all strictly positive returns."""
    r = validate_series(returns, "returns", min_periods=1)
    clean = r.dropna()
    pos = clean[clean > 0.0]
    if pos.empty:
        return float("nan")
    return float(pos.mean())


def average_negative_return(returns: pd.Series) -> float:
    """Calculate the arithmetic mean of all strictly negative returns."""
    r = validate_series(returns, "returns", min_periods=1)
    clean = r.dropna()
    neg = clean[clean < 0.0]
    if neg.empty:
        return float("nan")
    return float(neg.mean())
