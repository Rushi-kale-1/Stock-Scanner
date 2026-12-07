"""
tests/test_logging.py
=====================
Unit tests for config/logging_config.py and scripts/inspect_logs.py.
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import pytest

from config import logging_config
from config.logging_config import LOG_FORMAT, DATE_FORMAT
import scripts.inspect_logs as inspect_logs


@pytest.fixture
def temp_log_dir(tmp_path, monkeypatch):
    test_logs = tmp_path / "logs"
    monkeypatch.setattr(logging_config, "LOG_DIR", test_logs)
    monkeypatch.setattr(inspect_logs, "LOG_DIR", test_logs)
    return test_logs


def test_configure_logging_creates_directory_and_handlers(temp_log_dir):
    logging_config.configure_logging(verbose_console=False)

    assert temp_log_dir.exists()
    root = logging.getLogger()
    assert root.level == logging.DEBUG

    # Check root has app file handler and console handler
    file_handlers = [h for h in root.handlers if isinstance(h, RotatingFileHandler)]
    stream_handlers = [h for h in root.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)]
    assert len(file_handlers) >= 1
    assert len(stream_handlers) >= 1

    app_handler = file_handlers[0]
    assert Path(app_handler.baseFilename).name == "app.log"
    assert stream_handlers[0].level == logging.WARNING


def test_configure_logging_verbose_console(temp_log_dir):
    logging_config.configure_logging(verbose_console=True)

    root = logging.getLogger()
    stream_handlers = [h for h in root.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)]
    assert len(stream_handlers) >= 1
    assert stream_handlers[0].level == logging.INFO


def test_specialized_subsystem_handlers(temp_log_dir):
    logging_config.configure_logging()

    expected = {
        "data.fetcher": "data_fetch.log",
        "data.updater": "sync.log",
        "data.storage": "db.log",
        "core.scanner_loader": "scanners.log",
        "core.scanner_runner": "scanners.log",
    }

    for logger_name, log_file_name in expected.items():
        logger = logging.getLogger(logger_name)
        handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(handlers) == 1, f"Expected 1 RotatingFileHandler for {logger_name}"
        assert Path(handlers[0].baseFilename).name == log_file_name


def test_idempotent_configure_logging(temp_log_dir):
    # Call configure_logging multiple times
    logging_config.configure_logging()
    logging_config.configure_logging()
    logging_config.configure_logging()

    fetcher_logger = logging.getLogger("data.fetcher")
    file_handlers = [h for h in fetcher_logger.handlers if isinstance(h, RotatingFileHandler)]
    assert len(file_handlers) == 1


def test_log_file_writes(temp_log_dir):
    logging_config.configure_logging(verbose_console=False)

    root_logger = logging.getLogger("app_test")
    root_logger.info("Application starting test")

    fetcher_logger = logging.getLogger("data.fetcher")
    fetcher_logger.warning("Fetcher warning line")

    updater_logger = logging.getLogger("data.updater")
    updater_logger.info("Sync updater line")

    storage_logger = logging.getLogger("data.storage")
    storage_logger.warning("Storage db warning line")

    loader_logger = logging.getLogger("core.scanner_loader")
    loader_logger.info("Scanner loader line")

    runner_logger = logging.getLogger("core.scanner_runner")
    runner_logger.info("Scanner runner line")

    # Flush all handlers
    for name in ("data.fetcher", "data.updater", "data.storage", "core.scanner_loader", "core.scanner_runner"):
        for h in logging.getLogger(name).handlers:
            h.flush()
    for h in logging.getLogger().handlers:
        h.flush()

    assert (temp_log_dir / "app.log").exists()
    assert (temp_log_dir / "data_fetch.log").exists()
    assert (temp_log_dir / "sync.log").exists()
    assert (temp_log_dir / "db.log").exists()
    assert (temp_log_dir / "scanners.log").exists()

    fetch_content = (temp_log_dir / "data_fetch.log").read_text(encoding="utf-8")
    assert "Fetcher warning line" in fetch_content

    sync_content = (temp_log_dir / "sync.log").read_text(encoding="utf-8")
    assert "Sync updater line" in sync_content

    db_content = (temp_log_dir / "db.log").read_text(encoding="utf-8")
    assert "Storage db warning line" in db_content

    scanners_content = (temp_log_dir / "scanners.log").read_text(encoding="utf-8")
    assert "Scanner loader line" in scanners_content
    assert "Scanner runner line" in scanners_content


def test_noisy_loggers_silenced(temp_log_dir):
    logging_config.configure_logging()

    for noisy in ("yfinance", "urllib3", "peewee", "curl_cffi"):
        assert logging.getLogger(noisy).level == logging.WARNING


def test_inspect_logs_nonexistent_dir(tmp_path, monkeypatch, capsys):
    missing_dir = tmp_path / "nonexistent_logs"
    monkeypatch.setattr(inspect_logs, "LOG_DIR", missing_dir)
    monkeypatch.setattr(sys, "argv", ["inspect_logs.py"])

    inspect_logs.main()
    captured = capsys.readouterr().out
    assert "does not exist yet" in captured


def test_inspect_logs_parsing(temp_log_dir, monkeypatch, capsys):
    temp_log_dir.mkdir(parents=True, exist_ok=True)
    test_log = temp_log_dir / "app.log"
    test_log.write_text(
        "2026-11-14 10:00:00 | INFO     | main:1 | Normal start\n"
        "2026-11-14 10:00:01 | WARNING  | main:2 | Deprecation notice\n"
        "2026-11-14 10:00:02 | ERROR    | main:3 | Critical failure occurred\n"
        "2026-11-14 10:00:03 | INFO     | main:4 | Resumed\n",
        encoding="utf-8",
    )

    # Test default
    monkeypatch.setattr(sys, "argv", ["inspect_logs.py"])
    inspect_logs.main()
    out = capsys.readouterr().out
    assert "Deprecation notice" in out
    assert "Critical failure occurred" in out
    assert "Normal start" not in out
    assert "Resumed" not in out

    # Test limit argument
    monkeypatch.setattr(sys, "argv", ["inspect_logs.py", "--limit", "1"])
    inspect_logs.main()
    out2 = capsys.readouterr().out
    assert "Critical failure occurred" in out2
    assert "Deprecation notice" not in out2

    # Test positional limit argument
    monkeypatch.setattr(sys, "argv", ["inspect_logs.py", "1"])
    inspect_logs.main()
    out3 = capsys.readouterr().out
    assert "Critical failure occurred" in out3
    assert "Deprecation notice" not in out3
