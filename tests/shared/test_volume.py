"""
tests/shared/test_volume.py
===========================
Unit tests for shared/indicators/volume.py (Average Volume, RVOL, OBV, A/D, MFI, VWAP).
"""

import numpy as np
import pandas as pd
import pytest

from shared.indicators.volume import (
    accumulation_distribution,
    average_volume,
    money_flow_index,
    obv,
    relative_volume,
    volume_ratio,
    vwap,
)


def test_average_and_relative_volume():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    volume = pd.Series([1000.0, 2000.0, 3000.0, 4000.0, 5000.0], index=dates)

    avg_v = average_volume(volume, period=3)
    # At index 2: (1000+2000+3000)/3 = 2000.0
    assert pytest.approx(avg_v.iloc[2]) == 2000.0

    rvol = relative_volume(volume, avg_v)
    # At index 2: 3000 / 2000 = 1.5
    assert pytest.approx(rvol.iloc[2]) == 1.5

    vratio = volume_ratio(volume, avg_v)
    pd.testing.assert_series_equal(rvol, vratio)


def test_obv():
    dates = pd.date_range("2024-01-01", periods=4, freq="D")
    close  = pd.Series([10.0, 12.0, 11.0, 13.0], index=dates)
    volume = pd.Series([100.0, 200.0, 150.0, 300.0], index=dates)

    # Bar 0: OBV = 0
    # Bar 1: Up (+200) -> 200
    # Bar 2: Down (-150) -> 50
    # Bar 3: Up (+300) -> 350
    res = obv(close, volume)
    assert pytest.approx(res.iloc[0]) == 0.0
    assert pytest.approx(res.iloc[1]) == 200.0
    assert pytest.approx(res.iloc[2]) == 50.0
    assert pytest.approx(res.iloc[3]) == 350.0


def test_accumulation_distribution():
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    # Bar 0: High=10, Low=8, Close=9 (Midpoint) -> CLV = 0 -> MFV = 0
    # Bar 1: High=12, Low=10, Close=12 (Top) -> CLV = +1 -> MFV = volume
    high = pd.Series([10.0, 12.0], index=dates)
    low  = pd.Series([8.0, 10.0], index=dates)
    close= pd.Series([9.0, 12.0], index=dates)
    vol  = pd.Series([1000.0, 500.0], index=dates)

    ad = accumulation_distribution(high, low, close, vol)
    assert pytest.approx(ad.iloc[0]) == 0.0
    assert pytest.approx(ad.iloc[1]) == 500.0


def test_money_flow_index():
    dates = pd.date_range("2024-01-01", periods=25, freq="D")
    high = pd.Series([110.0 + i for i in range(25)], index=dates)
    low  = pd.Series([90.0 + i for i in range(25)], index=dates)
    close= pd.Series([100.0 + i for i in range(25)], index=dates)
    vol  = pd.Series([1000.0 for _ in range(25)], index=dates)

    m = money_flow_index(high, low, close, vol, period=14)
    valid = m.dropna()
    assert (valid >= 0.0).all() and (valid <= 100.0).all()


def test_vwap():
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    high = pd.Series([10.0, 20.0], index=dates)
    low  = pd.Series([10.0, 20.0], index=dates)
    close= pd.Series([10.0, 20.0], index=dates)
    # TP = [10, 20]
    vol  = pd.Series([100.0, 100.0], index=dates)
    # Cum(PV) = [1000, 3000]
    # Cum(V)  = [100, 200]
    # VWAP    = [10.0, 15.0]
    res = vwap(high, low, close, vol)
    assert pytest.approx(res.iloc[0]) == 10.0
    assert pytest.approx(res.iloc[1]) == 15.0
