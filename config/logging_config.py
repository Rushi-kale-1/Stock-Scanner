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
        try:
            handler.close()
        except Exception:
            pass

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
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler):
            logger.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass
    handler = RotatingFileHandler(
        path,
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    handler.setLevel(level)
    handler.setFormatter(formatter)
    logger.addHandler(handler)
