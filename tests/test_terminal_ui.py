"""
Unit tests for core/terminal_ui.py and main.py
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from rich.console import Console

from config import user_prefs
from core import terminal_ui
from core.execution_manager import BulkExecutionSummary
from core.scanner_interface import ScannerMeta
from core.scanner_runner import ExecutionReport
from data.data_manager import DataManager
from data.updater import BulkUpdateSummary


@pytest.fixture(autouse=True)
def isolated_prefs(tmp_path, monkeypatch):
    """Isolate user preferences in a temporary directory for every test."""
    dummy_prefs_file = tmp_path / "user_prefs.json"
    monkeypatch.setattr(user_prefs, "PREFS_FILE", dummy_prefs_file)
    user_prefs.save(dict(user_prefs.DEFAULTS))
    return dummy_prefs_file


@pytest.fixture
def mock_dm():
    """Mock DataManager instance."""
    dm = MagicMock(spec=DataManager)
    dm._db_path = Path("/tmp/mock_db.sqlite")
    dm.get_db_stats.return_value = {
        "total_stocks": 50,
        "total_price_records": 12500,
        "earliest_date": "2023-01-01",
        "latest_date": "2024-01-01",
        "stale_or_problem_stocks": 0,
        "last_sync_timestamp": "2024-01-02 10:00:00",
    }
    return dm


# ===========================================================================
# 1. Constants and Simple Helpers
# ===========================================================================

def test_lookback_options():
    keys = [k for k, _ in terminal_ui.LOOKBACK_OPTIONS]
    assert "5y" in keys
    assert "1y" in keys
    assert "30d" in keys
    assert "custom" in keys
    assert "max" in keys
    assert len(terminal_ui.LOOKBACK_OPTIONS) == 10


def test_print_banner():
    # Banner should run without exception
    terminal_ui._print_banner()


def test_invalid(capsys):
    terminal_ui._invalid()


def test_prompt_choice():
    with patch("core.terminal_ui.Prompt.ask", side_effect=["invalid", "99", "3"]):
        choice = terminal_ui._prompt_choice(5)
        assert choice == 3


def test_press_enter():
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        terminal_ui._press_enter()


def test_guard_scanners():
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        assert terminal_ui._guard_scanners([]) is False
        assert terminal_ui._guard_scanners(["dummy_meta"]) is True


def test_load_symbols_for_universe_nifty50():
    with patch("core.terminal_ui.load_symbols", return_value=["RELIANCE.NS", "TCS.NS"]):
        symbols = terminal_ui._load_symbols_for_universe("nifty50")
        assert symbols == ["RELIANCE.NS", "TCS.NS"]


def test_load_symbols_for_universe_individual():
    user_prefs.set("individual_symbols", ["INFY.NS", "WIPRO.NS"])
    symbols = terminal_ui._load_symbols_for_universe("individual")
    assert symbols == ["INFY.NS", "WIPRO.NS"]


def test_load_symbols_for_universe_error():
    with patch("core.terminal_ui.load_symbols", side_effect=ValueError("Invalid universe")):
        symbols = terminal_ui._load_symbols_for_universe("nonexistent")
        assert symbols == []


def test_print_update_plan():
    terminal_ui._print_update_plan("nifty50", "1y", date(2023, 1, 1), date(2024, 1, 1), 50)


def test_print_update_summary():
    summary = BulkUpdateSummary(
        total=50,
        successful=48,
        failed=1,
        partial=1,
        total_inserted=1000,
        total_updated=200,
        latest_market_date="2024-01-15",
    )
    terminal_ui._print_update_summary(
        summary, "nifty50", "1y", date(2023, 1, 15), date(2024, 1, 15)
    )


def test_print_execution_report_with_results():
    report = ExecutionReport(
        execution_id="test-exec-1",
        scanner_id="momentum_test",
        scanner_name="Momentum Test",
        execution_status="success",
        stocks_processed=10,
        matched_stocks=1,
        execution_duration=1.23,
        results=[{"symbol": "RELIANCE.NS", "signal_date": "2024-01-15", "notes": "RSI > 70"}],
        errors=[],
    )
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        terminal_ui._print_execution_report(report)


def test_print_execution_report_empty_and_errors():
    report = ExecutionReport(
        execution_id="test-exec-2",
        scanner_id="breakout_test",
        scanner_name="Breakout Test",
        execution_status="failed",
        stocks_processed=10,
        matched_stocks=0,
        execution_duration=0.55,
        results=[],
        errors=["Data missing for INFY.NS"],
    )
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        terminal_ui._print_execution_report(report)


def test_print_bulk_summary():
    r1 = ExecutionReport(
        execution_id="id1",
        scanner_id="s1",
        scanner_name="Scanner 1",
        execution_status="success",
        stocks_processed=10,
        matched_stocks=2,
        execution_duration=1.0,
    )
    r2 = ExecutionReport(
        execution_id="id2",
        scanner_id="s2",
        scanner_name="Scanner 2",
        execution_status="failed",
        stocks_processed=10,
        matched_stocks=0,
        execution_duration=0.4,
    )
    summary = BulkExecutionSummary(
        total_scanners=2,
        successful=1,
        failed=1,
        total_matches=2,
        reports=[r1, r2],
    )
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        terminal_ui._print_bulk_summary(summary)


# ===========================================================================
# 2. Menu Logic Tests
# ===========================================================================

def test_main_menu_renders():
    terminal_ui._main_menu()


def test_delete_all_exported_results_confirmed():
    export_mgr = MagicMock()
    export_mgr.delete_all_exports.return_value = {"csv": 2, "excel": 1, "log": 3}

    with patch("core.terminal_ui.Prompt.ask", side_effect=["y", ""]):
        terminal_ui._delete_all_exported_results(export_mgr)

    export_mgr.delete_all_exports.assert_called_once()


def test_universe_selection_menu_choices():
    # 0 -> None
    with patch("core.terminal_ui._prompt_choice", return_value=0):
        assert terminal_ui._universe_selection_menu() is None

    # 1 -> nifty50
    with patch("core.terminal_ui._prompt_choice", return_value=1):
        assert terminal_ui._universe_selection_menu() == "nifty50"

    # 2 -> nifty500
    with patch("core.terminal_ui._prompt_choice", return_value=2):
        assert terminal_ui._universe_selection_menu() == "nifty500"

    # 3 -> custom
    with patch("core.terminal_ui._prompt_choice", return_value=3):
        assert terminal_ui._universe_selection_menu() == "custom"

    # 4 -> individual valid
    with patch("core.terminal_ui._prompt_choice", return_value=4):
        with patch("core.terminal_ui.Prompt.ask", return_value="RELIANCE, TCS.NS"):
            res = terminal_ui._universe_selection_menu()
            assert res == "individual"
            assert user_prefs.get("individual_symbols") == ["RELIANCE.NS", "TCS.NS"]

    # 4 -> individual empty/invalid
    with patch("core.terminal_ui._prompt_choice", return_value=4):
        with patch("core.terminal_ui.Prompt.ask", side_effect=["", ""]):
            res = terminal_ui._universe_selection_menu()
            assert res is None


def test_lookback_menu_standard_and_cancel():
    # 0 -> None
    with patch("core.terminal_ui._prompt_choice", return_value=0):
        assert terminal_ui._lookback_menu() is None

    # 4 -> 1y
    with patch("core.terminal_ui._prompt_choice", return_value=4):
        res = terminal_ui._lookback_menu()
        assert res is not None
        key, start_date, end_date = res
        assert key == "1y"
        assert isinstance(start_date, date)
        assert isinstance(end_date, date)
        assert start_date < end_date


def test_lookback_menu_custom():
    # Choice 10 is custom
    with patch("core.terminal_ui._prompt_choice", return_value=10):
        # 1. Invalid date format
        # 2. End date < Start date
        # 3. Valid dates
        with patch(
            "core.terminal_ui.Prompt.ask",
            side_effect=[
                "not-a-date",
                "2023-01-01",
                "2022-01-01",
                "2023-01-01",
                "2023-06-30",
            ],
        ):
            res = terminal_ui._lookback_menu()
            assert res is not None
            key, start_date, end_date = res
            assert key == "custom"
            assert start_date == date(2023, 1, 1)
            assert end_date == date(2023, 6, 30)


def test_view_scanners_menu_empty():
    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[]):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.view_scanners_menu()


def test_view_scanners_menu_populated():
    meta = ScannerMeta(
        scanner_id="test_scan",
        scanner_name="Test Scanner",
        description="A test scanner",
        version="1.0.0",
        required_history_days=50,
        module_path="scanners/test.py",
        module_name="test",
    )
    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[meta]):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.view_scanners_menu()


def test_data_update_menu_cancelled(mock_dm):
    # Cancel universe
    with patch("core.terminal_ui._universe_selection_menu", return_value=None):
        terminal_ui.data_update_menu(mock_dm)
        mock_dm.update.assert_not_called()

    # Cancel lookback
    with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
        with patch("core.terminal_ui._lookback_menu", return_value=None):
            terminal_ui.data_update_menu(mock_dm)
            mock_dm.update.assert_not_called()

    # Empty symbols
    with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
        with patch(
            "core.terminal_ui._lookback_menu",
            return_value=("1y", date(2023, 1, 1), date(2024, 1, 1)),
        ):
            with patch("core.terminal_ui._load_symbols_for_universe", return_value=[]):
                with patch("core.terminal_ui.Prompt.ask", return_value=""):
                    terminal_ui.data_update_menu(mock_dm)
                    mock_dm.update.assert_not_called()

    # Decline confirmation
    with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
        with patch(
            "core.terminal_ui._lookback_menu",
            return_value=("1y", date(2023, 1, 1), date(2024, 1, 1)),
        ):
            with patch(
                "core.terminal_ui._load_symbols_for_universe",
                return_value=["RELIANCE.NS"],
            ):
                with patch("core.terminal_ui.Prompt.ask", return_value="n"):
                    terminal_ui.data_update_menu(mock_dm)
                    mock_dm.update.assert_not_called()


def test_data_update_menu_proceeds(mock_dm):
    summary = BulkUpdateSummary(total=1, successful=1)
    mock_dm.update.return_value = summary

    with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
        with patch(
            "core.terminal_ui._lookback_menu",
            return_value=("1y", date(2023, 1, 1), date(2024, 1, 1)),
        ):
            with patch(
                "core.terminal_ui._load_symbols_for_universe",
                return_value=["RELIANCE.NS"],
            ):
                with patch("core.terminal_ui.Prompt.ask", side_effect=["y", ""]):
                    terminal_ui.data_update_menu(mock_dm)
                    mock_dm.update.assert_called_once()
                    assert user_prefs.get("last_universe") == "nifty50"
                    assert user_prefs.get("last_lookback") == "1y"


def test_execute_scanner_menu_cancelled(mock_dm):
    meta = ScannerMeta(
        scanner_id="s1",
        scanner_name="S1",
        description="",
        version="1.0",
        required_history_days=10,
        module_path="scanners/s1.py",
        module_name="s1",
    )
    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[meta]):
        # Choice 0 -> Back
        with patch("core.terminal_ui._prompt_choice", return_value=0):
            terminal_ui.execute_scanner_menu(mock_dm)

        # Choice 1, Universe cancelled
        with patch("core.terminal_ui._prompt_choice", side_effect=[1, 5]):
            with patch("core.terminal_ui._universe_selection_menu", return_value=None):
                terminal_ui.execute_scanner_menu(mock_dm)


def test_execute_scanner_menu_success(mock_dm, tmp_path, monkeypatch):
    import core.result_manager as rm
    monkeypatch.setattr(rm, "CSV_DIR", tmp_path / "csv")
    monkeypatch.setattr(rm, "EXCEL_DIR", tmp_path / "excel")
    monkeypatch.setattr(rm, "LOG_DIR", tmp_path / "logs")

    meta = ScannerMeta(
        scanner_id="s1",
        scanner_name="S1",
        description="",
        version="1.0",
        required_history_days=10,
        module_path="scanners/s1.py",
        module_name="s1",
    )
    report = ExecutionReport(
        execution_id="e1",
        scanner_id="s1",
        scanner_name="S1",
        execution_status="success",
        stocks_processed=1,
        matched_stocks=1,
        execution_duration=0.5,
        results=[{"symbol": "TCS.NS", "signal_date": "2024-01-15", "notes": ""}],
    )

    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[meta]):
        with patch("core.terminal_ui._prompt_choice", side_effect=[1, 5]):
            with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
                with patch("core.terminal_ui._load_symbols_for_universe", return_value=["TCS.NS"]):
                    with patch.object(terminal_ui.ExecutionManager, "run_one", return_value=report):
                        with patch("core.terminal_ui.Prompt.ask", return_value=""):
                            terminal_ui.execute_scanner_menu(mock_dm)


def test_execute_multiple_scanners_menu(mock_dm):
    meta1 = ScannerMeta(scanner_id="s1", scanner_name="S1", description="", version="1.0", required_history_days=10, module_path="scanners/s1.py", module_name="s1")
    meta2 = ScannerMeta(scanner_id="s2", scanner_name="S2", description="", version="1.0", required_history_days=10, module_path="scanners/s2.py", module_name="s2")
    summary = BulkExecutionSummary(total_scanners=2, successful=2, total_matches=0, reports=[])

    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[meta1, meta2]):
        # Test invalid index entry
        with patch("core.terminal_ui.Prompt.ask", side_effect=["abc", ""]):
            terminal_ui.execute_multiple_scanners_menu(mock_dm)

        # Test valid indices and run
        with patch("core.terminal_ui.Prompt.ask", side_effect=["1,2", ""]):
            with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
                with patch("core.terminal_ui._load_symbols_for_universe", return_value=["TCS.NS"]):
                    with patch.object(terminal_ui.ExecutionManager, "run_selected", return_value=summary):
                        terminal_ui.execute_multiple_scanners_menu(mock_dm)


def test_execute_all_scanners_menu(mock_dm):
    meta = ScannerMeta(scanner_id="s1", scanner_name="S1", description="", version="1.0", required_history_days=10, module_path="scanners/s1.py", module_name="s1")
    summary = BulkExecutionSummary(total_scanners=1, successful=1, total_matches=0, reports=[])

    with patch.object(terminal_ui.ScannerLoader, "discover", return_value=[meta]):
        with patch("core.terminal_ui._universe_selection_menu", return_value="nifty50"):
            with patch("core.terminal_ui._load_symbols_for_universe", return_value=["TCS.NS"]):
                with patch.object(terminal_ui.ExecutionManager, "run_all", return_value=summary):
                    with patch("core.terminal_ui.Prompt.ask", return_value=""):
                        terminal_ui.execute_all_scanners_menu(mock_dm)


def test_view_history_menu(mock_dm):
    # Empty history
    with patch.object(terminal_ui.ExecutionManager, "get_history", return_value=[]):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.view_history_menu(mock_dm)

    # Populated history
    row = {
        "execution_timestamp": "2024-01-15T12:00:00",
        "scanner_name": "Momentum",
        "stock_universe": "nifty50",
        "execution_status": "success",
        "stocks_processed": 50,
        "matched_stocks": 3,
        "execution_duration": 2.45,
    }
    with patch.object(terminal_ui.ExecutionManager, "get_history", return_value=[row]):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.view_history_menu(mock_dm)


def test_configure_universe_menu(tmp_path, monkeypatch):
    import config.universe_manager as um
    monkeypatch.setattr(um, "UNIVERSE_DIR", tmp_path)

    # 0 -> Back
    with patch("core.terminal_ui._prompt_choice", return_value=0):
        terminal_ui.configure_universe_menu()

    # 1 -> View empty
    with patch("core.terminal_ui._prompt_choice", return_value=1):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.configure_universe_menu()

    # 2 -> Add
    with patch("core.terminal_ui._prompt_choice", return_value=2):
        with patch("core.terminal_ui.Prompt.ask", side_effect=["RELIANCE, TCS", ""]):
            terminal_ui.configure_universe_menu()

    # 1 -> View non-empty
    with patch("core.terminal_ui._prompt_choice", return_value=1):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.configure_universe_menu()

    # 3 -> Remove
    with patch("core.terminal_ui._prompt_choice", return_value=3):
        with patch("core.terminal_ui.Prompt.ask", side_effect=["RELIANCE", ""]):
            terminal_ui.configure_universe_menu()


def test_database_status_menu(mock_dm):
    with patch("core.terminal_ui.Prompt.ask", return_value=""):
        terminal_ui.database_status_menu(mock_dm)
        mock_dm.get_db_stats.assert_called_once()


def test_settings_menu():
    # 0 -> Back
    with patch("core.terminal_ui._prompt_choice", return_value=0):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.settings_menu()

    # 1 -> Reset
    user_prefs.set("default_universe", "custom")
    with patch("core.terminal_ui._prompt_choice", return_value=1):
        with patch("core.terminal_ui.Prompt.ask", return_value=""):
            terminal_ui.settings_menu()
            assert user_prefs.get("default_universe") == "nifty500"


# ===========================================================================
# 3. Main Loop (run_app) & main.py Tests
# ===========================================================================

def test_run_app_exit(mock_dm):
    with patch("core.terminal_ui.DataManager", return_value=mock_dm):
        with patch("core.terminal_ui._prompt_choice", return_value=0):
            with pytest.raises(SystemExit) as excinfo:
                terminal_ui.run_app()
            assert excinfo.value.code == 0


def test_run_app_dispatch_and_error_handling(mock_dm):
    # Simulate selecting option 8 (database_status), then option 9 (raises error), then 0 (exit)
    calls = []

    def mock_status(dm):
        calls.append("status")

    def mock_settings():
        calls.append("settings_error")
        raise RuntimeError("Crash test")

    with patch("core.terminal_ui.DataManager", return_value=mock_dm):
        with patch("core.terminal_ui._prompt_choice", side_effect=[8, 9, 0]):
            with patch("core.terminal_ui.database_status_menu", side_effect=mock_status):
                with patch("core.terminal_ui.settings_menu", side_effect=mock_settings):
                    with patch("core.terminal_ui.Prompt.ask", return_value=""):
                        with pytest.raises(SystemExit):
                            terminal_ui.run_app()

    assert calls == ["status", "settings_error"]


def test_main_ensure_db(tmp_path, monkeypatch):
    import main
    db_file = tmp_path / "main_test.db"
    monkeypatch.setattr(main, "DATABASE_PATH", db_file)

    main._ensure_db()
    assert db_file.exists()


def test_main_entrypoint():
    import main
    with patch("main.configure_logging") as mock_log:
        with patch("main._ensure_db") as mock_db:
            with patch("core.terminal_ui.run_app") as mock_ui:
                main.main()
                mock_log.assert_called_once()
                mock_db.assert_called_once()
                mock_ui.assert_called_once()
