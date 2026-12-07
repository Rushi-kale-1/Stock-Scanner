"""
config/indices.py
=================
Nifty indices that Yahoo Finance serves daily data for (verified Dec 2026).
NSE publishes more indices than these, but Yahoo only carries the ones below.
"""

from __future__ import annotations

INDICES: list[tuple[str, str]] = [
    ("^NSEI",                "Nifty 50"),
    ("^NSEBANK",             "Nifty Bank"),
    ("NIFTY_FIN_SERVICE.NS", "Nifty Financial Services"),
    ("^CNXIT",               "Nifty IT"),
    ("^CNXAUTO",             "Nifty Auto"),
    ("^CNXFMCG",             "Nifty FMCG"),
    ("^CNXMETAL",            "Nifty Metal"),
    ("^CNXPHARMA",           "Nifty Pharma"),
    ("^CNXENERGY",           "Nifty Energy"),
    ("^CNXREALTY",           "Nifty Realty"),
    ("^CNXPSUBANK",          "Nifty PSU Bank"),
    ("^CNXINFRA",            "Nifty Infrastructure"),
    ("^CNXPSE",              "Nifty PSE"),
    ("^CNXMNC",              "Nifty MNC"),
    ("^CNXCONSUM",           "Nifty India Consumption"),
    ("^NSMIDCP",             "Nifty Next 50"),
    ("^NSEMDCP50",           "Nifty Midcap 50"),
    ("^CNX100",              "Nifty 100"),
    ("^CNX200",              "Nifty 200"),
    ("^CRSLDX",              "Nifty 500"),
    ("^INDIAVIX",            "India VIX"),
]

INDEX_NAMES: dict[str, str] = dict(INDICES)


def is_index(symbol: str) -> bool:
    return symbol in INDEX_NAMES
