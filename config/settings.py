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

from __future__ import annotations

from pathlib import Path

# ===========================================================================
# A. Filesystem Paths
# ===========================================================================

import shutil
import sys

if getattr(sys, "frozen", False):
    # Packaged .app: code/resources are read-only inside the bundle; user data lives in
    # ~/Library/Application Support/Stock Screener.
    PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    DATA_ROOT = Path.home() / "Library" / "Application Support" / "Stock Screener"
else:
    PROJECT_ROOT = Path(__file__).resolve().parent.parent
    DATA_ROOT = PROJECT_ROOT

CONFIG_DIR     = DATA_ROOT / "config"
UNIVERSE_DIR   = CONFIG_DIR / "universes"
DATABASE_DIR   = DATA_ROOT / "database"
DATABASE_PATH  = DATABASE_DIR / "stock_data.db"
RESULTS_DIR    = DATA_ROOT / "results"
CSV_DIR        = RESULTS_DIR / "csv"
EXCEL_DIR      = RESULTS_DIR / "excel"
LOG_DIR        = RESULTS_DIR / "logs"
SCANNERS_DIR   = PROJECT_ROOT / "scanners"

if DATA_ROOT != PROJECT_ROOT:
    # Seed bundled universe CSVs into the user data dir (never overwrite edited files).
    UNIVERSE_DIR.mkdir(parents=True, exist_ok=True)
    for _f in (PROJECT_ROOT / "config" / "universes").glob("*.csv"):
        if not (UNIVERSE_DIR / _f.name).exists():
            shutil.copy2(_f, UNIVERSE_DIR / _f.name)


# ===========================================================================
# B. Market and Exchange Defaults
# ===========================================================================

EXCHANGE     = "NSE"

# Yahoo Finance appends this suffix for NSE-listed tickers.
# Example: "RELIANCE" → "RELIANCE.NS"
TICKER_SUFFIX = ".NS"

# Default stock universe key. Must match a filename in UNIVERSE_DIR (without .csv).
# Options include "nifty50" | "nifty500" | "custom" | "ipo"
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
