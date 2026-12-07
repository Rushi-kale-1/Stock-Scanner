"""
tests/test_settings.py
======================
Smoke-test that settings.py imports cleanly and paths are consistent.
"""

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
    valid = {"5y", "3y", "2y", "1y", "6m", "3m", "30d", "15d", "custom"}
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
