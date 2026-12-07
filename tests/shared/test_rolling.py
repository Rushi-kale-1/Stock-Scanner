"""
tests/shared/test_rolling.py
Unit tests for rolling statistics and look-ahead bias exclusion.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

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


def test_rolling_high_low_basic():
    s = pd.Series([10.0, 20.0, 15.0, 30.0, 25.0])
    h = rolling_high(s, period=3)
    l = rolling_low(s, period=3)

    assert np.isnan(h.iloc[0])
    assert np.isnan(h.iloc[1])
    # window [10, 20, 15] -> max 20, min 10
    assert h.iloc[2] == 20.0
    assert l.iloc[2] == 10.0
    # window [20, 15, 30] -> max 30, min 15
    assert h.iloc[3] == 30.0
    assert l.iloc[3] == 15.0
    # window [15, 30, 25] -> max 30, min 15
    assert h.iloc[4] == 30.0
    assert l.iloc[4] == 15.0

    # Aliases
    assert rolling_max(s, period=3).equals(h)
    assert rolling_min(s, period=3).equals(l)


def test_rolling_lookahead_bias_exclusion():
    """
    Verify that exclude_current=True strictly excludes the current bar's value,
    shifting the reference window back by 1 session.
    """
    s = pd.Series([10.0, 12.0, 14.0, 100.0, 15.0])
    # When exclude_current=False, bar 3 has value 100.0, so rolling_high = 100.0
    h_inc = rolling_high(s, period=3, exclude_current=False)
    assert h_inc.iloc[3] == 100.0

    # When exclude_current=True, bar 3's window must be [10, 12, 14], so high is 14.0, NOT 100.0!
    h_exc = rolling_high(s, period=3, exclude_current=True)
    assert np.isnan(h_exc.iloc[0])
    assert np.isnan(h_exc.iloc[1])
    assert np.isnan(h_exc.iloc[2])
    assert h_exc.iloc[3] == 14.0
    # At bar 4, the window is [12, 14, 100] -> high is 100.0
    assert h_exc.iloc[4] == 100.0


def test_rolling_mean_sum_std():
    s = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0])
    r_sum = rolling_sum(s, period=3)
    r_mean = rolling_mean(s, period=3)
    r_std = rolling_std(s, period=3, ddof=1)

    # At bar 2: window [2, 4, 6] -> sum=12, mean=4
    assert r_sum.iloc[2] == 12.0
    assert r_mean.iloc[2] == 4.0
    # Sample std of [2, 4, 6] = 2.0
    assert pytest.approx(r_std.iloc[2], rel=1e-4) == 2.0

    # At bar 4: window [6, 8, 10] -> sum=24, mean=8
    assert r_sum.iloc[4] == 24.0
    assert r_mean.iloc[4] == 8.0


def test_rolling_median_and_percentile():
    s = pd.Series([10.0, 50.0, 20.0, 40.0, 30.0])
    med = rolling_median(s, period=3)
    p50 = rolling_percentile(s, period=3, percentile=50.0)

    # Window at bar 2: [10, 50, 20] -> sorted [10, 20, 50] -> median 20
    assert med.iloc[2] == 20.0
    assert p50.iloc[2] == 20.0

    # Window at bar 3: [50, 20, 40] -> sorted [20, 40, 50] -> median 40
    assert med.iloc[3] == 40.0

    p90 = rolling_percentile(s, period=5, percentile=90.0)
    assert not np.isnan(p90.iloc[-1])


def test_rolling_rank():
    # s = [10, 20, 30, 15, 40]
    s = pd.Series([10.0, 20.0, 30.0, 15.0, 40.0])
    rank = rolling_rank(s, period=3)

    # Window at bar 2: [10, 20, 30] -> latest 30 is max -> 3/3 = 1.0
    assert rank.iloc[2] == 1.0

    # Window at bar 3: [20, 30, 15] -> latest 15 is min -> 1/3 ~ 0.333
    assert pytest.approx(rank.iloc[3], rel=1e-3) == 1.0 / 3.0

    # Window at bar 4: [30, 15, 40] -> latest 40 is max -> 3/3 = 1.0
    assert rank.iloc[4] == 1.0


def test_rolling_zscore():
    s = pd.Series([10.0, 10.0, 10.0, 20.0, 10.0])
    z = rolling_zscore(s, period=3)

    # Window [10, 10, 10] has std = 0 -> nan
    assert np.isnan(z.iloc[2])

    # Window [10, 10, 20] -> mean = 13.333, std = sqrt((2*3.333^2 + 6.666^2)/2) = 5.7735
    # z = (20 - 13.333) / 5.7735 ~ 1.1547
    assert pytest.approx(z.iloc[3], rel=1e-3) == 1.1547


def test_rolling_validations():
    s = pd.Series([1.0, 2.0, 3.0])
    with pytest.raises(ValueError):
        rolling_high(s, period=0)

    with pytest.raises(ValueError):
        rolling_percentile(s, period=2, percentile=150.0)

    with pytest.raises(ValueError):
        rolling_percentile(s, period=2, percentile=-5.0)
