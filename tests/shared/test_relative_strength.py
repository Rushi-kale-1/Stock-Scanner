"""Minervini RS score / rating maths."""

import numpy as np
import pandas as pd

from shared.indicators.relative_strength import (
    MIN_SESSIONS, rate_against, rs_rating, rs_score, sorted_scores,
)


def test_score_weights_recent_quarter_double():
    c = np.ones(300)
    c[-1] = 2.0                     # doubled today: every look-back ratio is 2
    assert rs_score(c)[-1] == 2.0
    c = np.ones(300)
    c[-200:] = 1.5                  # jumped ~200 sessions ago: only the 252d ratio sees it
    assert np.isclose(rs_score(c)[-1], 0.8 * 1.0 + 0.2 * 1.5)
    c = np.ones(300)
    c[-60:] = 1.5                   # jumped inside the last quarter: every ratio sees it
    assert np.isclose(rs_score(c)[-1], 1.5)


def test_score_needs_63_sessions_and_reweights_short_history():
    c = np.linspace(100, 200, MIN_SESSIONS - 1)
    assert np.isnan(rs_score(c)).all()
    c = np.linspace(100, 200, 130)  # 63 and 126 available only
    s = rs_score(c)
    r63, r126 = c[-1] / c[-64], c[-1] / c[-127]
    assert np.isclose(s[-1], (0.4 * r63 + 0.2 * r126) / 0.6)


def test_rating_is_percentile_1_to_99():
    scores = pd.DataFrame([[1.0, 2.0, 3.0, np.nan], [np.nan, np.nan, 5.0, np.nan]])
    r = rs_rating(scores)
    assert r.iloc[0, :3].tolist() == [1.0, 50.0, 99.0]
    assert np.isnan(r.iloc[0, 3])
    assert r.iloc[1, 2] == 50.0      # a lone stock is neutral


def test_outside_stock_is_rated_against_universe():
    uni = np.array([[1.0, 2.0, 3.0, 4.0, 5.0]])
    srt, n = sorted_scores(uni)
    assert rate_against(np.array([0.5]), srt, n)[0] == 1.0
    assert rate_against(np.array([9.0]), srt, n)[0] == 99.0
    assert np.isclose(rate_against(np.array([3.5]), srt, n)[0], 1 + 98 * 3 / 4)
