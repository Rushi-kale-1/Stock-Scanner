"""Pure-logic tests for chart maths and the watchlist store (no GUI needed)."""

import numpy as np
import pytest

pytest.importorskip("PySide6")

from ui import watchlist
from ui.chart import ema, heikin_ashi, moving_average, resample, sma


def test_sma_matches_manual_average():
    out = sma(np.array([1.0, 2, 3, 4, 5]), 3)
    assert np.isnan(out[:2]).all()
    assert out[2:].tolist() == [2.0, 3.0, 4.0]


def test_sma_period_longer_than_data_is_all_nan():
    assert np.isnan(sma(np.array([1.0, 2.0]), 5)).all()


def test_ema_needs_full_period_and_dispatch():
    vals = np.arange(1.0, 11)
    out = moving_average(vals, "EMA", 4)
    assert np.isnan(out[:3]).all() and not np.isnan(out[3])
    assert np.allclose(moving_average(vals, "SMA", 4), sma(vals, 4), equal_nan=True)
    assert np.allclose(out, ema(vals, 4), equal_nan=True)


def test_heikin_ashi_first_bar():
    o, h, l, c = (np.array([10.0, 11]), np.array([12.0, 13]), np.array([9.0, 10]), np.array([11.0, 12]))
    ho, hh, hl, hc = heikin_ashi(o, h, l, c)
    assert ho[0] == 10.5 and hc[0] == 10.5
    assert (hh >= np.maximum(ho, hc)).all() and (hl <= np.minimum(ho, hc)).all()


def test_weekly_and_monthly_resample():
    dates = [f"2026-01-{d:02d}" for d in (5, 6, 7, 8, 9, 12, 13)]   # Mon-Fri, then Mon-Tue
    d = {"dates": dates, "open": list(range(1, 8)), "high": [x + 1 for x in range(1, 8)],
         "low": [x - 1 for x in range(1, 8)], "close": [x + 0.5 for x in range(1, 8)], "volume": [10] * 7}
    w = resample(d, "W")
    assert len(w) == 2
    assert w.iloc[0]["open"] == 1 and w.iloc[0]["close"] == 5.5 and w.iloc[0]["volume"] == 50
    assert len(resample(d, "M")) == 1


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(watchlist, "PATH", tmp_path / "watchlists.json")
    return watchlist.WatchStore()


def test_watchlist_add_remove_toggle(store):
    assert store.add("TCS.NS") is True
    assert store.add("TCS.NS") is False                     # no duplicates
    assert watchlist.symbols(watchlist.DEFAULT_NAME) == ["TCS.NS"]
    assert store.toggle("TCS.NS") is False
    assert watchlist.symbols(watchlist.DEFAULT_NAME) == []


def test_watchlist_lists_rename_delete(store):
    assert store.create("Swing") and store.active() == "Swing"
    assert not store.create("Swing")
    store.add("INFY.NS")
    assert store.rename("Swing", "Breakouts") and watchlist.symbols("Breakouts") == ["INFY.NS"]
    assert store.delete("Breakouts") and store.active() == watchlist.DEFAULT_NAME
    assert not store.delete(watchlist.DEFAULT_NAME)          # last list can't be deleted
