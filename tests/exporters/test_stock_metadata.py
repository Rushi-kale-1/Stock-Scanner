"""
tests/exporters/test_stock_metadata.py
Unit tests for centralized stock metadata and sector classification cache.
"""

from __future__ import annotations

import pytest

from core.scanner_interface import ScannerResult
from core.stock_metadata import (
    StockMetadata,
    StockMetadataProvider,
    enrich_scanner_result,
    get_stock_metadata,
)


def test_stock_metadata_dataclass():
    meta = StockMetadata(
        symbol="RELIANCE.NS",
        company_name="Reliance Industries Ltd.",
        exchange="NSE",
        sector="Oil Gas & Consumable Fuels",
    )
    assert meta.symbol == "RELIANCE.NS"
    assert meta.sector == "Oil Gas & Consumable Fuels"
    d = meta.to_dict()
    assert d["company_name"] == "Reliance Industries Ltd."


def test_get_stock_metadata_known_stocks():
    # Reliance from Nifty 500
    meta_rel = get_stock_metadata("RELIANCE.NS")
    assert meta_rel.symbol == "RELIANCE.NS"
    assert "Reliance" in meta_rel.company_name
    assert meta_rel.sector != "Unclassified"

    # TCS from Nifty 500
    meta_tcs = get_stock_metadata("TCS.NS")
    assert meta_tcs.symbol == "TCS.NS"
    assert "Tata" in meta_tcs.company_name
    assert "Technology" in meta_tcs.sector

    # Case-insensitivity and automatic .NS suffix
    meta_infy = get_stock_metadata("infy")
    assert meta_infy.symbol == "INFY.NS"
    assert "Infosys" in meta_infy.company_name
    assert "Technology" in meta_infy.sector


def test_get_stock_metadata_unclassified():
    meta = get_stock_metadata("UNKNOWN_TICKER_123.NS")
    assert meta.symbol == "UNKNOWN_TICKER_123.NS"
    assert meta.sector == "Unclassified"
    assert meta.company_name == "UNKNOWN_TICKER_123"


def test_enrich_scanner_result_dict():
    res = {
        "symbol": "HDFCBANK.NS",
        "signal_date": "2026-11-14",
        "metrics": {"pct_diff": 4.5},
    }
    enriched = enrich_scanner_result(res)
    assert enriched["symbol"] == "HDFCBANK.NS"
    assert "HDFC Bank" in enriched["company_name"]
    assert "Financial" in enriched["sector"]
    assert enriched["exchange"] == "NSE"


def test_enrich_scanner_result_object():
    sr = ScannerResult(
        symbol="ITC.NS",
        signal_date="2026-11-14",
        metrics={"rsi": 62.0},
        notes="Momentum test",
    )
    enriched = enrich_scanner_result(sr)
    assert enriched["symbol"] == "ITC.NS"
    assert "ITC" in enriched["company_name"]
    assert "Consumer" in enriched["sector"]
