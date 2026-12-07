"""
core/stock_metadata.py
======================
Centralized stock metadata provider and sector classification cache.

Maintains stock metadata:
- Company name
- Ticker symbol
- Exchange ("NSE")
- Sector (or "Unclassified")
- Industry (if available)

Loads and caches metadata from universe definitions (e.g. nifty500.csv, nifty50.csv)
and the local SQLite database. Reuses cached metadata without repeatedly querying disk.
"""

from __future__ import annotations

import csv
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config.settings import DATABASE_PATH, UNIVERSE_DIR

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StockMetadata:
    """Centralized stock metadata representation."""
    symbol: str
    company_name: str
    exchange: str = "NSE"
    sector: str = "Unclassified"
    industry: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "symbol": self.symbol,
            "company_name": self.company_name,
            "exchange": self.exchange,
            "sector": self.sector,
            "industry": self.industry,
        }


class StockMetadataProvider:
    """
    Singleton-style stock metadata provider with in-memory caching.
    """
    _instance: StockMetadataProvider | None = None
    _cache: dict[str, StockMetadata] = {}
    _initialized: bool = False

    def __new__(cls) -> StockMetadataProvider:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize_cache()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Clear cache (primarily for unit tests)."""
        cls._cache.clear()
        cls._initialized = False
        cls._instance = None

    def _initialize_cache(self) -> None:
        if self._initialized:
            return

        # 1. Load from universe CSVs (Nifty 500, Nifty 50, custom)
        self._load_from_csv(UNIVERSE_DIR / "nifty500.csv")
        self._load_from_csv(UNIVERSE_DIR / "nifty50.csv")
        self._load_from_csv(UNIVERSE_DIR / "custom.csv")

        # 2. Check local SQLite database
        self._load_from_sqlite(DATABASE_PATH)

        self._initialized = True
        logger.debug("StockMetadataProvider initialized with %d stock records.", len(self._cache))

    def _load_from_csv(self, csv_path: Path) -> None:
        if not csv_path.exists():
            return
        try:
            with open(csv_path, mode="r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    sym = row.get("symbol", "").strip().upper()
                    if not sym:
                        continue
                    if not sym.endswith(".NS") and not sym.endswith(".BO"):
                        sym = f"{sym}.NS"

                    company = row.get("company_name", "").strip() or sym.replace(".NS", "")
                    sec = row.get("sector", "").strip() or "Unclassified"
                    ind = row.get("industry", "").strip()

                    # Store or enrich if sector is known
                    existing = self._cache.get(sym)
                    if existing is None or (existing.sector == "Unclassified" and sec != "Unclassified"):
                        self._cache[sym] = StockMetadata(
                            symbol=sym,
                            company_name=company,
                            exchange="NSE",
                            sector=sec,
                            industry=ind,
                        )
        except Exception as exc:
            logger.warning("Could not load stock metadata from %s: %s", csv_path, exc)

    def _load_from_sqlite(self, db_path: Path) -> None:
        if not db_path.exists():
            return
        try:
            with sqlite3.connect(db_path) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT symbol, company_name, exchange, sector FROM stocks WHERE is_active = 1"
                )
                for row in cursor.fetchall():
                    sym, company, exchange, sector = row
                    if not sym:
                        continue
                    sym = sym.strip().upper()
                    sec = (sector or "").strip() or "Unclassified"
                    comp = (company or "").strip() or sym.replace(".NS", "")
                    exch = (exchange or "").strip() or "NSE"

                    existing = self._cache.get(sym)
                    if existing is None:
                        self._cache[sym] = StockMetadata(
                            symbol=sym,
                            company_name=comp,
                            exchange=exch,
                            sector=sec,
                        )
                    elif existing.sector == "Unclassified" and sec != "Unclassified":
                        self._cache[sym] = StockMetadata(
                            symbol=sym,
                            company_name=comp if comp != sym.replace(".NS", "") else existing.company_name,
                            exchange=exch,
                            sector=sec,
                            industry=existing.industry,
                        )
        except Exception as exc:
            logger.debug("SQLite stock metadata load skipped: %s", exc)

    def get_metadata(self, symbol: str) -> StockMetadata:
        """
        Get metadata for a ticker symbol.
        Returns StockMetadata with sector='Unclassified' if unknown.
        """
        sym = (symbol or "").strip().upper()
        if not sym.endswith(".NS") and not sym.endswith(".BO"):
            sym = f"{sym}.NS"

        meta = self._cache.get(sym)
        if meta is not None:
            return meta

        # Fallback for unclassified stock
        clean_name = sym.replace(".NS", "").replace(".BO", "")
        fallback = StockMetadata(
            symbol=sym,
            company_name=clean_name,
            exchange="NSE",
            sector="Unclassified",
            industry="",
        )
        self._cache[sym] = fallback
        return fallback

    def get_all_metadata(self) -> dict[str, StockMetadata]:
        """Return a copy of all cached stock metadata."""
        return dict(self._cache)

    def enrich_result(self, result: dict[str, Any] | Any) -> dict[str, Any]:
        """
        Enrich a scanner result dictionary or ScannerResult object
        with company_name, sector, and exchange.
        """
        if hasattr(result, "to_dict"):
            d = result.to_dict()
        elif hasattr(result, "__dict__"):
            d = dict(result.__dict__)
        elif isinstance(result, dict):
            d = dict(result)
        else:
            d = {"symbol": str(result)}

        sym = d.get("symbol", "")
        meta = self.get_metadata(sym)

        # Do not overwrite if already non-empty
        if not d.get("company_name"):
            d["company_name"] = meta.company_name
        if not d.get("sector") or d.get("sector") == "Unclassified":
            d["sector"] = meta.sector
        if not d.get("exchange"):
            d["exchange"] = meta.exchange

        return d


# Module-level convenience functions
def get_stock_metadata(symbol: str) -> StockMetadata:
    """Return StockMetadata for a given symbol."""
    return StockMetadataProvider().get_metadata(symbol)


def enrich_scanner_result(result: dict[str, Any] | Any) -> dict[str, Any]:
    """Enrich a scanner result with company name and sector."""
    return StockMetadataProvider().enrich_result(result)
