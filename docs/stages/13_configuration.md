# Stage 13 — Configuration Management

## Goal

Consolidate all tuneable application constants into `config/settings.py` and document every setting, its purpose, its default value, and how to change it. No configuration value should ever be duplicated across the codebase.

---

## Files to Create / Finalize

```
config/
├── __init__.py
├── settings.py        ← Authoritative source for ALL constants
└── user_prefs.py      ← Runtime user selections (defined in Stage 10)
```

---

## 13.1 — The Golden Rule

> **Every tuneable constant must be defined exactly once — in `config/settings.py`.**

If another module needs a constant:
```python
from config.settings import REQUEST_DELAY_SECONDS
```

Never:
```python
# DON'T do this in fetcher.py
DELAY = 0.5   # ← hardcoded duplicate
```

---

## 13.2 — Complete `config/settings.py`

```python
"""
config/settings.py
==================
Central configuration for the Indian Stock Screener.

ALL tuneable constants are defined here.
Import from this module; never hardcode values in other modules.

Sections
--------
A. Filesystem paths
B. Market and exchange defaults
C. Data fetching
D. Incremental update behaviour
E. Database
F. Export and results
G. Logging
H. Terminal UI
I. User-persisted preferences file location
"""

from pathlib import Path

# ===========================================================================
# A. Filesystem Paths
# ===========================================================================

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


# ===========================================================================
# B. Market and Exchange Defaults
# ===========================================================================

EXCHANGE     = "NSE"

# Yahoo Finance appends this suffix for NSE-listed tickers.
# Example: "RELIANCE" → "RELIANCE.NS"
TICKER_SUFFIX = ".NS"

# Default stock universe key. Must match a filename in UNIVERSE_DIR (without .csv).
# Options: "nifty50" | "nifty500" | "custom"
DEFAULT_UNIVERSE = "nifty500"

# Default historical lookback when no previous user preference exists.
# Supported keys: "5y" | "3y" | "2y" | "1y" | "6m" | "3m" | "30d" | "15d" | "custom"
DEFAULT_LOOKBACK = "1y"

# yfinance data interval. Only "1d" (daily) is supported by this application.
# Do NOT change to intraday intervals — the schema and business logic assume daily data.
DATA_INTERVAL = "1d"

# Data provider identifier (informational; not a switchable runtime parameter).
DATA_PROVIDER = "yfinance"

# Database backend (informational).
DATABASE_BACKEND = "SQLite"


# ===========================================================================
# C. Data Fetching
# ===========================================================================

# Number of tickers passed to yfinance.download() in one call.
# yfinance handles multi-ticker downloads more efficiently than individual calls,
# but very large batches can trigger rate limits.
# Recommended range: 10–50.
BATCH_SIZE = 20

# Seconds to wait between consecutive batch requests.
# Increase if Yahoo Finance returns HTTP 429 (Too Many Requests) errors.
REQUEST_DELAY_SECONDS = 0.5

# Maximum retry attempts for a single batch download.
# Each retry uses exponential back-off: delay * 2^(attempt-1).
MAX_RETRIES = 3

# Whether to use yfinance auto_adjust=True (adjusted OHLCV) or False (raw OHLCV + adj close).
# False is preferred: it retains raw OHLC for price-action scanners and adj close for
# return calculations. Set True only if adj close is the only price needed.
AUTO_ADJUST = False

# Timeout for individual yfinance HTTP requests (seconds).
# yfinance does not expose a simple timeout parameter; this documents the intent.
REQUEST_TIMEOUT_SECONDS = 30


# ===========================================================================
# D. Incremental Update Behaviour
# ===========================================================================

# Number of trading sessions to always re-fetch, even if data already exists.
# Protects against retroactively revised historical records (splits, dividends).
# Minimum recommended: 2. Setting to 0 disables overlap refresh.
OVERLAP_TRADING_SESSIONS = 3

# When detecting internal session gaps, how many calendar days to look back
# for the trading calendar check. Used by calendar.find_missing_sessions().
# Should be at least 7 to handle weekly gaps.
GAP_DETECTION_LOOKBACK_DAYS = 7


# ===========================================================================
# E. Database
# ===========================================================================

# SQLite WAL checkpoint interval. Leave as None to use SQLite default.
# Set to an integer (e.g. 1000) to control WAL file growth.
WAL_AUTOCHECKPOINT = None

# Number of price records to insert per SQLite executemany() call.
# Higher values = faster bulk inserts; lower values = smaller memory footprint.
DB_INSERT_BATCH_SIZE = 500


# ===========================================================================
# F. Export and Results
# ===========================================================================

# Excel engine. openpyxl is the only dependency installed by requirements.txt.
# Do not change without also installing an alternative engine (e.g. xlsxwriter).
EXCEL_ENGINE = "openpyxl"

# Maximum number of rows to display in terminal result tables.
# Results beyond this limit are still exported to CSV/Excel.
TERMINAL_RESULT_LIMIT = 50

# Maximum number of execution history rows to show in the history menu.
HISTORY_DISPLAY_LIMIT = 20


# ===========================================================================
# G. Logging
# ===========================================================================

# Root log level for the application.
# Options: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL"
LOG_LEVEL = "INFO"

# Individual log levels per subsystem (overrides LOG_LEVEL for that logger).
# Set to None to inherit the root LOG_LEVEL.
LOG_LEVELS: dict[str, str | None] = {
    "data.fetcher":           "WARNING",   # suppress verbose yfinance output
    "data.updater":           "INFO",
    "data.storage":           "WARNING",
    "data.data_manager":      "INFO",
    "core.scanner_loader":    "INFO",
    "core.scanner_runner":    "INFO",
    "core.execution_manager": "INFO",
    "core.result_manager":    "INFO",
    "yfinance":               "WARNING",
    "urllib3":                "WARNING",
    "peewee":                 "WARNING",
}

# Maximum log file size in bytes before rotation.
LOG_MAX_BYTES = 10 * 1024 * 1024   # 10 MB

# Number of backup log files to retain.
LOG_BACKUP_COUNT = 3


# ===========================================================================
# H. Terminal UI
# ===========================================================================

# Rich Console width (None = auto-detect terminal width).
CONSOLE_WIDTH: int | None = None

# Whether to use Rich's emoji / Unicode symbols in menus.
USE_RICH_EMOJI = True


# ===========================================================================
# I. User-Persisted Preferences
# ===========================================================================

# JSON file where runtime user selections (universe, lookback) are saved.
# This file is written by user_prefs.py and must not be committed to version control.
PREFS_FILE = CONFIG_DIR / "user_prefs.json"
```

