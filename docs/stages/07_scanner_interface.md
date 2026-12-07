# Stage 7 — Scanner Interface & Plugin Contract

## Goal

Define the standardized scanner contract (Protocol + ABC), the metadata schema, and the result structure that all future scanner modules must follow. No actual strategies are implemented here — only the interface.

---

## Files to Create

```
core/
└── scanner_interface.py    ← Protocol, ABC, metadata, result types

scanners/
└── _example_template.py    ← Reference template (private — prefixed with _)
```

---

## 7.1 — Design Decisions

| Decision | Rationale |
|---|---|
| Use `typing.Protocol` as the primary contract | Structural subtyping — no mandatory inheritance |
| Also provide `BaseScanner` ABC | Optional; gives IDE support and default method implementations |
| All module-level constants are required | Simple, reflection-friendly discovery without metaclass magic |
| `run()` returns `list[ScannerResult]` | Typed, structured; not a raw dict or DataFrame |
| `REQUIRED_HISTORY_DAYS` is an integer | Loader and runner use it to verify coverage before calling `run()` |
| Modules prefixed with `_` are ignored | Private helpers and the template are not auto-discovered |

---

## 7.2 — `core/scanner_interface.py`

```python
"""
core/scanner_interface.py
=========================
Defines the standardized scanner contract for the Indian Stock Screener.

Every scanner module in the `scanners/` directory must expose:

Required module-level constants
--------------------------------
SCANNER_ID             : str   — unique snake_case identifier
SCANNER_NAME           : str   — human-readable display name
DESCRIPTION            : str   — one-line description of what the scanner detects
VERSION                : str   — semantic version string, e.g. "1.0.0"
REQUIRED_HISTORY_DAYS  : int   — minimum trading sessions the scanner needs

Required module-level function
--------------------------------
run(data: dict[str, pd.DataFrame], config: dict) -> list[ScannerResult]

Optional
--------
get_default_config() -> dict   — returns scanner-specific default configuration

Modules prefixed with `_` are ignored by the loader.
Modules that do not expose the required constants/function are skipped
(a warning is logged; the application continues).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol, runtime_checkable

import pandas as pd


# ---------------------------------------------------------------------------
# Result structure
# ---------------------------------------------------------------------------

@dataclass
class ScannerResult:
    """
    Standardized result for a single matched stock.

    Required fields
    ---------------
    symbol      : Ticker that matched the scanner's condition.
    signal_date : The trading date on which the signal occurred (YYYY-MM-DD).

    Optional fields
    ---------------
    metrics     : dict of scanner-specific calculated values, e.g.:
                  {"rsi": 72.5, "volume_ratio": 2.1, "52w_high": 1823.0}
                  These will be serialized to JSON in the database.
    notes       : Human-readable explanation of why this stock matched.
    """

    symbol:      str
    signal_date: str                              # YYYY-MM-DD
    metrics:     dict[str, Any] = field(default_factory=dict)
    notes:       str            = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol":      self.symbol,
            "signal_date": self.signal_date,
            "metrics":     self.metrics,
            "notes":       self.notes,
        }

    def validate(self) -> list[str]:
        """Return a list of validation errors (empty = valid)."""
        errors: list[str] = []
        if not self.symbol:
            errors.append("ScannerResult.symbol is empty.")
        if not self.signal_date:
            errors.append("ScannerResult.signal_date is empty.")
        else:
            try:
                datetime.strptime(self.signal_date, "%Y-%m-%d")
            except ValueError:
                errors.append(
                    f"ScannerResult.signal_date format invalid: {self.signal_date!r}"
                )
        return errors


# ---------------------------------------------------------------------------
# Scanner metadata
# ---------------------------------------------------------------------------

@dataclass
class ScannerMeta:
    """
    Metadata extracted from a discovered scanner module.
    Populated by the scanner loader.
    """

    scanner_id:            str
    scanner_name:          str
    description:           str
    version:               str
    required_history_days: int
    module_path:           str            # absolute path to the .py file
    module_name:           str            # Python module name (without package prefix)

    def __str__(self) -> str:
        return (
            f"{self.scanner_name} (id={self.scanner_id}, "
            f"v{self.version}, needs {self.required_history_days} sessions)"
        )


# ---------------------------------------------------------------------------
# Protocol (structural typing)
# ---------------------------------------------------------------------------

@runtime_checkable
class ScannerProtocol(Protocol):
    """
    Structural protocol that a scanner module must satisfy.
    Used by the loader for duck-type checking.

    A module object is checked against this protocol:
        isinstance(module, ScannerProtocol)   # always False for modules
    So the loader uses _validate_scanner_module() instead.
    """

    SCANNER_ID:            str
    SCANNER_NAME:          str
    DESCRIPTION:           str
    VERSION:               str
    REQUIRED_HISTORY_DAYS: int

    def run(
        self,
        data:   dict[str, pd.DataFrame],
        config: dict[str, Any],
    ) -> list[ScannerResult]:
        ...


# ---------------------------------------------------------------------------
# Abstract base class (optional inheritance)
# ---------------------------------------------------------------------------

class BaseScanner:
    """
    Optional base class for scanner modules.

    Inheriting from BaseScanner is NOT mandatory — the loader uses duck typing.
    It is provided as a convenience for IDE autocompletion and default implementations.

    Usage in a scanner module
    -------------------------

    from core.scanner_interface import BaseScanner, ScannerResult

    class MyScanner(BaseScanner):
        SCANNER_ID            = "my_scanner"
        SCANNER_NAME          = "My Scanner"
        DESCRIPTION           = "Detects XYZ condition"
        VERSION               = "1.0.0"
        REQUIRED_HISTORY_DAYS = 50

        def run(self, data, config):
            results = []
            for symbol, df in data.items():
                # ... screening logic ...
                pass
            return results
    """

    # Must be overridden by subclasses.
    SCANNER_ID:            str = ""
    SCANNER_NAME:          str = ""
    DESCRIPTION:           str = ""
    VERSION:               str = "1.0.0"
    REQUIRED_HISTORY_DAYS: int = 1

    def run(
        self,
        data:   dict[str, pd.DataFrame],
        config: dict[str, Any],
    ) -> list[ScannerResult]:
        """
        Execute the scanner against the provided OHLCV data.

        Parameters
        ----------
        data   : dict[symbol -> pd.DataFrame]
                 Each DataFrame has columns: open, high, low, close, adjusted_close, volume
                 Index: pd.DatetimeIndex (trading_date)

        config : dict of scanner-specific configuration overrides.
                 Merge with get_default_config() inside run().

        Returns
        -------
        list[ScannerResult] — one entry per matched stock.
        Empty list if no stocks match.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} must implement run(data, config)."
        )

    @classmethod
    def get_default_config(cls) -> dict[str, Any]:
        """
        Return the scanner's default configuration.
        Override to provide scanner-specific defaults.
        """
        return {}


# ---------------------------------------------------------------------------
# Module-level validation helper (used by scanner_loader.py)
# ---------------------------------------------------------------------------

REQUIRED_CONSTANTS = [
    "SCANNER_ID",
    "SCANNER_NAME",
    "DESCRIPTION",
    "VERSION",
    "REQUIRED_HISTORY_DAYS",
]


def validate_scanner_module(module: Any) -> list[str]:
    """
    Validate that a module object exposes the required scanner contract.

    Parameters
    ----------
    module : An imported Python module object.

    Returns
    -------
    List of validation error strings. Empty list = valid module.
    """
    errors: list[str] = []

    for const in REQUIRED_CONSTANTS:
        if not hasattr(module, const):
            errors.append(f"Missing required constant: {const}")
        else:
            value = getattr(module, const)
            if value is None or (isinstance(value, str) and not value.strip()):
                errors.append(f"{const} is empty or None.")

    if not hasattr(module, "run"):
        errors.append("Missing required function: run(data, config)")
    elif not callable(getattr(module, "run")):
        errors.append("'run' is not callable.")

    # Type-check REQUIRED_HISTORY_DAYS
    if hasattr(module, "REQUIRED_HISTORY_DAYS"):
        rhd = getattr(module, "REQUIRED_HISTORY_DAYS")
        if not isinstance(rhd, int) or rhd < 1:
            errors.append(
                f"REQUIRED_HISTORY_DAYS must be a positive integer, got: {rhd!r}"
            )

    return errors


def extract_scanner_meta(module: Any, module_path: str) -> ScannerMeta:
    """
    Extract metadata from a validated scanner module.
    Call only after validate_scanner_module() returns no errors.
    """
    return ScannerMeta(
        scanner_id=module.SCANNER_ID,
        scanner_name=module.SCANNER_NAME,
        description=module.DESCRIPTION,
        version=module.VERSION,
        required_history_days=module.REQUIRED_HISTORY_DAYS,
        module_path=module_path,
        module_name=getattr(module, "__name__", "unknown"),
    )
```

