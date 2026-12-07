"""Unit tests for core/scanner_interface.py"""
import types
import pytest
import pandas as pd

from core.scanner_interface import (
    REQUIRED_CONSTANTS,
    BaseScanner,
    ScannerMeta,
    ScannerProtocol,
    ScannerResult,
    extract_scanner_meta,
    validate_scanner_module,
)
import scanners._example_template as example_template


def _make_valid_module(**overrides):
    """Create a minimal valid scanner module."""
    m = types.ModuleType("test_scanner")
    m.SCANNER_ID            = "test_scanner"
    m.SCANNER_NAME          = "Test Scanner"
    m.DESCRIPTION           = "A test"
    m.VERSION               = "1.0.0"
    m.REQUIRED_HISTORY_DAYS = 30
    m.run                   = lambda data, config: []
    for k, v in overrides.items():
        setattr(m, k, v)
    return m


# --- validate_scanner_module ---

def test_valid_module_no_errors():
    m = _make_valid_module()
    errors = validate_scanner_module(m)
    assert errors == []


def test_missing_scanner_id():
    m = _make_valid_module()
    del m.SCANNER_ID
    errors = validate_scanner_module(m)
    assert any("SCANNER_ID" in e for e in errors)


def test_empty_scanner_name():
    m = _make_valid_module(SCANNER_NAME="")
    errors = validate_scanner_module(m)
    assert any("SCANNER_NAME" in e for e in errors)


def test_whitespace_only_constant():
    m = _make_valid_module(DESCRIPTION="   ")
    errors = validate_scanner_module(m)
    assert any("DESCRIPTION" in e for e in errors)


def test_none_constant():
    m = _make_valid_module(VERSION=None)
    errors = validate_scanner_module(m)
    assert any("VERSION" in e for e in errors)


def test_missing_run_function():
    m = _make_valid_module()
    del m.run
    errors = validate_scanner_module(m)
    assert any("run" in e for e in errors)


def test_non_callable_run():
    m = _make_valid_module(run="not_callable")
    errors = validate_scanner_module(m)
    assert any("not callable" in e for e in errors)


def test_invalid_required_history_days_zero():
    m = _make_valid_module(REQUIRED_HISTORY_DAYS=0)
    errors = validate_scanner_module(m)
    assert any("REQUIRED_HISTORY_DAYS" in e for e in errors)


def test_invalid_required_history_days_negative():
    m = _make_valid_module(REQUIRED_HISTORY_DAYS=-5)
    errors = validate_scanner_module(m)
    assert any("REQUIRED_HISTORY_DAYS" in e for e in errors)


def test_invalid_required_history_days_bool():
    m = _make_valid_module(REQUIRED_HISTORY_DAYS=True)
    errors = validate_scanner_module(m)
    assert any("REQUIRED_HISTORY_DAYS" in e for e in errors)


def test_invalid_required_history_days_string():
    m = _make_valid_module(REQUIRED_HISTORY_DAYS="30")
    errors = validate_scanner_module(m)
    assert any("REQUIRED_HISTORY_DAYS" in e for e in errors)


def test_example_template_module_is_valid():
    errors = validate_scanner_module(example_template)
    assert errors == []


# --- extract_scanner_meta ---

def test_extract_meta():
    m = _make_valid_module()
    meta = extract_scanner_meta(m, "/fake/path/test_scanner.py")
    assert meta.scanner_id == "test_scanner"
    assert meta.scanner_name == "Test Scanner"
    assert meta.description == "A test"
    assert meta.version == "1.0.0"
    assert meta.required_history_days == 30
    assert meta.module_path == "/fake/path/test_scanner.py"
    assert meta.module_name == "test_scanner"
    assert "Test Scanner" in str(meta)
    assert "test_scanner" in str(meta)
    assert "30" in str(meta)


# --- ScannerResult ---

def test_scanner_result_to_dict():
    r = ScannerResult(
        symbol="RELIANCE.NS",
        signal_date="2024-01-15",
        metrics={"rsi": 72.5},
        notes="High RSI",
    )
    d = r.to_dict()
    assert d["symbol"] == "RELIANCE.NS"
    assert d["signal_date"] == "2024-01-15"
    assert d["metrics"]["rsi"] == 72.5
    assert d["notes"] == "High RSI"


def test_scanner_result_validate_ok():
    r = ScannerResult(symbol="TCS.NS", signal_date="2024-01-15")
    assert r.validate() == []
    assert r.metrics == {}
    assert r.notes == ""


def test_scanner_result_validate_bad_date():
    r = ScannerResult(symbol="TCS.NS", signal_date="not-a-date")
    errors = r.validate()
    assert any("signal_date" in e for e in errors)


def test_scanner_result_validate_empty_date():
    r = ScannerResult(symbol="TCS.NS", signal_date="")
    errors = r.validate()
    assert any("signal_date" in e for e in errors)


def test_scanner_result_validate_empty_symbol():
    r = ScannerResult(symbol="", signal_date="2024-01-15")
    errors = r.validate()
    assert any("symbol" in e for e in errors)


# --- BaseScanner & Protocol ---

def test_base_scanner_defaults_and_run_not_implemented():
    scanner = BaseScanner()
    assert scanner.SCANNER_ID == ""
    assert scanner.VERSION == "1.0.0"
    assert scanner.REQUIRED_HISTORY_DAYS == 1
    assert scanner.get_default_config() == {}

    with pytest.raises(NotImplementedError):
        scanner.run({}, {})


def test_base_scanner_subclass():
    class CustomScanner(BaseScanner):
        SCANNER_ID = "custom"
        SCANNER_NAME = "Custom"
        DESCRIPTION = "Desc"
        VERSION = "1.0.0"
        REQUIRED_HISTORY_DAYS = 10

        def run(self, data, config):
            return [ScannerResult(symbol="INFY.NS", signal_date="2024-01-15")]

    cs = CustomScanner()
    results = cs.run({}, {})
    assert len(results) == 1
    assert results[0].symbol == "INFY.NS"


def test_required_constants_list():
    assert set(REQUIRED_CONSTANTS) == {
        "SCANNER_ID",
        "SCANNER_NAME",
        "DESCRIPTION",
        "VERSION",
        "REQUIRED_HISTORY_DAYS",
    }


def test_example_template_execution():
    # Test example_template get_default_config and run
    cfg = example_template.get_default_config()
    assert "threshold" in cfg
    # Empty data -> empty results
    res = example_template.run({}, cfg)
    assert res == []