---

## 13.3 — Configuration Import Pattern

Every module that needs a setting must import it explicitly:

```python
# ✅ Correct
from config.settings import REQUEST_DELAY_SECONDS, MAX_RETRIES, BATCH_SIZE

# ✅ Also acceptable for grouping
from config import settings
delay = settings.REQUEST_DELAY_SECONDS

# ❌ Never import the entire namespace
from config.settings import *

# ❌ Never hardcode a value that belongs in settings
DELAY = 0.5   # hardcoded in fetcher.py — forbidden
```

---

## 13.4 — How to Change a Setting

### Permanent change (all users)

Edit `config/settings.py` directly. This is the intended workflow for project-level defaults.

### Per-session change (user preference)

The terminal UI writes to `config/user_prefs.json` via `config/user_prefs.py`. This overrides `DEFAULT_UNIVERSE` and `DEFAULT_LOOKBACK` at runtime without editing `settings.py`.

### Environment variable override (advanced)

For production or CI use, sensitive paths can be overridden via environment variables. Add this pattern to `settings.py` if needed in the future:

```python
import os
DATABASE_PATH = Path(os.environ.get("SCREENER_DB_PATH", DATABASE_DIR / "stock_data.db"))
```

This is **not** implemented by default — the application is designed for single-user local use.

---

## 13.5 — Settings Reference Table

