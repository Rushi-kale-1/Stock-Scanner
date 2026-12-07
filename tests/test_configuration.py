"""
tests/test_configuration.py
===========================
Unit tests for config/settings.py and config/user_prefs.py.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import pytest

from config import settings
from config import user_prefs


# ===========================================================================
# Settings Tests
# ===========================================================================

def test_project_root_is_path():
    assert isinstance(settings.PROJECT_ROOT, Path)
    assert settings.PROJECT_ROOT.exists()


def test_config_dir_inside_project():
    assert settings.CONFIG_DIR.parent == settings.PROJECT_ROOT


def test_database_path_inside_project():
    assert settings.DATABASE_PATH.is_relative_to(settings.PROJECT_ROOT)
    assert settings.DATABASE_DIR.is_relative_to(settings.PROJECT_ROOT)


def test_scanners_dir_inside_project():
    assert settings.SCANNERS_DIR.is_relative_to(settings.PROJECT_ROOT)


def test_results_and_subdirs():
    assert settings.RESULTS_DIR.is_relative_to(settings.PROJECT_ROOT)
    assert settings.CSV_DIR.is_relative_to(settings.RESULTS_DIR)
    assert settings.EXCEL_DIR.is_relative_to(settings.RESULTS_DIR)
    assert settings.LOG_DIR.is_relative_to(settings.RESULTS_DIR)


def test_market_defaults():
    assert settings.EXCHANGE == "NSE"
    assert settings.TICKER_SUFFIX == ".NS"
    assert settings.DEFAULT_UNIVERSE in ("nifty50", "nifty500", "custom")
    valid_lookbacks = {"5y", "3y", "2y", "1y", "6m", "3m", "30d", "15d", "custom"}
    assert settings.DEFAULT_LOOKBACK in valid_lookbacks
    assert settings.DATA_INTERVAL == "1d"
    assert settings.DATA_PROVIDER == "yfinance"
    assert settings.DATABASE_BACKEND == "SQLite"


def test_data_fetching_constants():
    assert isinstance(settings.BATCH_SIZE, int) and settings.BATCH_SIZE > 0
    assert settings.REQUEST_DELAY_SECONDS >= 0
    assert isinstance(settings.MAX_RETRIES, int) and settings.MAX_RETRIES >= 1
    assert isinstance(settings.AUTO_ADJUST, bool)
    assert settings.REQUEST_TIMEOUT_SECONDS > 0


def test_incremental_update_constants():
    assert isinstance(settings.OVERLAP_TRADING_SESSIONS, int) and settings.OVERLAP_TRADING_SESSIONS >= 0
    assert isinstance(settings.GAP_DETECTION_LOOKBACK_DAYS, int) and settings.GAP_DETECTION_LOOKBACK_DAYS >= 1


def test_database_constants():
    assert settings.WAL_AUTOCHECKPOINT is None or isinstance(settings.WAL_AUTOCHECKPOINT, int)
    assert isinstance(settings.DB_INSERT_BATCH_SIZE, int) and settings.DB_INSERT_BATCH_SIZE > 0


def test_export_and_results_constants():
    assert settings.EXCEL_ENGINE == "openpyxl"
    assert isinstance(settings.TERMINAL_RESULT_LIMIT, int) and settings.TERMINAL_RESULT_LIMIT > 0
    assert isinstance(settings.HISTORY_DISPLAY_LIMIT, int) and settings.HISTORY_DISPLAY_LIMIT > 0


def test_logging_constants():
    assert hasattr(logging, settings.LOG_LEVEL)
    assert isinstance(settings.LOG_LEVELS, dict)
    for name, lvl in settings.LOG_LEVELS.items():
        assert isinstance(name, str)
        if lvl is not None:
            assert hasattr(logging, lvl)
    assert isinstance(settings.LOG_MAX_BYTES, int) and settings.LOG_MAX_BYTES > 0
    assert isinstance(settings.LOG_BACKUP_COUNT, int) and settings.LOG_BACKUP_COUNT >= 0


def test_terminal_ui_constants():
    assert settings.CONSOLE_WIDTH is None or isinstance(settings.CONSOLE_WIDTH, int)
    assert isinstance(settings.USE_RICH_EMOJI, bool)


def test_prefs_file_constant():
    assert settings.PREFS_FILE.is_relative_to(settings.CONFIG_DIR)


# ===========================================================================
# User Preferences Tests
# ===========================================================================

def test_user_prefs_load_default_when_no_file(tmp_path, monkeypatch):
    dummy_prefs_file = tmp_path / "user_prefs.json"
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)

    prefs = user_prefs.load()
    assert prefs == user_prefs.DEFAULTS
    assert prefs["default_universe"] == "nifty500"
    assert prefs["default_lookback"] == "1y"


def test_user_prefs_save_and_load(tmp_path, monkeypatch):
    dummy_prefs_file = tmp_path / "subdir" / "user_prefs.json"
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)

    custom = {
        "default_universe": "nifty50",
        "default_lookback": "6m",
        "last_universe": "nifty50",
        "last_lookback": "6m",
        "custom_key": 42,
    }
    user_prefs.save(custom)

    assert dummy_prefs_file.exists()
    loaded = user_prefs.load()
    assert loaded["default_universe"] == "nifty50"
    assert loaded["default_lookback"] == "6m"
    assert loaded["custom_key"] == 42


def test_user_prefs_get_and_set(tmp_path, monkeypatch):
    dummy_prefs_file = tmp_path / "user_prefs.json"
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)

    assert user_prefs.get("default_universe") == "nifty500"
    assert user_prefs.get("non_existent") is None

    user_prefs.set("default_universe", "custom")
    assert user_prefs.get("default_universe") == "custom"

    user_prefs.set("new_option", "active")
    assert user_prefs.get("new_option") == "active"

    # Verify persisted to file
    data = json.loads(dummy_prefs_file.read_text(encoding="utf-8"))
    assert data["default_universe"] == "custom"
    assert data["new_option"] == "active"


def test_user_prefs_corrupted_json(tmp_path, monkeypatch, caplog):
    dummy_prefs_file = tmp_path / "user_prefs.json"
    dummy_prefs_file.write_text("{broken json: 123", encoding="utf-8")
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)

    with caplog.at_level(logging.WARNING):
        loaded = user_prefs.load()
        assert loaded == user_prefs.DEFAULTS
        assert any("Could not read prefs file" in record.message for record in caplog.records)


def test_user_prefs_save_failure(tmp_path, monkeypatch, caplog):
    dummy_prefs_file = tmp_path / "protected" / "user_prefs.json"
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)

    # Monkeypatch mkdir to raise an exception
    def bad_mkdir(*args, **kwargs):
        raise OSError("Read-only filesystem")

    monkeypatch.setattr(Path, "mkdir", bad_mkdir)

    with caplog.at_level(logging.WARNING):
        user_prefs.save({"a": 1})
        assert any("Could not save prefs" in record.message for record in caplog.records)
