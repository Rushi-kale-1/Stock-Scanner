# Stage 12 — Testing Strategy & Complete Test Suite

## Goal

Document the full testing strategy, provide the `pytest` configuration, and list every test file with its coverage scope. All tests must run without network access (yfinance calls are mocked).

---

## Files to Create / Verify

```
tests/
├── __init__.py
├── conftest.py                 ← Shared fixtures and pytest configuration
├── test_universe_manager.py   ← Stage 2 (already defined)
├── test_storage.py            ← Stage 3 (already defined)
├── test_fetcher.py            ← Stage 4 (already defined)
├── test_validator.py          ← Stage 4 (already defined)
├── test_updater.py            ← Stage 5 (already defined)
├── test_data_manager.py       ← Stage 6 (already defined)
├── test_scanner_interface.py  ← Stage 7 (already defined)
├── test_scanner_loader.py     ← Stage 8 (already defined)
├── test_scanner_runner.py     ← Stage 9 (already defined)
└── test_result_manager.py     ← Stage 11 (already defined)

pytest.ini                     ← pytest configuration
```

---

## 12.1 — `pytest.ini`

```ini
[pytest]
testpaths     = tests
python_files  = test_*.py
python_classes= Test*
python_functions = test_*
addopts       = -v --tb=short
log_cli       = true
log_cli_level = WARNING
```

---

## 12.2 — `tests/conftest.py`

```python
"""
tests/conftest.py
=================
Shared fixtures, helpers and test configuration.

Conventions
-----------
- All database fixtures use in-memory SQLite (via tmp_path) — no persistent files.
- All yfinance calls must be mocked — no network access in unit tests.
- All file I/O uses tmp_path fixtures from pytest.
"""

from __future__ import annotations

import pytest
import pandas as pd
from pathlib import Path
from datetime import date, timedelta

from data.storage import get_connection, init_database, upsert_stock, upsert_prices_batch, upsert_sync_status, transaction


# ---------------------------------------------------------------------------
# Shared database fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def clean_db(tmp_path):
    """Empty initialized database."""
    conn = get_connection(tmp_path / "test.db")
    init_database(conn)
    yield conn
    conn.close()


@pytest.fixture
def db_with_reliance(clean_db):
    """Database with RELIANCE.NS loaded with 60 days of data."""
    conn = clean_db
    with transaction(conn):
        upsert_stock(conn, "RELIANCE.NS", company_name="Reliance Industries", sector="Energy")
        records = _generate_price_records("RELIANCE.NS", date(2024, 1, 2), 60)
        upsert_prices_batch(conn, records)
        upsert_sync_status(conn, {
            "symbol":               "RELIANCE.NS",
            "earliest_stored_date": str(records[0]["trading_date"]),
            "latest_stored_date":   str(records[-1]["trading_date"]),
            "last_sync_status":     "success",
            "inserted_records":     len(records),
            "updated_records":      0,
        })
    return conn


# ---------------------------------------------------------------------------
# Price record generator
# ---------------------------------------------------------------------------

def _generate_price_records(symbol: str, start: date, count: int) -> list[dict]:
    """Generate `count` fake weekday price records starting from `start`."""
    records = []
    current = start
    while len(records) < count:
        if current.weekday() < 5:   # skip weekends
            close = 100.0 + len(records) * 0.5
            records.append({
                "symbol":         symbol,
                "trading_date":   current.strftime("%Y-%m-%d"),
                "open":           close - 2.0,
                "high":           close + 3.0,
                "low":            close - 4.0,
                "close":          close,
                "adjusted_close": close * 0.99,
                "volume":         1_000_000 + len(records) * 1000,
            })
        current += timedelta(days=1)
    return records


# Make helper available to test modules that import from conftest
generate_price_records = _generate_price_records


# ---------------------------------------------------------------------------
# Mock yfinance DataFrame factory
# ---------------------------------------------------------------------------

def make_yf_dataframe(symbol: str, dates: list[str]) -> pd.DataFrame:
    """
    Create a minimal yfinance-style single-ticker DataFrame.
    Timestamps are UTC-aware, matching what yfinance returns for NSE tickers.
    """
    idx = pd.to_datetime(dates, utc=True)
    n   = len(dates)
    return pd.DataFrame({
        "Open":      [100.0 + i for i in range(n)],
        "High":      [105.0 + i for i in range(n)],
        "Low":       [98.0  + i for i in range(n)],
        "Close":     [103.0 + i for i in range(n)],
        "Adj Close": [102.0 + i for i in range(n)],
        "Volume":    [1_000_000  for _ in range(n)],
    }, index=idx)
```

---

## 12.3 — Test Coverage Matrix

