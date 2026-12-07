"""
scanners/scanner_stage_2.py
===========================
Stage 2 Uptrend / Trend Template Scanner Plugin.

Identifies stocks in a confirmed Stage 2 structural uptrend characterized by:
    SMA 50 > SMA 150 > SMA 200, with the 200 SMA rising.

Inspired by Stan Weinstein Stage Analysis and Mark Minervini Trend Template.

Plugin Contract:
- SCANNER_ID = "stage_2"
- SCANNER_NAME = "Stage 2 Trend"
- DESCRIPTION = "Stage 2 uptrend screener: SMA 50 > SMA 150 > SMA 200"
- VERSION = "1.0.0"
- REQUIRED_HISTORY_DAYS = 200
- run(data, config) -> list[dict]
- get_default_config() -> dict
- configure_interactively() -> dict
"""

from __future__ import annotations

import logging
import time
from typing import Any

import numpy as np
import pandas as pd
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from shared.indicators.moving_averages import sma

logger = logging.getLogger(__name__)
console = Console()

# ---------------------------------------------------------------------------
# Required Plugin Metadata
# ---------------------------------------------------------------------------
SCANNER_ID            = "stage_2"
SCANNER_NAME          = "Stage 2 Trend"
DESCRIPTION           = "Stage 2 uptrend screener: SMA 50 > SMA 150 > SMA 200"
VERSION               = "1.0.0"
FAST_SMA_PERIOD = 50
MID_SMA_PERIOD = 150
SLOW_SMA_PERIOD = 200
SMA_200_TREND_LOOKBACK_DAYS = 20
REQUIRED_HISTORY_DAYS = SLOW_SMA_PERIOD + SMA_200_TREND_LOOKBACK_DAYS


def get_default_config() -> dict[str, Any]:
    """Return default scanner configuration."""
    return {
        "fast_period": FAST_SMA_PERIOD,
        "mid_period": MID_SMA_PERIOD,
        "slow_period": SLOW_SMA_PERIOD,
        "require_sma200_trending_up": True,
        "sort_by": "diff_pct",
        "sort_ascending": False,
        "show_table": True,
    }


def _normalize_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Merge provided config with default values."""
    defaults = get_default_config()
    cfg = dict(defaults)
    if config:
        cfg.update(config)
    return cfg


def run(
    data: dict[str, pd.DataFrame],
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Execute the Stage 2 scanner against provided OHLCV data.

    Parameters
    ----------
    data   : dict[symbol -> pd.DataFrame]
             Each DataFrame has columns: open, high, low, close, volume, etc.
             Index must be pd.DatetimeIndex.
    config : Scanner configuration dict.

    Returns
    -------
    list[dict]: Standardized result dicts suitable for ScannerResult.
    """
    start_ts = time.monotonic()
    cfg = _normalize_config(config)

    # Stage 2 is intentionally fixed: no SMA or filter choices are requested at run time.
    fast_p = FAST_SMA_PERIOD
    mid_p = MID_SMA_PERIOD
    slow_p = SLOW_SMA_PERIOD
    show_table = bool(cfg.get("show_table", True))

    min_required_days = REQUIRED_HISTORY_DAYS
    results: list[dict[str, Any]] = []
    total_scanned = len(data)
    total_excluded = 0

    for symbol, df in data.items():
        if df is None or df.empty or len(df) < min_required_days:
            total_excluded += 1
            continue

        try:
            # Check for close column
            if "close" in df.columns:
                close_series = df["close"]
            elif "adjusted_close" in df.columns:
                close_series = df["adjusted_close"]
            else:
                total_excluded += 1
                continue

            # Compute SMAs using the optimized sliding window SMA in shared library
            sma_fast = sma(close_series, fast_p)
            sma_mid = sma(close_series, mid_p)
            sma_slow = sma(close_series, slow_p)

            # Get latest values
            last_close = float(close_series.iloc[-1])
            last_fast = float(sma_fast.iloc[-1])
            last_mid = float(sma_mid.iloc[-1])
            last_slow = float(sma_slow.iloc[-1])

            if np.isnan(last_fast) or np.isnan(last_mid) or np.isnan(last_slow) or np.isnan(last_close):
                total_excluded += 1
                continue

            # Core Stage 2 Condition: SMA 50 > SMA 150 > SMA 200
            if not (last_fast > last_mid > last_slow):
                continue

            # Required Stage 2 filter: 200 SMA rises over the last 20 sessions.
            past_slow = float(sma_slow.iloc[-(SMA_200_TREND_LOOKBACK_DAYS + 1)])
            if np.isnan(past_slow) or last_slow <= past_slow:
                continue

            # Percentage gap between SMA 50 and SMA 200
            diff_50_200 = ((last_fast - last_slow) / last_slow) * 100.0
            diff_50_150 = ((last_fast - last_mid) / last_mid) * 100.0
            diff_150_200 = ((last_mid - last_slow) / last_slow) * 100.0
            close_vs_sma200 = ((last_close - last_slow) / last_slow) * 100.0

            signal_date = str(df.index[-1].date()) if hasattr(df.index[-1], "date") else str(df.index[-1])[:10]

            results.append({
                "symbol": symbol,
                "signal_date": signal_date,
                "metrics": {
                    "close": round(last_close, 2),
                    "sma_50": round(last_fast, 2),
                    "sma_150": round(last_mid, 2),
                    "sma_200": round(last_slow, 2),
                    "diff_pct": round(diff_50_200, 2),
                    "diff_50_200_pct": round(diff_50_200, 2),
                    "diff_50_150_pct": round(diff_50_150, 2),
                    "diff_150_200_pct": round(diff_150_200, 2),
                    "close_vs_sma200_pct": round(close_vs_sma200, 2),
                    "sma_200_trend_pct": round(((last_slow - past_slow) / past_slow) * 100.0, 2),
                },
                "notes": (
                    f"Stage 2 Uptrend: SMA({fast_p})={last_fast:.2f} > "
                    f"SMA({mid_p})={last_mid:.2f} > SMA({slow_p})={last_slow:.2f} "
                    f"and SMA({slow_p}) is rising (Spread: +{diff_50_200:.2f}%)"
                ),
            })

        except Exception as exc:
            logger.debug("[%s] Error processing %s: %s", SCANNER_ID, symbol, exc)
            total_excluded += 1
            continue

    # Sorting
    sort_key = cfg.get("sort_by", "diff_pct")
    sort_asc = bool(cfg.get("sort_ascending", False))

    if sort_key == "symbol":
        results.sort(key=lambda r: r.get("symbol", ""), reverse=not sort_asc)
    else:
        results.sort(
            key=lambda r: float(r.get("metrics", {}).get(sort_key, 0.0)),
            reverse=not sort_asc,
        )

    duration = time.monotonic() - start_ts

    if show_table and results:
        _render_results_table(
            results=results,
            fast_p=fast_p,
            mid_p=mid_p,
            slow_p=slow_p,
            total_scanned=total_scanned,
            total_excluded=total_excluded,
            duration=duration,
        )

    return results


