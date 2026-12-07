# Stage 14 — Logging and Error Handling

## Goal

Define and implement the unified logging system and error-handling policies across all modules. Ensure that user-facing terminal output remains clean and actionable while exhaustive technical diagnostic logs are captured and preserved in rotating log files.

---

## Files to Create / Modify

```
config/
└── logging_config.py     ← Central logging configuration and log rotation setup

main.py                   ← Initialize logging using logging_config.py
```

---

## 14.1 — Logging Principles & Subsystems

To keep the Rich terminal interface uncluttered while allowing deep post-run diagnostics, logging is partitioned into separate channels and levels:

| Subsystem | Logger Name | Target Log File | Console Level | File Level | Purpose |
|---|---|---|---|---|---|
| **Data Fetcher** | `data.fetcher` | `results/logs/data_fetch.log` | ERROR | DEBUG | yfinance network calls, raw responses, retry attempts |
| **Data Updater** | `data.updater` | `results/logs/sync.log` | WARNING | INFO | Range calculations, overlap fetches, gap detection |
| **Storage Layer** | `data.storage` | `results/logs/db.log` | ERROR | DEBUG | SQLite transactions, schema migrations, batch queries |
| **Scanner Loader** | `core.scanner_loader` | `results/logs/scanners.log` | WARNING | INFO | Module discovery, validation warnings, dropped files |
| **Scanner Runner** | `core.scanner_runner` | `results/logs/scanners.log` | WARNING | INFO | Strategy execution times, per-symbol errors, exceptions |
| **Application Root** | `root` / `main` | `results/logs/app.log` | WARNING | INFO | Startup, shutdown, menu selections, fatal errors |

---

## 14.2 — Error Handling Taxonomy & Recovery Policies

The screener is an unattended / batch-oriented pipeline for historical market data. It must never terminate abruptly due to transient or localized data anomalies.

### 1. Network / Yahoo Finance Errors
- **Scenario:** Connection timeout, HTTP 429 Too Many Requests, DNS resolution failure.
- **Handling:** Caught inside `_download_with_retry` in `data/fetcher.py`.
- **Policy:** Exponential backoff retry up to `MAX_RETRIES`. If all retries fail, return an empty DataFrame or error status. Record error in `sync_status.last_error`. Continue to the next batch/ticker.

### 2. Invalid or Delisted Tickers
- **Scenario:** Ticker returns empty DataFrame or HTTP 404 from Yahoo Finance.
- **Handling:** Marked as `failed` in `sync_status`. Logged at `WARNING` in `sync.log`.
- **Policy:** Never raise an uncaught exception. The remainder of the universe continues to process.

### 3. Data Integrity & Validation Anomalies
- **Scenario:** Corrupted row where `High < Low`, non-positive `Close`, or duplicate `(symbol, trading_date)`.
- **Handling:** Evaluated in `data/validator.py`.
- **Policy:** Invalid records are partitioned into `ValidationResult.invalid` with diagnostic tags (`_issues`). Valid rows in the batch are still ingested via SQLite UPSERT.

### 4. Broken or Incompatible Scanner Modules
- **Scenario:** A file in `scanners/` has syntax errors, missing constants, or non-callable `run`.
- **Handling:** Evaluated in `core/scanner_loader.py`.
- **Policy:** Logged as a warning to `scanners.log`. Discarded from the active scanner list. The terminal UI displays discovered valid scanners without crashing.

### 5. Runtime Scanner Strategy Failures
- **Scenario:** Scanner's `run()` throws `ZeroDivisionError`, `KeyError`, or `IndexError` on a specific stock.
- **Handling:** Wrapped in `_safe_run` inside `core/scanner_runner.py`.
- **Policy:** Exception caught, stack trace written to `results/logs/scanners.log`. Report marked as `partial` or `failed`. Remaining scanners and stocks continue to execute.

---

## 14.3 — `config/logging_config.py`

