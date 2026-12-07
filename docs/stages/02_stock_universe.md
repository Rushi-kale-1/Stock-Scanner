# Stage 2 — Stock Universe Management

## Goal

Implement the stock universe layer: load Nifty 50, Nifty 500 and custom watchlists from CSV files, support runtime universe selection, validate ticker symbols and allow watchlist editing.

---

## Files to Create / Modify

```
config/
├── universes/
│   ├── nifty50.csv        ← Nifty 50 tickers (Yahoo Finance .NS format)
│   ├── nifty500.csv       ← Nifty 500 tickers
│   └── custom.csv         ← User-managed watchlist (starts empty)
└── universe_manager.py    ← New file: all universe logic
```

---

## 2.1 — CSV Format

All universe CSV files must follow one schema:

```csv
symbol,company_name,sector
RELIANCE.NS,Reliance Industries Ltd,Energy
TCS.NS,Tata Consultancy Services Ltd,Technology
INFY.NS,Infosys Ltd,Technology
...
```

**Rules:**
- `symbol` is mandatory. `company_name` and `sector` are optional but preferred.
- Always use the `.NS` Yahoo Finance suffix.
- No duplicate symbols in the same file.
- Blank lines and comment lines (starting with `#`) are silently skipped.

---

## 2.2 — Nifty 50 & Nifty 500 CSV Files

### How to Obtain / Refresh

> **Important:** These files must be periodically refreshed because index constituents change.  
> The application ships with a snapshot but it may be stale.

