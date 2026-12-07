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
