"""
tests/test_validator.py
=======================
Unit tests for data/validator.py
"""
import pytest

from data.validator import ValidationResult, validate_date_format, validate_records


def _record(**kwargs):
    base = {
        "symbol": "TEST.NS",
        "trading_date": "2024-01-02",
        "open": 100.0,
        "high": 105.0,
        "low": 98.0,
        "close": 103.0,
        "adjusted_close": 102.0,
        "volume": 1000000,
    }
    return {**base, **kwargs}


def test_valid_record():
    r = validate_records([_record()])
    assert len(r.valid) == 1
    assert len(r.invalid) == 0
    assert r.is_clean is True


def test_non_positive_close():
    r = validate_records([_record(close=0.0)])
    assert len(r.invalid) == 1
    assert any("close" in i.lower() for i in r.invalid[0]["_issues"])
    assert r.is_clean is False

    r_neg = validate_records([_record(close=-5.0)])
    assert len(r_neg.invalid) == 1


def test_missing_close():
    r = validate_records([_record(close=None)])
    assert len(r.invalid) == 1
    assert any("Missing close price" in i for i in r.invalid[0]["_issues"])


def test_high_less_than_low():
    r = validate_records([_record(high=90.0, low=110.0)])
    assert len(r.invalid) == 1
    assert any("High (90.0) < Low (110.0)" in i for i in r.invalid[0]["_issues"])


def test_close_greater_than_high():
    r = validate_records([_record(high=100.0, close=105.0)])
    assert len(r.invalid) == 1
    assert any("Close (105.0) > High (100.0)" in i for i in r.invalid[0]["_issues"])


def test_close_less_than_low():
    r = validate_records([_record(low=100.0, close=95.0)])
    assert len(r.invalid) == 1
    assert any("Close (95.0) < Low (100.0)" in i for i in r.invalid[0]["_issues"])


def test_open_greater_than_high():
    r = validate_records([_record(high=100.0, open=105.0)])
    assert len(r.invalid) == 1
    assert any("Open (105.0) > High (100.0)" in i for i in r.invalid[0]["_issues"])


def test_open_less_than_low():
    r = validate_records([_record(low=100.0, open=95.0)])
    assert len(r.invalid) == 1
    assert any("Open (95.0) < Low (100.0)" in i for i in r.invalid[0]["_issues"])


def test_non_positive_open_high_low():
    r1 = validate_records([_record(open=0.0)])
    assert len(r1.invalid) == 1
    assert any("Non-positive open" in i for i in r1.invalid[0]["_issues"])

    r2 = validate_records([_record(high=-10.0)])
    assert len(r2.invalid) == 1
    assert any("Non-positive high" in i for i in r2.invalid[0]["_issues"])

    r3 = validate_records([_record(low=0.0)])
    assert len(r3.invalid) == 1
    assert any("Non-positive low" in i for i in r3.invalid[0]["_issues"])


def test_duplicate_records():
    records = [_record(), _record()]   # same symbol+date
    r = validate_records(records)
    assert any("Duplicate" in i for rec in r.invalid for i in rec["_issues"])
    assert len(r.valid) == 1
    assert len(r.invalid) == 1


def test_invalid_date_format():
    r = validate_records([_record(trading_date="not-a-date")])
    assert len(r.invalid) == 1


def test_missing_symbol():
    r = validate_records([_record(symbol="")])
    assert len(r.invalid) == 1


def test_validate_date_format():
    assert validate_date_format("2024-01-02") is True
    assert validate_date_format("2024-13-01") is False   # bad month
    assert validate_date_format("20240102")   is False
    assert validate_date_format("")           is False
    assert validate_date_format("2024-02-30") is False   # Feb 30 does not exist


def test_negative_volume_warning():
    r = validate_records([_record(volume=-1)])
    # Negative volume is an error in this implementation
    assert len(r.invalid) == 1


def test_allows_missing_adj_close_by_default():
    r = validate_records([_record(adjusted_close=None)])
    assert len(r.valid) == 1   # allowed by default


def test_rejects_missing_adj_close_when_strict():
    r = validate_records([_record(adjusted_close=None)], allow_missing_adj_close=False)
    assert len(r.invalid) == 1


def test_non_positive_adj_close():
    r = validate_records([_record(adjusted_close=0.0)])
    assert len(r.invalid) == 1
    assert any("Non-positive adjusted_close" in i for i in r.invalid[0]["_issues"])


def test_partial_record_warning():
    r = validate_records([_record(open=None)])
    # Partial OHLC adds warning
    assert len(r.warnings) == 1
    assert "partial record" in r.warnings[0].lower()


def test_validation_result_summary():
    res = ValidationResult(
        valid=[_record()],
        invalid=[],
        warnings=["Some warning"],
        errors=[],
    )
    assert res.is_clean is True
    assert "Valid: 1" in res.summary()
    assert "Warnings: 1" in res.summary()
