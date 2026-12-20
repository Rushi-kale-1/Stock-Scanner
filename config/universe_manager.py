"""
config/universe_manager.py
==========================
Loads, manages and validates stock universes.

Responsibilities
----------------
- Read universe CSV files.
- Return lists of ticker symbols.
- Support Nifty 50, Nifty 500, custom watchlist and individual stock selection.
- Allow adding / removing symbols from the custom watchlist.
- Validate ticker symbols (format check only; live validation is in data/validator.py).
- Never contain data-fetching or database logic.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import NamedTuple

from config.settings import UNIVERSE_DIR


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

class StockRecord(NamedTuple):
    symbol: str
    company_name: str = ""
    sector: str = ""


UNIVERSE_FILES: dict[str, str] = {
    "nifty50":  "nifty50.csv",
    "nifty500": "nifty500.csv",
    "niftytotal": "niftytotal.csv",
    "niftybank": "niftybank.csv",
    "niftyfin": "niftyfin.csv",
    "niftypharma": "niftypharma.csv",
    "niftyit": "niftyit.csv",
    "niftyauto": "niftyauto.csv",
    "niftyfmcg": "niftyfmcg.csv",
    "niftymetal": "niftymetal.csv",
    "niftyenergy": "niftyenergy.csv",
    "niftyrealty": "niftyrealty.csv",
    "niftypsubank": "niftypsubank.csv",
    "niftyinfrastructure": "niftyinfrastructure.csv",
    "niftypse": "niftypse.csv",
    "niftymnc": "niftymnc.csv",
    "niftyindiaconsumption": "niftyindiaconsumption.csv",
    "niftynext50": "niftynext50.csv",
    "niftymidcap50": "niftymidcap50.csv",
    "nifty100": "nifty100.csv",
    "nifty200": "nifty200.csv",
    "custom":   "custom.csv",
    "ipo":      "ipo.csv",
}

VALID_SYMBOL_RE = re.compile(r"^[A-Z0-9&\-]{1,20}\.NS$")


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------

def list_universes() -> list[str]:
    """Return available universe keys."""
    return list(UNIVERSE_FILES.keys())


def load_universe(universe_key: str) -> list[StockRecord]:
    """
    Load all stock records from the given universe CSV.

    Parameters
    ----------
    universe_key : one of "nifty50", "nifty500", "custom"

    Returns
    -------
    List of StockRecord named-tuples.

    Raises
    ------
    FileNotFoundError  if the CSV does not exist.
    ValueError         if universe_key is unknown.
    """
    if universe_key not in UNIVERSE_FILES:
        raise ValueError(f"Unknown universe: '{universe_key}'. "
                         f"Valid choices: {list(UNIVERSE_FILES.keys())}")

    csv_path = UNIVERSE_DIR / UNIVERSE_FILES[universe_key]
    if not csv_path.exists():
        raise FileNotFoundError(f"Universe CSV not found: {csv_path}")

    return _read_csv(csv_path)


def load_symbols(universe_key: str) -> list[str]:
    """Return only ticker symbols for the given universe."""
    return [r.symbol for r in load_universe(universe_key)]


def load_universe_file(path: Path | str) -> list[StockRecord]:
    """Load stock records directly from any valid universe CSV file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Universe CSV file not found: {p}")
    return _read_csv(p)


def load_symbols_from_file(path: Path | str) -> list[str]:
    """Return only ticker symbols from a given universe CSV file."""
    return [r.symbol for r in load_universe_file(path)]


def list_exported_universe_files() -> list[Path]:
    """Return all exported universe CSV files from results/csv/ sorted by mtime descending."""
    from config.settings import CSV_DIR
    if not CSV_DIR.exists():
        return []
    files = [f for f in CSV_DIR.glob("*.csv") if f.is_file()]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return files


def load_individual(symbols: list[str]) -> list[StockRecord]:
    """
    Accept a user-supplied list of raw symbols.
    Normalises to uppercase and appends .NS if missing.

    Parameters
    ----------
    symbols : e.g. ["RELIANCE", "TCS.NS", "infy"]

    Returns
    -------
    List of StockRecord (company_name and sector will be empty).
    """
    result: list[StockRecord] = []
    for raw in symbols:
        sym = _normalise_symbol(raw)
        if _is_valid_format(sym):
            result.append(StockRecord(symbol=sym))
        else:
            # Caller decides whether to log or warn; we simply skip bad formats.
            pass
    return result


