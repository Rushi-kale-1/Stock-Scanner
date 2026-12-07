# Stage 1 — Environment Setup & Project Scaffold

## Goal

Establish the macOS Python development environment, create the full directory structure, install all dependencies, and confirm everything is wired together before writing any application logic.

---

## Files to Create

```
stock-screener/
├── main.py                    ← entry point (skeleton only)
├── requirements.txt
├── README.md
├── .gitignore
├── config/
│   ├── __init__.py
│   ├── settings.py            ← all tuneable constants
│   └── universes/             ← populated in Stage 2
├── data/
│   └── __init__.py
├── core/
│   └── __init__.py
├── scanners/
│   ├── __init__.py
│   └── README.md
├── database/                  ← SQLite file lives here (Stage 3)
├── results/
│   ├── csv/
│   ├── excel/
│   └── logs/
├── tests/
│   └── __init__.py
└── docs/
    └── stages/                ← this file lives here
```

---

## Step-by-Step Instructions

### 1.1 — Python Version Check

```bash
python3 --version          # Must be 3.11 or higher
```

If the version is below 3.11, install a newer Python via [python.org](https://www.python.org/downloads/) or Homebrew:

```bash
brew install python@3.12
```

---

### 1.2 — Create Virtual Environment

Run from inside the project root (`Stock Screener/`):

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Always activate the venv before running any project command.

---

### 1.3 — `requirements.txt`

Create this file at the project root:

```text
yfinance>=0.2.40
pandas>=2.1.0
numpy>=1.26.0
rich>=13.7.0
openpyxl>=3.1.0
pytest>=8.0.0
pytest-mock>=3.12.0
requests>=2.31.0
```

Install:

```bash
pip install -r requirements.txt
```

Verify critical imports:

```bash
python3 -c "import yfinance, pandas, numpy, rich, openpyxl, pytest; print('All OK')"
```

---

### 1.4 — Directory Scaffold

Create every directory listed above with `.gitkeep` files so they are tracked by git:

```bash
mkdir -p config/universes data core scanners database results/csv results/excel results/logs tests docs/stages
touch config/__init__.py data/__init__.py core/__init__.py scanners/__init__.py tests/__init__.py
touch database/.gitkeep results/csv/.gitkeep results/excel/.gitkeep results/logs/.gitkeep
```

---

### 1.5 — `.gitignore`

```gitignore
# Virtual environment
.venv/

# Python cache
__pycache__/
*.pyc
*.pyo
*.pyd

# Database (optional — omit if you want to track the DB)
database/stock_data.db

# Result files (generated at runtime)
results/csv/
results/excel/
results/logs/

# macOS
.DS_Store

# Editor
.idea/
.vscode/
*.swp
```

---

### 1.6 — `config/settings.py` (skeleton)

This file will grow in later stages. Create the skeleton now.

```python
"""
config/settings.py
==================
Central configuration for the Indian Stock Screener.
All tuneable constants live here.  Import this module wherever a constant is needed.
Never duplicate constant values in other modules.
"""

from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT   = Path(__file__).resolve().parent.parent
CONFIG_DIR     = PROJECT_ROOT / "config"
UNIVERSE_DIR   = CONFIG_DIR / "universes"
DATABASE_DIR   = PROJECT_ROOT / "database"
DATABASE_PATH  = DATABASE_DIR / "stock_data.db"
RESULTS_DIR    = PROJECT_ROOT / "results"
CSV_DIR        = RESULTS_DIR / "csv"
EXCEL_DIR      = RESULTS_DIR / "excel"
LOG_DIR        = RESULTS_DIR / "logs"
SCANNERS_DIR   = PROJECT_ROOT / "scanners"

# ---------------------------------------------------------------------------
# Market defaults
# ---------------------------------------------------------------------------
EXCHANGE             = "NSE"
TICKER_SUFFIX        = ".NS"          # Yahoo Finance NSE suffix
DEFAULT_UNIVERSE     = "nifty500"     # Matches a CSV filename without extension
DEFAULT_LOOKBACK     = "1y"           # yfinance-style period string
DATA_INTERVAL        = "1d"           # Daily candles only
DATA_PROVIDER        = "yfinance"

# ---------------------------------------------------------------------------
# Incremental update settings
# ---------------------------------------------------------------------------
OVERLAP_TRADING_SESSIONS = 3          # Re-fetch the last N trading sessions
REQUEST_DELAY_SECONDS    = 0.5        # Polite delay between yfinance calls
MAX_RETRIES              = 3          # Retry attempts per ticker
BATCH_SIZE               = 20        # Stocks per batch download (yfinance supports multi-ticker)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = "INFO"                    # DEBUG | INFO | WARNING | ERROR

# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
EXCEL_ENGINE = "openpyxl"

# ---------------------------------------------------------------------------
# User-persisted preferences (overridden at runtime and saved)
# ---------------------------------------------------------------------------
PREFS_FILE = CONFIG_DIR / "user_prefs.json"
```

---

### 1.7 — `main.py` (skeleton)

```python
"""
main.py
=======
Entry point for the Indian Stock Screener.
Run with:  python3 main.py
"""

from rich.console import Console

console = Console()


def main() -> None:
    console.print("[bold cyan]INDIAN STOCK SCREENER[/bold cyan]")
    console.print("[dim]Initialising …[/dim]")
    # Terminal UI is wired in Stage 10.


if __name__ == "__main__":
    main()
```

---

### 1.8 — `README.md` (skeleton)

```markdown
# Indian Stock Screener

A modular, terminal-based stock screening application for the NSE (India).

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

## Documentation

See `docs/stages/` for the full implementation specification.
See `scanners/README.md` for instructions on adding a new scanner.
```

---

### 1.9 — `scanners/README.md` (scanner authoring guide)

```markdown
# Adding a New Scanner

Place a Python file inside this directory, e.g. `scanners/my_scanner.py`.

The application discovers it automatically on next startup.

## Minimum Contract

```python
SCANNER_ID   = "my_scanner"       # snake_case, unique
SCANNER_NAME = "My Scanner"       # human-readable
DESCRIPTION  = "What it does"
VERSION      = "1.0.0"

REQUIRED_HISTORY_DAYS = 200       # minimum trading sessions needed

def run(data: dict, config: dict) -> list[dict]:
    """
    Parameters
    ----------
    data   : dict[symbol -> pd.DataFrame]  — OHLCV data supplied by DataManager
    config : dict                          — scanner-specific overrides

    Returns
    -------
    list of dicts, one per matched stock.
    Each dict must include at least {"symbol": str, "signal_date": str}.
    """
    raise NotImplementedError("Implement run() with your screening logic.")
```

## Rules

- Do NOT import yfinance or manage SQLite directly.
- Do NOT call DataManager.update() — data is pre-loaded by the execution engine.
- Modules starting with `_` are ignored by the loader.
- The module must pass interface validation or it is skipped (error logged).
```

---

## Acceptance Tests for Stage 1

Before moving to Stage 2, verify:

- [ ] `python3 --version` returns 3.11 or higher.
- [ ] `.venv` activates without errors.
- [ ] `pip install -r requirements.txt` completes without errors.
- [ ] `python3 -c "import yfinance, pandas, numpy, rich, openpyxl, pytest; print('All OK')"` prints `All OK`.
- [ ] `python3 main.py` prints the screener banner without errors.
- [ ] All directories listed in §1.4 exist.
- [ ] `config/settings.py` imports cleanly: `python3 -c "from config.settings import PROJECT_ROOT; print(PROJECT_ROOT)"`.

---

## Stage Checklist

- [ ] Python ≥ 3.11 confirmed
- [ ] Virtual environment created and activated
- [ ] All dependencies installed
- [ ] Full directory tree created
- [ ] `.gitignore` created
- [ ] `config/settings.py` skeleton created
- [ ] `main.py` skeleton runs
- [ ] `scanners/README.md` created
- [ ] All acceptance tests pass

➡️ **Next: `02_stock_universe.md`**
