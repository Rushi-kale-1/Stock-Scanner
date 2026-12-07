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
        if isinstance(rhd, bool) or not isinstance(rhd, int) or rhd < 1:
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