```python
"""
config/logging_config.py
========================
Unified logging setup with file rotation and clean console separation.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path

from config.settings import (
    LOG_DIR,
    LOG_LEVEL,
    LOG_LEVELS,
    LOG_MAX_BYTES,
    LOG_BACKUP_COUNT,
)

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s:%(lineno)d | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def configure_logging(verbose_console: bool = False) -> None:
    """
    Initialize all file handlers and stream handlers.
    Safe to call multiple times (clears existing handlers).
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)  # Capture all events; handlers filter

    # Remove existing handlers to avoid duplicates
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    # -----------------------------------------------------------------------
    # 1. Main App Rotating File Handler
    # -----------------------------------------------------------------------
    app_log_path = LOG_DIR / "app.log"
    app_file_handler = RotatingFileHandler(
        app_log_path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    app_file_handler.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))
    app_file_handler.setFormatter(formatter)
    root_logger.addHandler(app_file_handler)

    # -----------------------------------------------------------------------
    # 2. Subsystem Specialized Handlers
    # -----------------------------------------------------------------------
    _attach_file_handler("data.fetcher", LOG_DIR / "data_fetch.log", logging.DEBUG, formatter)
    _attach_file_handler("data.updater", LOG_DIR / "sync.log", logging.DEBUG, formatter)
    _attach_file_handler("data.storage", LOG_DIR / "db.log", logging.DEBUG, formatter)
    _attach_file_handler("core.scanner_loader", LOG_DIR / "scanners.log", logging.DEBUG, formatter)
    _attach_file_handler("core.scanner_runner", LOG_DIR / "scanners.log", logging.DEBUG, formatter)

    # -----------------------------------------------------------------------
    # 3. Console Stream Handler (Clean output for UI)
    # -----------------------------------------------------------------------
    console_handler = logging.StreamHandler(sys.stderr)
    # If verbose, show INFO, otherwise only WARNING & ERROR
    console_level = logging.INFO if verbose_console else logging.WARNING
    console_handler.setLevel(console_level)
    console_handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    root_logger.addHandler(console_handler)

    # -----------------------------------------------------------------------
    # 4. Silence noisy third-party libraries
    # -----------------------------------------------------------------------
    for noisy in ("yfinance", "urllib3", "peewee", "curl_cffi"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # Apply subsystem overrides from settings
    for logger_name, level_name in LOG_LEVELS.items():
        if level_name:
            lvl = getattr(logging, level_name, None)
            if lvl is not None:
                logging.getLogger(logger_name).setLevel(lvl)


def _attach_file_handler(
    logger_name: str,
    path: Path,
    level: int,
    formatter: logging.Formatter,
) -> None:
    logger = logging.getLogger(logger_name)
    handler = RotatingFileHandler(
        path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(formatter)
    logger.addHandler(handler)
```

---

## 14.4 — Diagnostic Log Analysis Script

Create a helper script in `scripts/inspect_logs.py` to allow the user or developer to quickly triage sync failures and scanner exceptions:

```python
"""
scripts/inspect_logs.py
=======================
CLI helper to inspect recent errors and warnings across screener logs.
Usage:
    python3 scripts/inspect_logs.py [--limit 20]
"""

import sys
from pathlib import Path
from config.settings import LOG_DIR


def main():
    limit = 20
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        limit = int(sys.argv[1])

    print(f"=== Scanning recent errors in {LOG_DIR} (last {limit} lines) ===\n")
    for log_file in sorted(LOG_DIR.glob("*.log")):
        print(f"--- File: {log_file.name} ---")
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        error_lines = [ln for ln in lines if "ERROR" in ln or "WARNING" in ln]
        for ln in error_lines[-limit:]:
            print(f"  {ln}")
        print()


if __name__ == "__main__":
    main()
```

---

## Acceptance Tests for Stage 14

- [ ] Running `main.py` creates `results/logs/app.log` and specialized log files when actions execute.
- [ ] Log files rotate once they reach `LOG_MAX_BYTES`.
- [ ] No unhandled Python tracebacks leak onto the Rich terminal UI during normal or error flows.
- [ ] `scripts/inspect_logs.py` runs cleanly and extracts warning/error lines.

---

## Stage Checklist

- [ ] `config/logging_config.py` implemented
- [ ] Dedicated log targets created for fetcher, updater, storage, and scanners
- [ ] Unhandled exception barriers established in `fetcher.py` and `scanner_runner.py`
- [ ] `scripts/inspect_logs.py` created for rapid diagnostics

➡️ **Next: `15_acceptance_checklist.md`**
