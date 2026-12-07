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


def test_load_universe_file_and_symbols(tmp_path):
    from config.universe_manager import load_universe_file, load_symbols_from_file

    csv_path = tmp_path / "test_custom_universe.csv"
    csv_path.write_text("symbol,company_name,sector\nINFY.NS,Infosys Ltd.,IT\nTCS.NS,TCS Ltd.,IT\n", encoding="utf-8")

    records = load_universe_file(csv_path)
    assert len(records) == 2
    assert records[0].symbol == "INFY.NS"
    assert records[0].company_name == "Infosys Ltd."
    assert records[0].sector == "IT"

    symbols = load_symbols_from_file(csv_path)
    assert symbols == ["INFY.NS", "TCS.NS"]


def test_list_exported_universe_files(tmp_path, monkeypatch):
    import config.universe_manager as um
    monkeypatch.setattr("config.settings.CSV_DIR", tmp_path)

    f1 = tmp_path / "file1.csv"
    f2 = tmp_path / "file2.csv"
    f1.write_text("symbol,company_name,sector\nRELIANCE.NS,Reliance,Energy\n")
    f2.write_text("symbol,company_name,sector\nTCS.NS,TCS,IT\n")

    files = um.list_exported_universe_files()
    assert len(files) == 2
    assert f1 in files
    assert f2 in files

