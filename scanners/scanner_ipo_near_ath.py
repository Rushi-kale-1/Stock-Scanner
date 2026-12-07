"""Find IPO universe stocks trading within a configurable distance of ATH."""

from __future__ import annotations

from typing import Any

import pandas as pd

SCANNER_ID = "ipo_near_ath"
SCANNER_NAME = "IPO Near All-Time High"
DESCRIPTION = "IPO stocks trading within 10% below their recorded all-time high"
VERSION = "1.0.0"
# One session is enough for coverage eligibility; the scanner uses all available
# stored history for each symbol to calculate its observed all-time high.
REQUIRED_HISTORY_DAYS = 1


def get_default_config() -> dict[str, Any]:
    return {"max_below_ath_pct": 10.0, "show_table": True}


def run(
    data: dict[str, pd.DataFrame],
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return stocks whose latest close is 0–max_below_ath_pct below ATH."""
    cfg = {**get_default_config(), **(config or {})}
    max_below = float(cfg["max_below_ath_pct"])
    if max_below < 0:
        raise ValueError("max_below_ath_pct must be non-negative")

    results: list[dict[str, Any]] = []
    for symbol, frame in data.items():
        if frame is None or frame.empty or "high" not in frame or "close" not in frame:
            continue
        highs = pd.to_numeric(frame["high"], errors="coerce").dropna()
        closes = pd.to_numeric(frame["close"], errors="coerce").dropna()
        if highs.empty or closes.empty:
            continue

        ath = float(highs.max())
        current = float(closes.iloc[-1])
        if ath <= 0 or current <= 0:
            continue
        below_ath_pct = max(0.0, (ath - current) / ath * 100.0)
        if current > ath or below_ath_pct > max_below:
            continue

        last_idx = closes.index[-1]
        signal_date = last_idx.date().isoformat() if hasattr(last_idx, "date") else str(last_idx)[:10]
        ath_rows = highs[highs == ath]
        ath_idx = ath_rows.index[-1]
        ath_date = ath_idx.date().isoformat() if hasattr(ath_idx, "date") else str(ath_idx)[:10]
        results.append({
            "symbol": symbol,
            "signal_date": signal_date,
            "metrics": {
                "current_close": round(current, 2),
                "all_time_high": round(ath, 2),
                "below_ath_pct": round(below_ath_pct, 2),
                "ath_date": ath_date,
                "history_start": str(frame.index[0].date()) if hasattr(frame.index[0], "date") else str(frame.index[0])[:10],
            },
        })

    results.sort(key=lambda row: row["metrics"]["below_ath_pct"])
    return results