| Constant | Type | Default | Description |
|---|---|---|---|
| `PROJECT_ROOT` | `Path` | *(auto)* | Project root directory |
| `DATABASE_PATH` | `Path` | `database/stock_data.db` | SQLite database location |
| `SCANNERS_DIR` | `Path` | `scanners/` | Plugin discovery directory |
| `DEFAULT_UNIVERSE` | `str` | `"nifty500"` | Universe used when no preference stored |
| `DEFAULT_LOOKBACK` | `str` | `"1y"` | Lookback used when no preference stored |
| `DATA_INTERVAL` | `str` | `"1d"` | yfinance interval — daily only |
| `BATCH_SIZE` | `int` | `20` | Tickers per yfinance batch call |
| `REQUEST_DELAY_SECONDS` | `float` | `0.5` | Delay between batch requests |
| `MAX_RETRIES` | `int` | `3` | Retry attempts per failed download |
| `AUTO_ADJUST` | `bool` | `False` | Keep raw OHLC + adj close separately |
| `OVERLAP_TRADING_SESSIONS` | `int` | `3` | Sessions to re-fetch on update |
| `DB_INSERT_BATCH_SIZE` | `int` | `500` | Records per executemany call |
| `EXCEL_ENGINE` | `str` | `"openpyxl"` | Pandas Excel writer backend |
| `TERMINAL_RESULT_LIMIT` | `int` | `50` | Max rows in terminal result tables |
| `LOG_LEVEL` | `str` | `"INFO"` | Root log level |
| `LOG_MAX_BYTES` | `int` | `10 MB` | Log file size before rotation |
| `PREFS_FILE` | `Path` | `config/user_prefs.json` | Persisted user selections |

---

## 13.6 — Tests — `tests/test_settings.py`

```python
"""Smoke-test that settings.py imports cleanly and paths are consistent."""
from pathlib import Path
from config.settings import (
    PROJECT_ROOT, CONFIG_DIR, DATABASE_PATH, SCANNERS_DIR,
    DEFAULT_UNIVERSE, DEFAULT_LOOKBACK, DATA_INTERVAL,
    BATCH_SIZE, REQUEST_DELAY_SECONDS, MAX_RETRIES,
    OVERLAP_TRADING_SESSIONS, LOG_LEVEL,
)


def test_project_root_is_path():
    assert isinstance(PROJECT_ROOT, Path)

def test_config_dir_inside_project():
    assert CONFIG_DIR.parent == PROJECT_ROOT

def test_database_path_inside_project():
    assert DATABASE_PATH.is_relative_to(PROJECT_ROOT)

def test_scanners_dir_inside_project():
    assert SCANNERS_DIR.is_relative_to(PROJECT_ROOT)

def test_default_universe_valid():
    assert DEFAULT_UNIVERSE in ("nifty50", "nifty500", "custom")

def test_default_lookback_valid():
    valid = {"5y", "3y", "2y", "1y", "6m", "3m", "30d", "15d"}
    assert DEFAULT_LOOKBACK in valid

def test_data_interval_is_daily():
    assert DATA_INTERVAL == "1d"

def test_batch_size_positive():
    assert isinstance(BATCH_SIZE, int) and BATCH_SIZE > 0

def test_request_delay_non_negative():
    assert REQUEST_DELAY_SECONDS >= 0

def test_max_retries_positive():
    assert isinstance(MAX_RETRIES, int) and MAX_RETRIES >= 1

def test_overlap_non_negative():
    assert isinstance(OVERLAP_TRADING_SESSIONS, int) and OVERLAP_TRADING_SESSIONS >= 0

def test_log_level_valid():
    import logging
    assert hasattr(logging, LOG_LEVEL)
```

---

## Acceptance Tests for Stage 13

- [ ] `python3 -c "from config import settings; print('OK')"` prints `OK`.
- [ ] `python3 -m pytest tests/test_settings.py -v` — all pass.
- [ ] No module outside `config/settings.py` contains a hardcoded delay, path, or threshold that also exists in `settings.py`.
- [ ] Changing `BATCH_SIZE` in `settings.py` affects fetcher behavior without editing `fetcher.py`.

---

## Stage Checklist

- [ ] `config/settings.py` finalized with all sections A–I
- [ ] Every constant from earlier stages is defined here (not duplicated elsewhere)
- [ ] `tests/test_settings.py` created and passing
- [ ] Settings reference table is accurate

➡️ **Next: `14_logging_errors.md`**