| Module | Test File | Key Test Cases |
|---|---|---|
| `config/universe_manager.py` | `test_universe_manager.py` | Load CSV · format validation · custom add/remove · duplicate handling |
| `data/storage.py` | `test_storage.py` | Schema init · idempotent init · UPSERT no-duplicate · version tracking |
| `data/fetcher.py` | `test_fetcher.py` | Mock yfinance · empty response · API error · NaN row filtering |
| `data/validator.py` | `test_validator.py` | Valid record · invalid OHLC · negative close · duplicate detection |
| `data/updater.py` | `test_updater.py` | Lookback calc · initial download · no-duplicate on second run · failure isolation |
| `data/calendar.py` | `test_updater.py` | Weekend detection · Republic Day · missing session detection |
| `data/data_manager.py` | `test_data_manager.py` | Context manager · coverage check · cache hit · never-synced classification |
| `core/scanner_interface.py` | `test_scanner_interface.py` | Required constants · missing run · bad history days · ScannerResult validation |
| `core/scanner_loader.py` | `test_scanner_loader.py` | Valid discovery · private skip · syntax error skip · duplicate ID skip |
| `core/scanner_runner.py` | `test_scanner_runner.py` | No match · match · insufficient coverage · exception isolation · duration |
| `core/execution_manager.py` | `test_scanner_runner.py` | Multi-scanner · one failure does not abort others |
| `core/result_manager.py` | `test_result_manager.py` | CSV creation · Excel sheets · no-overwrite · empty input handling |

---

## 12.4 — Running the Full Test Suite

```bash
# Activate virtual environment first
source .venv/bin/activate

# Run all tests
python3 -m pytest

# Run with coverage report (install pytest-cov if needed)
pip install pytest-cov
python3 -m pytest --cov=. --cov-report=term-missing --cov-omit="tests/*,scanners/*"

# Run a specific stage
python3 -m pytest tests/test_storage.py -v
python3 -m pytest tests/test_scanner_loader.py -v

# Run only tests that do NOT require network
python3 -m pytest -m "not live" -v
```

---

## 12.5 — Marking Live Tests

Add a `live` marker for any test that requires real network access:

```python
# In pytest.ini, add:
# markers =
#     live: requires live network access to Yahoo Finance

import pytest

@pytest.mark.live
def test_real_fetch():
    from data.fetcher import fetch_single
    from datetime import date
    records = fetch_single("RELIANCE.NS", date(2024, 1, 2), date(2024, 1, 5))
    assert len(records) > 0
```

Run only live tests:
```bash
python3 -m pytest -m live -v
```

Exclude live tests (CI/offline):
```bash
python3 -m pytest -m "not live" -v
```

---

## 12.6 — Mocking Strategy Reference

All yfinance calls must be mocked using `unittest.mock.patch`:

```python
from unittest.mock import patch
import pandas as pd

@patch("data.fetcher.yf.download")
def test_something(mock_dl):
    # Build a minimal yfinance DataFrame
    mock_dl.return_value = make_yf_dataframe("RELIANCE.NS", ["2024-01-02", "2024-01-03"])

    # Call your function under test
    from data.fetcher import fetch_single
    records = fetch_single("RELIANCE.NS", "2024-01-02", "2024-01-03")

    assert len(records) == 2
    assert mock_dl.called
```

**Key mock patch targets:**

| What to mock | Patch target string |
|---|---|
| yfinance download | `data.fetcher.yf.download` |
| fetcher.fetch_single | `data.updater.fetcher.fetch_single` |
| calendar.is_trading_session | `data.updater.cal.is_trading_session` |

---

## 12.7 — Test Data Policy

| Policy | Rule |
|---|---|
| No real network calls | All yfinance calls mocked in unit tests |
| Deterministic dates | Use fixed dates (e.g. 2024-01-02) not `date.today()` |
| Isolated DB per test | Use `tmp_path` fixture — never share databases between tests |
| No real file writes | Use `tmp_path` for all file I/O in tests |
| No external services | No paid APIs, no cloud, no authentication |

---

## 12.8 — CI Configuration (Optional GitHub Actions)

```yaml
# .github/workflows/tests.yml
name: Test Suite

on: [push, pull_request]

jobs:
  test:
    runs-on: macos-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - run: python -m pytest -m "not live" -v
```

---

## Acceptance Tests for Stage 12

- [ ] `python3 -m pytest -m "not live" -v` — all tests pass with 0 errors.
- [ ] `pytest.ini` exists and `testpaths = tests` is set.
- [ ] `tests/conftest.py` exists with shared fixtures.
- [ ] No test requires live network access unless marked `@pytest.mark.live`.
- [ ] Running the same test twice produces identical results (no test-order dependency).
- [ ] Coverage report shows ≥ 80% across all `data/` and `core/` modules.

---

## Stage Checklist

- [ ] `pytest.ini` created
- [ ] `tests/conftest.py` created with shared fixtures
- [ ] All test files from Stages 2–11 exist
- [ ] `python3 -m pytest -m "not live"` — all pass
- [ ] No hardcoded absolute paths in test files
- [ ] Live tests marked with `@pytest.mark.live`

➡️ **Next: `13_configuration.md`**