def _render_results_table(
    results: list[dict[str, Any]],
    fast_p: int,
    mid_p: int,
    slow_p: int,
    total_scanned: int,
    total_excluded: int,
    duration: float,
) -> None:
    """Display qualifying Stage 2 stocks in a Rich terminal table."""
    console.print()
    console.print(Panel(
        f"[bold cyan]Stage 2 Uptrend Screening Results (SMA {fast_p} > SMA {mid_p} > SMA {slow_p})[/bold cyan]\n"
        f"Total Scanned: [bold]{total_scanned}[/bold]  |  "
        f"Stage 2 Matches: [bold green]{len(results)}[/bold green]  |  "
        f"Excluded (<{slow_p} days): [bold yellow]{total_excluded}[/bold yellow]  |  "
        f"Execution Time: [bold]{duration:.2f}s[/bold]",
        style="cyan",
    ))

    table = Table(box=box.ROUNDED, show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right", style="dim", width=4)
    table.add_column("Symbol", style="bold yellow")
    table.add_column("Close Price (₹)", justify="right")
    table.add_column(f"SMA {fast_p}", justify="right")
    table.add_column(f"SMA {mid_p}", justify="right")
    table.add_column(f"SMA {slow_p}", justify="right")
    table.add_column("Spread % (50 vs 200)", justify="right", style="bold green")

    # Display up to first 50 results in terminal
    display_rows = results[:50]
    for idx, r in enumerate(display_rows, start=1):
        m = r.get("metrics", {})
        close_str = f"{m.get('close', 0.0):.2f}"
        s50_str = f"{m.get('sma_50', 0.0):.2f}"
        s150_str = f"{m.get('sma_150', 0.0):.2f}"
        s200_str = f"{m.get('sma_200', 0.0):.2f}"
        diff_str = f"+{m.get('diff_pct', 0.0):.2f}%"

        table.add_row(
            str(idx),
            r.get("symbol", ""),
            close_str,
            s50_str,
            s150_str,
            s200_str,
            diff_str,
        )

    console.print(table)
    if len(results) > 50:
        console.print(f"[dim]... and {len(results) - 50} more stocks (export to Excel/CSV to see all).[/dim]")


def configure_interactively() -> dict[str, Any]:
    """Return the fixed Stage 2 rules without prompting before universe selection."""
    return get_default_config()