---

## 7.3 — `scanners/_example_template.py`

```python
"""
scanners/_example_template.py
==============================
Reference template for scanner modules.

This file is intentionally prefixed with `_` so it is ignored by the
scanner loader. Copy it, rename it (without the underscore), and implement
the run() function with your screening logic.

Steps
-----
1. Copy this file:
       cp scanners/_example_template.py scanners/my_scanner.py

2. Set the constants at the top.

3. Implement run() with your screening logic.

4. Run the application — it will discover your scanner automatically.
"""

from __future__ import annotations

from typing import Any
import pandas as pd

# ---------------------------------------------------------------------------
# Required constants
# ---------------------------------------------------------------------------

SCANNER_ID            = "example_template"    # Must be unique across all scanners
SCANNER_NAME          = "Example Template"    # Displayed in the menu
DESCRIPTION           = "Template scanner — not a real strategy"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 30                    # Minimum trading sessions needed


# ---------------------------------------------------------------------------
# Optional: default configuration
# ---------------------------------------------------------------------------

def get_default_config() -> dict[str, Any]:
    """
    Return scanner-specific default configuration.
    These values can be overridden by the user via scanner config in the UI.
    """
    return {
        "threshold": 1.5,
        "lookback_sessions": 20,
    }


# ---------------------------------------------------------------------------
# Required: run function
# ---------------------------------------------------------------------------

def run(
    data:   dict[str, pd.DataFrame],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Execute the scanner against the provided OHLCV data.

    Parameters
    ----------
    data   : dict[symbol -> pd.DataFrame]
             Columns: open, high, low, close, adjusted_close, volume
             Index:   pd.DatetimeIndex (trading_date, Asia/Kolkata dates)

    config : Scanner-specific configuration dict.
             Merge with get_default_config() for safety.

    Returns
    -------
    list of dicts. Each dict must include at minimum:
        {
            "symbol":      str,         # e.g. "RELIANCE.NS"
            "signal_date": str,         # e.g. "2024-01-15"
        }
    Additional keys are stored as scanner metrics.

    Rules
    -----
    - Do NOT import yfinance here.
    - Do NOT create SQLite connections here.
    - Do NOT call data update functions here.
    - Return an empty list if no stocks match.
    - Handle per-symbol errors internally; do not raise exceptions.
    """
    # Merge defaults with caller-supplied config
    effective_config = {**get_default_config(), **(config or {})}
    threshold = effective_config.get("threshold", 1.5)

    results = []

    for symbol, df in data.items():
        try:
            if len(df) < REQUIRED_HISTORY_DAYS:
                continue   # Not enough data for this symbol

            # ----------------------------------------------------------------
            # TODO: Replace this placeholder with real screening logic.
            # ----------------------------------------------------------------
            # Example: match every stock (replace with real condition)
            matched = False
            if matched:
                signal_date = str(df.index[-1].date())
                results.append({
                    "symbol":      symbol,
                    "signal_date": signal_date,
                    "metrics": {
                        "threshold": threshold,
                    },
                    "notes": "Matched example condition.",
                })

        except Exception as exc:
            # Log the error but continue with the next symbol.
            import logging
            logging.getLogger(__name__).warning(
                "Error processing %s: %s", symbol, exc
            )

    return results
```