# ---------------------------------------------------------------------------
# Custom watchlist editing
# ---------------------------------------------------------------------------

def add_to_custom(symbols: list[str]) -> dict[str, str]:
    """
    Add symbols to the custom watchlist CSV.

    Returns
    -------
    dict mapping symbol -> "added" | "duplicate" | "invalid_format"
    """
    csv_path = UNIVERSE_DIR / UNIVERSE_FILES["custom"]
    existing = {r.symbol for r in _read_csv(csv_path)} if csv_path.exists() else set()

    status: dict[str, str] = {}
    new_records: list[StockRecord] = []

    for raw in symbols:
        sym = _normalise_symbol(raw)
        if not _is_valid_format(sym):
            status[raw] = "invalid_format"
        elif sym in existing:
            status[sym] = "duplicate"
        else:
            new_records.append(StockRecord(symbol=sym))
            existing.add(sym)
            status[sym] = "added"

    if new_records:
        _append_csv(csv_path, new_records)

    return status


def remove_from_custom(symbols: list[str]) -> dict[str, str]:
    """
    Remove symbols from the custom watchlist CSV.

    Returns
    -------
    dict mapping symbol -> "removed" | "not_found" | "invalid_format"
    """
    csv_path = UNIVERSE_DIR / UNIVERSE_FILES["custom"]
    existing = _read_csv(csv_path) if csv_path.exists() else []

    targets = {_normalise_symbol(s) for s in symbols}
    kept: list[StockRecord] = []
    removed: set[str] = set()

    for record in existing:
        if record.symbol in targets:
            removed.add(record.symbol)
        else:
            kept.append(record)

    _write_csv(csv_path, kept)

    status: dict[str, str] = {}
    for raw in symbols:
        sym = _normalise_symbol(raw)
        if not _is_valid_format(sym):
            status[raw] = "invalid_format"
        elif sym in removed:
            status[sym] = "removed"
        else:
            status[sym] = "not_found"

    return status


def view_custom() -> list[StockRecord]:
    """Return all records in the custom watchlist."""
    csv_path = UNIVERSE_DIR / UNIVERSE_FILES["custom"]
    return _read_csv(csv_path) if csv_path.exists() else []


# ---------------------------------------------------------------------------
# Symbol validation helpers (format only)
# ---------------------------------------------------------------------------

def validate_symbol_format(symbol: str) -> bool:
    """Return True if the symbol matches the expected .NS format."""
    return _is_valid_format(symbol)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _read_csv(path: Path) -> list[StockRecord]:
    records: list[StockRecord] = []
    seen: set[str] = set()
    with open(path, newline="", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            reader = csv.DictReader([line],
                                    fieldnames=["symbol", "company_name", "sector"])
            for row in reader:
                raw_sym = row.get("symbol", "").strip()
                if not raw_sym or raw_sym.lower() == "symbol":
                    continue
                sym = _normalise_symbol(raw_sym)
                if not sym or sym in seen:
                    continue
                seen.add(sym)
                records.append(StockRecord(
                    symbol=sym,
                    company_name=(row.get("company_name") or "").strip(),
                    sector=(row.get("sector") or "").strip(),
                ))
    return records


def _write_csv(path: Path, records: list[StockRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["symbol", "company_name", "sector"])
        for r in records:
            writer.writerow([r.symbol, r.company_name, r.sector])


def _append_csv(path: Path, records: list[StockRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.exists() or path.stat().st_size == 0
    needs_newline = False
    if path.exists() and path.stat().st_size > 0:
        with open(path, "rb") as f:
            f.seek(-1, 2)
            if f.read(1) != b"\n":
                needs_newline = True
    with open(path, "a", newline="", encoding="utf-8") as f:
        if needs_newline:
            f.write("\n")
        writer = csv.writer(f)
        if write_header:
            writer.writerow(["symbol", "company_name", "sector"])
        for r in records:
            writer.writerow([r.symbol, r.company_name, r.sector])


def _normalise_symbol(raw: str) -> str:
    s = raw.strip().upper()
    if s and not s.endswith(".NS"):
        s = s + ".NS"
    return s


def _is_valid_format(symbol: str) -> bool:
    return bool(VALID_SYMBOL_RE.match(symbol))