**Method 1 — NSE website (manual):**
1. Go to [https://www.nseindia.com/market-data/live-equity-market](https://www.nseindia.com/market-data/live-equity-market)
2. Download the index constituents for Nifty 50 / Nifty 500.
3. Append `.NS` to every symbol.
4. Save as `config/universes/nifty50.csv` / `config/universes/nifty500.csv`.

**Method 2 — yfinance (automated, see `universe_manager.py`):**  
Not all tickers in `nifty500.csv` will be valid at any point in time. Run ticker validation after any refresh (see §2.4).

Provide both a **snapshot CSV** (bundled with the repo) and a documented refresh procedure. The application does not auto-refresh index memberships; that is a user-initiated action.

---

## 2.3 — `config/universe_manager.py`

```python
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
    "custom":   "custom.csv",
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
    return _is_valid_format(_normalise_symbol(symbol))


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
                sym = _normalise_symbol(row.get("symbol", ""))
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
    with open(path, "a", newline="", encoding="utf-8") as f:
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
```

---

## 2.4 — Seed CSV Files

Create minimal seed CSVs. Add the top-20 Nifty 50 names as placeholders; the user must refresh these before first use.

**`config/universes/nifty50.csv`** (abbreviated — add all 50):

```csv
symbol,company_name,sector
RELIANCE.NS,Reliance Industries Ltd,Energy
TCS.NS,Tata Consultancy Services Ltd,Technology
HDFCBANK.NS,HDFC Bank Ltd,Financial Services
INFY.NS,Infosys Ltd,Technology
ICICIBANK.NS,ICICI Bank Ltd,Financial Services
HINDUNILVR.NS,Hindustan Unilever Ltd,FMCG
SBIN.NS,State Bank of India,Financial Services
BHARTIARTL.NS,Bharti Airtel Ltd,Telecom
ITC.NS,ITC Ltd,FMCG
KOTAKBANK.NS,Kotak Mahindra Bank Ltd,Financial Services
LT.NS,Larsen & Toubro Ltd,Construction
AXISBANK.NS,Axis Bank Ltd,Financial Services
ASIANPAINT.NS,Asian Paints Ltd,Consumer Durables
MARUTI.NS,Maruti Suzuki India Ltd,Auto
SUNPHARMA.NS,Sun Pharmaceutical Industries Ltd,Healthcare
TITAN.NS,Titan Company Ltd,Consumer Durables
ULTRACEMCO.NS,UltraTech Cement Ltd,Cement
WIPRO.NS,Wipro Ltd,Technology
NESTLEIND.NS,Nestle India Ltd,FMCG
POWERGRID.NS,Power Grid Corporation of India Ltd,Utilities
```

**`config/universes/custom.csv`** (empty template):

```csv
symbol,company_name,sector
```

> **Note:** `nifty500.csv` must be populated with the full 500-symbol list before data updates can run against Nifty 500. See the refresh procedure in §2.2.

---

## 2.5 — Runtime Universe Selection (integration with Stage 10 UI)

The UI (Stage 10) calls these functions. Document the expected call sequence here for reference:

```python
# User picks "Nifty 500"
symbols = load_symbols("nifty500")

# User picks individual stocks
records = load_individual(["RELIANCE", "TCS", "INFY"])

# User adds to custom
status = add_to_custom(["ZOMATO", "NYKAA.NS"])

# User removes from custom
status = remove_from_custom(["NYKAA.NS"])
```

---

## 2.6 — Tests — `tests/test_universe_manager.py`

```python
"""Unit tests for config/universe_manager.py"""
import csv
import pytest
from pathlib import Path
from config.universe_manager import (
    load_universe, load_symbols, load_individual,
    add_to_custom, remove_from_custom, view_custom,
    validate_symbol_format, _normalise_symbol,
)


# --- Fixtures ---

@pytest.fixture
def tmp_universe_dir(tmp_path, monkeypatch):
    """Redirect UNIVERSE_DIR to a temp folder."""
    import config.universe_manager as um
    monkeypatch.setattr(um, "UNIVERSE_DIR", tmp_path)
    # Create a minimal test CSV
    csv_path = tmp_path / "nifty50.csv"
    csv_path.write_text(
        "symbol,company_name,sector\n"
        "RELIANCE.NS,Reliance Industries,Energy\n"
        "TCS.NS,TCS,Technology\n"
    )
    # Empty custom
    (tmp_path / "custom.csv").write_text("symbol,company_name,sector\n")
    return tmp_path


# --- Format validation ---

def test_valid_symbol_format():
    assert validate_symbol_format("RELIANCE.NS") is True
    assert validate_symbol_format("TCS.NS") is True
    assert validate_symbol_format("HDFCBANK.NS") is True

def test_invalid_symbol_format():
    assert validate_symbol_format("RELIANCE") is False   # missing .NS
    assert validate_symbol_format("reliance.ns") is False  # lowercase
    assert validate_symbol_format("") is False

def test_normalise_adds_suffix():
    assert _normalise_symbol("reliance") == "RELIANCE.NS"
    assert _normalise_symbol("TCS.NS") == "TCS.NS"


# --- Loading ---

def test_load_symbols(tmp_universe_dir):
    syms = load_symbols("nifty50")
    assert "RELIANCE.NS" in syms
    assert "TCS.NS" in syms
    assert len(syms) == 2

def test_load_unknown_universe(tmp_universe_dir):
    with pytest.raises(ValueError, match="Unknown universe"):
        load_symbols("unknown_universe")

def test_load_missing_csv(tmp_universe_dir):
    with pytest.raises(FileNotFoundError):
        load_universe("nifty500")   # file not created in fixture


# --- Individual stock selection ---

def test_load_individual_normalises():
    records = load_individual(["reliance", "TCS.NS", "infy"])
    syms = [r.symbol for r in records]
    assert "RELIANCE.NS" in syms
    assert "TCS.NS" in syms
    assert "INFY.NS" in syms

def test_load_individual_skips_bad():
    records = load_individual(["TOOLONGNAME12345678901234.NS", ""])
    assert len(records) == 0


# --- Custom watchlist ---

def test_add_to_custom(tmp_universe_dir):
    status = add_to_custom(["ZOMATO", "NYKAA.NS"])
    assert status.get("ZOMATO.NS") == "added"
    assert status.get("NYKAA.NS") == "added"
    syms = [r.symbol for r in view_custom()]
    assert "ZOMATO.NS" in syms
    assert "NYKAA.NS" in syms

def test_add_duplicate_to_custom(tmp_universe_dir):
    add_to_custom(["ZOMATO"])
    status = add_to_custom(["ZOMATO"])
    assert status.get("ZOMATO.NS") == "duplicate"

def test_remove_from_custom(tmp_universe_dir):
    add_to_custom(["ZOMATO", "NYKAA.NS"])
    status = remove_from_custom(["ZOMATO"])
    assert status.get("ZOMATO.NS") == "removed"
    syms = [r.symbol for r in view_custom()]
    assert "ZOMATO.NS" not in syms
    assert "NYKAA.NS" in syms

def test_remove_not_found(tmp_universe_dir):
    status = remove_from_custom(["DOESNOTEXIST"])
    assert status.get("DOESNOTEXIST.NS") == "not_found"
```

---

## Acceptance Tests for Stage 2

- [ ] `python3 -c "from config.universe_manager import load_symbols; print(load_symbols('nifty50'))"` prints a list of `.NS` tickers.
- [ ] `python3 -m pytest tests/test_universe_manager.py -v` — all tests pass.
- [ ] `config/universes/nifty50.csv`, `nifty500.csv`, `custom.csv` all exist.
- [ ] Adding and removing symbols from `custom.csv` works through the manager.
- [ ] Invalid / non-.NS symbols are rejected or normalised correctly.

---

## Stage Checklist

- [ ] `config/universe_manager.py` created
- [ ] `config/universes/nifty50.csv` created with ≥ 20 entries
- [ ] `config/universes/nifty500.csv` created (or documented refresh procedure followed)
- [ ] `config/universes/custom.csv` created (empty template)
- [ ] `tests/test_universe_manager.py` created
- [ ] All tests pass

➡️ **Next: `03_database_schema.md`**