---

## 7.4 — Tests — `tests/test_scanner_interface.py`

```python
"""Unit tests for core/scanner_interface.py"""
import pytest
import types
from core.scanner_interface import (
    validate_scanner_module, extract_scanner_meta, ScannerResult,
    ScannerMeta, REQUIRED_CONSTANTS,
)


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

def test_invalid_required_history_days_string():
    m = _make_valid_module(REQUIRED_HISTORY_DAYS="30")
    errors = validate_scanner_module(m)
    assert any("REQUIRED_HISTORY_DAYS" in e for e in errors)


# --- extract_scanner_meta ---

def test_extract_meta():
    m = _make_valid_module()
    meta = extract_scanner_meta(m, "/fake/path/test_scanner.py")
    assert meta.scanner_id == "test_scanner"
    assert meta.scanner_name == "Test Scanner"
    assert meta.required_history_days == 30
    assert meta.module_path == "/fake/path/test_scanner.py"


# --- ScannerResult ---

def test_scanner_result_to_dict():
    r = ScannerResult(symbol="RELIANCE.NS", signal_date="2024-01-15",
                      metrics={"rsi": 72.5}, notes="High RSI")
    d = r.to_dict()
    assert d["symbol"] == "RELIANCE.NS"
    assert d["metrics"]["rsi"] == 72.5

def test_scanner_result_validate_ok():
    r = ScannerResult(symbol="TCS.NS", signal_date="2024-01-15")
    assert r.validate() == []

def test_scanner_result_validate_bad_date():
    r = ScannerResult(symbol="TCS.NS", signal_date="not-a-date")
    errors = r.validate()
    assert any("signal_date" in e for e in errors)

def test_scanner_result_validate_empty_symbol():
    r = ScannerResult(symbol="", signal_date="2024-01-15")
    errors = r.validate()
    assert any("symbol" in e for e in errors)
```

---

## Acceptance Tests for Stage 7

- [ ] `python3 -m pytest tests/test_scanner_interface.py -v` — all tests pass.
- [ ] `validate_scanner_module()` correctly identifies all 5 required constants + `run`.
- [ ] `ScannerResult.validate()` catches missing symbol and bad date format.
- [ ] `extract_scanner_meta()` returns correct `ScannerMeta` from a valid module.
- [ ] The `_example_template.py` file exists in `scanners/` and is NOT discovered by the loader (tested in Stage 8).

---

## Stage Checklist

- [ ] `core/scanner_interface.py` created with Protocol, ABC, ScannerResult, ScannerMeta
- [ ] `validate_scanner_module()` checks all 5 constants + `run` callable
- [ ] `extract_scanner_meta()` implemented
- [ ] `scanners/_example_template.py` created as the developer reference
- [ ] `tests/test_scanner_interface.py` created and passing

➡️ **Next: `08_scanner_loader.md`**
