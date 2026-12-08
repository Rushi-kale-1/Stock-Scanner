"""
shared/indicators/relative_strength.py
======================================
Minervini / IBD-style Relative Strength (RS) rating, 1-99.

Score    = 0.4 * (C / C[-63]) + 0.2 * (C / C[-126]) + 0.2 * (C / C[-189]) + 0.2 * (C / C[-252])
Rating   = percentile rank (1-99) of that score across the whole universe, per day.

A stock with a short history uses the look-backs it has, re-weighted to sum to 1
(at least 63 sessions are required). Everything is vectorised over a
(sessions x symbols) matrix, so the full 5-year history of ~750 stocks is rated
in a few tens of milliseconds.

Stocks outside the ranking universe are rated against the universe's own score
distribution (``rate_against``) without disturbing the universe's ranks.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# (look-back in trading sessions, weight): most recent quarter counts double.
RS_PERIODS: tuple[tuple[int, float], ...] = ((63, 0.4), (126, 0.2), (189, 0.2), (252, 0.2))
MIN_SESSIONS = RS_PERIODS[0][0] + 1


def rs_score(close) -> np.ndarray:
    """Weighted price-ratio score. Accepts (T,) or (T, N); returns the same shape (NaN = not enough data).

    Works in place on a handful of full-size buffers, so a 30-year x 1000-stock matrix stays cheap."""
    c = np.asarray(close, dtype=float)
    one_d = c.ndim == 1
    if one_d:
        c = c[:, None]
    t = c.shape[0]
    num = np.zeros_like(c)
    den = np.zeros_like(c)
    must = np.zeros(c.shape, dtype=bool)                  # the 63-session ratio is mandatory
    with np.errstate(divide="ignore", invalid="ignore"):
        for k, (p, w) in enumerate(RS_PERIODS):
            if t <= p:
                continue
            r = c[p:] / c[:-p]
            ok = np.isfinite(r) & (r > 0)
            r[~ok] = 0.0
            r *= w
            num[p:] += r
            np.add(den[p:], w, out=den[p:], where=ok)
            if k == 0:
                must[p:] = ok
            del r, ok
        valid = must & (den > 0)
        np.divide(num, den, out=num, where=valid)
    num[~valid] = np.nan
    return num[:, 0] if one_d else num


def rs_rating(scores: pd.DataFrame) -> pd.DataFrame:
    """Percentile-rank each row (day) of a (T x N) score frame into a 1-99 rating."""
    rank = scores.rank(axis=1, method="average")
    n = scores.notna().sum(axis=1)
    denom = (n - 1).where(n > 1)                           # NaN when a day has < 2 ranked stocks
    out = 1.0 + 98.0 * rank.sub(1.0, axis=0).div(denom, axis=0)
    lone = (n == 1).to_numpy()[:, None] & scores.notna().to_numpy()
    return out.mask(lone, 50.0).clip(1.0, 99.0)       # a lone stock is neutral


def sorted_scores(scores: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-day ascending scores (NaN last) and the count of valid scores — input to ``rate_against``."""
    s = np.sort(np.asarray(scores, dtype=float), axis=1)
    return s, np.isfinite(s).sum(axis=1)


def rate_against(score: np.ndarray, uni_sorted: np.ndarray, uni_n: np.ndarray) -> np.ndarray:
    """1-99 rating of one stock's daily scores against the universe distribution of the same days."""
    out = np.full(len(score), np.nan)
    for i, s in enumerate(score):
        n = int(uni_n[i])
        if n < 2 or not np.isfinite(s):
            continue
        pos = np.searchsorted(uni_sorted[i, :n], s)          # universe stocks scoring below
        out[i] = 1.0 + 98.0 * min(pos, n - 1) / (n - 1)
    return out
