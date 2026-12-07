"""
core/exporters/csv_exporter.py
==============================
Stock Universe CSV exporter for scanner results.

Design:
- Exports qualifying stocks as a valid stock universe CSV:
      symbol,company_name,sector
- Contains NO report metadata, metrics, or evaluation logs.
- Pure universe format suitable for immediate reuse as an input universe in subsequent scanners.
- Enriches records with centralized stock metadata (company name, sector).
- Deduplicates symbols and sorts alphabetically by Sector, then Company Name.
- Follows filename convention: YYYY-MM-DD_HH-MM-SS_IST_SCANNER_NAME.csv.
- UTF-8 encoding.
"""

from __future__ import annotations

import csv
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from config.settings import CSV_DIR
from core.stock_metadata import enrich_scanner_result

logger = logging.getLogger(__name__)


def to_fyers_symbol(symbol: str, exchange: str = "NSE") -> str:
    """Convert a Yahoo-style ticker into the Fyers instrument-code format."""
    cleaned = (symbol or "").strip().upper()
    if not cleaned:
        return ""
    if cleaned.startswith(("NSE:", "BSE:")):
        return cleaned
    if cleaned.endswith(".NS"):
        return f"NSE:{cleaned[:-3]}-EQ"
    if cleaned.endswith(".BO"):
        return f"BSE:{cleaned[:-3]}-A"

    resolved_exchange = (exchange or "NSE").strip().upper()
    suffix = "A" if resolved_exchange == "BSE" else "EQ"
    return f"{resolved_exchange}:{cleaned}-{suffix}"


def sanitize_scanner_name(name: str) -> str:
    """
    Sanitize scanner name for filenames:
    Uppercase, replace spaces and special characters with underscores, collapse duplicates.
    Example: 'Date Range High/Low Comparison' -> 'DATE_RANGE_HIGH_LOW_COMPARISON'
    """
    if not name:
        return "SCANNER"
    cleaned = re.sub(r"[\s\-\/\.]+", "_", name.strip())
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned.strip("_").upper() or "SCANNER"


def generate_export_filename(
    scanner_name: str,
    extension: str,
    base_dir: Path | None = None,
    export_time: datetime | None = None,
) -> tuple[str, Path]:
    """
    Generate unique export filename adhering to:
        YYYY-MM-DD_HH-MM-SS_IST_SCANNER_NAME.ext

    Guarantees no overwrite of existing files by appending an incrementing suffix if necessary.
    """
    ext = extension.lstrip(".")
    sanitized = sanitize_scanner_name(scanner_name)

    if export_time is None:
        export_time = datetime.now(ZoneInfo("Asia/Kolkata"))
    elif export_time.tzinfo is None:
        export_time = export_time.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    else:
        export_time = export_time.astimezone(ZoneInfo("Asia/Kolkata"))

    ts_str = export_time.strftime("%Y-%m-%d_%H-%M-%S_IST")
    filename = f"{ts_str}_{sanitized}.{ext}"

    target_dir = base_dir or CSV_DIR
    target_path = target_dir / filename

    if target_path.exists():
        counter = 1
        while target_path.exists():
            filename = f"{ts_str}_{sanitized}_{counter}.{ext}"
            target_path = target_dir / filename
            counter += 1

    return filename, target_path


class CsvExporter:
    """
    Exports qualifying scanner results to a clean stock universe CSV
    (columns: symbol, company_name, sector) for direct reuse in future scanner runs.
    """

    def __init__(self, output_dir: Path | None = None):
        self.output_dir = output_dir or CSV_DIR

    def export(
        self,
        results: list[dict[str, Any]] | list[Any],
        scanner_name: str,
        export_time: datetime | None = None,
    ) -> Path | None:
        """
        Export qualifying stock symbols as a universe CSV.

        Parameters
        ----------
        results      : List of result dicts or ScannerResult objects.
        scanner_name : Name of the scanner (used for filename).
        export_time  : Optional export timestamp (default: now in IST).

        Returns
        -------
        Path of written universe CSV file, or None if results are empty.
        """
        if not results:
            logger.info("[%s] No results to export to CSV universe.", scanner_name)
            return None

        self.output_dir.mkdir(parents=True, exist_ok=True)
        _, target_path = generate_export_filename(
            scanner_name=scanner_name,
            extension="csv",
            base_dir=self.output_dir,
            export_time=export_time,
        )

        # 1. Enrich and deduplicate universe records
        seen_symbols: set[str] = set()
        universe_rows: list[dict[str, str]] = []

        for item in results:
            enriched = enrich_scanner_result(item)
            sym = str(enriched.get("symbol", "")).strip().upper()
            if not sym or sym in seen_symbols:
                continue

            seen_symbols.add(sym)
            universe_rows.append({
                "symbol": sym,
                "company_name": str(enriched.get("company_name", "")).strip(),
                "sector": str(enriched.get("sector", "Unclassified")).strip() or "Unclassified",
            })

        if not universe_rows:
            return None

        # 2. Sort by Sector, then Company Name
        universe_rows.sort(
            key=lambda r: (
                r["sector"].upper(),
                r["company_name"].upper(),
                r["symbol"],
            )
        )

        fieldnames = ["symbol", "company_name", "sector"]

        try:
            with open(target_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(universe_rows)

            logger.info(
                "[%s] Universe CSV exported successfully: %s (%d symbols)",
                scanner_name,
                target_path,
                len(universe_rows),
            )
            return target_path
        except Exception as exc:
            logger.error("[%s] Universe CSV export failed: %s", scanner_name, exc, exc_info=True)
            return None


class FyersCsvExporter:
    """Export qualifying scanner symbols in Fyers' one-row instrument-list format."""

    def __init__(self, output_dir: Path | None = None):
        self.output_dir = output_dir or CSV_DIR

    def export(
        self,
        results: list[dict[str, Any]] | list[Any],
        scanner_name: str,
        export_time: datetime | None = None,
    ) -> Path | None:
        """Write a headerless, comma-separated Fyers instrument list."""
        if not results:
            logger.info("[%s] No results to export as a Fyers list.", scanner_name)
            return None

        self.output_dir.mkdir(parents=True, exist_ok=True)
        _, target_path = generate_export_filename(
            scanner_name=f"{scanner_name}_FYERS_COMPATIBLE",
            extension="csv",
            base_dir=self.output_dir,
            export_time=export_time,
        )

        fyers_symbols: list[str] = []
        seen_symbols: set[str] = set()
        for item in results:
            enriched = enrich_scanner_result(item)
            fyers_symbol = to_fyers_symbol(
                str(enriched.get("symbol", "")),
                str(enriched.get("exchange", "NSE")),
            )
            if fyers_symbol and fyers_symbol not in seen_symbols:
                seen_symbols.add(fyers_symbol)
                fyers_symbols.append(fyers_symbol)

        if not fyers_symbols:
            return None

        try:
            with open(target_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(fyers_symbols)
            logger.info(
                "[%s] Fyers-compatible CSV exported successfully: %s (%d symbols)",
                scanner_name,
                target_path,
                len(fyers_symbols),
            )
            return target_path
        except Exception as exc:
            logger.error("[%s] Fyers-compatible CSV export failed: %s", scanner_name, exc, exc_info=True)
            return None
