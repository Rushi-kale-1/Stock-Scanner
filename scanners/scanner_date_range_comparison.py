"""
scanners/scanner_date_range_comparison.py
==========================================
Date-Range High/Low Price Comparison Scanner Plugin.

Compares price metrics (Lowest Low, Highest High, Lowest/Highest Open/Close)
across two independent, arbitrary date ranges for each stock in the selected universe.
Supports all standard comparison operators, optional percentage difference thresholds,
and multiple comparison conditions with AND / OR combination logic.

Plugin Contract:
- SCANNER_ID = "date_range_comparison"
- SCANNER_NAME = "Date Range High/Low Comparison"
- DESCRIPTION = "Compare daily price extremes across two custom date ranges."
- VERSION = "1.0.0"
- REQUIRED_HISTORY_DAYS = 1
- run(data, config) -> list[dict]
- get_default_config() -> dict
- configure_interactively() -> dict | None
"""

from __future__ import annotations

import logging
import math
import time
from datetime import date, datetime
from typing import Any, Callable

import pandas as pd
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from shared.statistics.comparison import (
    compare_date_range_extremes,
    equal,
    greater_than,
    greater_than_or_equal,
    less_than,
    less_than_or_equal,
    percentage_difference,
)
from shared.utilities.dates import parse_date, slice_by_dates, validate_date_window
from core.date_picker import prompt_date_range

logger = logging.getLogger(__name__)
console = Console()

# ---------------------------------------------------------------------------
# Required Plugin Metadata
# ---------------------------------------------------------------------------
SCANNER_ID            = "date_range_comparison"
SCANNER_NAME          = "Date Range High/Low Comparison"
DESCRIPTION           = "Compare daily price extremes across two custom date ranges."
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 1

# ---------------------------------------------------------------------------
# Metric Definitions & Extraction Helpers
# ---------------------------------------------------------------------------
METRIC_EXTRACTORS: dict[str, tuple[str, Callable[[pd.DataFrame], float]]] = {
    "lowest_low":    ("Lowest Low",    lambda df: float(df["low"].min())),
    "highest_high":  ("Highest High",  lambda df: float(df["high"].max())),
    "lowest_open":   ("Lowest Open",   lambda df: float(df["open"].min())),
    "highest_open":  ("Highest Open",  lambda df: float(df["open"].max())),
    "lowest_close":  ("Lowest Close",  lambda df: float(df["close"].min())),
    "highest_close": ("Highest Close", lambda df: float(df["close"].max())),
}

METRIC_CHOICES: list[tuple[str, str]] = [
    ("1", "lowest_low"),
    ("2", "highest_high"),
    ("3", "lowest_open"),
    ("4", "highest_open"),
    ("5", "lowest_close"),
    ("6", "highest_close"),
]

# ---------------------------------------------------------------------------
# Operator Definitions
# ---------------------------------------------------------------------------
COMPARISON_OPERATORS: dict[str, tuple[str, Callable[[float, float], bool]]] = {
    "<":  ("<",  lambda a, b: bool(less_than(a, b))),
    ">":  (">",  lambda a, b: bool(greater_than(a, b))),
    "=":  ("=",  lambda a, b: bool(equal(a, b))),
    "==": ("=",  lambda a, b: bool(equal(a, b))),
    "<=": ("<=", lambda a, b: bool(less_than_or_equal(a, b))),
    ">=": (">=", lambda a, b: bool(greater_than_or_equal(a, b))),
}


def get_default_config() -> dict[str, Any]:
    """Return default configuration when none is supplied."""
    today = date.today()
    # Defaults: last month vs previous month
    return {
        "combine_logic": "AND",
        "conditions": [
            {
                "range_a": ("2024-01-01", "2024-01-31"),
                "metric_a": "lowest_low",
                "range_b": ("2024-02-01", "2024-02-29"),
                "metric_b": "lowest_low",
                "operator": "<",
                "min_pct_diff": None,
                "max_pct_diff": None,
            }
        ],
        "sort_by": "pct_diff",
        "sort_ascending": False,
        "show_table": True,
    }


# ---------------------------------------------------------------------------
# Core Screening Logic
# ---------------------------------------------------------------------------
def run(
    data: dict[str, pd.DataFrame],
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Execute the date range comparison scanner against provided OHLCV data.

    Parameters
    ----------
    data   : dict[symbol -> pd.DataFrame]
             Each DataFrame has columns: open, high, low, close, adjusted_close, volume.
             Index must be pd.DatetimeIndex.
    config : Scanner configuration dict.

    Returns
    -------
    list[dict]: Standardized result dicts suitable for ScannerResult.
    """
    start_ts = time.monotonic()
    effective_config = _normalize_config(config or {})
    conditions = effective_config.get("conditions", [])
    combine_logic = str(effective_config.get("combine_logic", "AND")).upper()
    show_table = effective_config.get("show_table", True)

    results: list[dict[str, Any]] = []
    excluded_stocks: list[tuple[str, str]] = []  # (symbol, reason)
    total_scanned = len(data)

    if not conditions:
        logger.warning("[%s] No comparison conditions defined in config.", SCANNER_ID)
        return []

    for symbol, df in data.items():
        if df is None or df.empty:
            excluded_stocks.append((symbol, "Empty price dataset"))
            continue

        symbol_matches: list[dict[str, Any]] = []
        symbol_has_error = False

        for cond_idx, cond in enumerate(conditions):
            eval_res = _evaluate_condition(symbol, df, cond)

            if not eval_res["valid"]:
                excluded_stocks.append((symbol, eval_res["error"]))
                symbol_has_error = True
                break

            symbol_matches.append(eval_res)

        if symbol_has_error:
            continue

        # Check combine logic
        is_qualifying = False
        if combine_logic == "OR":
            is_qualifying = any(m["satisfied"] for m in symbol_matches)
        else:  # default AND
            is_qualifying = all(m["satisfied"] for m in symbol_matches)

        if is_qualifying:
            # Build unified result record
            primary = symbol_matches[0]
            pct_diff = primary.get("pct_diff", 0.0)
            signal_date = primary.get("signal_date", str(df.index[-1].date()))

            cond_summaries = []
            metrics_payload: dict[str, Any] = {
                "combine_logic": combine_logic,
                "conditions_count": len(conditions),
            }

            for idx, sm in enumerate(symbol_matches, 1):
                pfx = f"c{idx}_" if len(conditions) > 1 else ""
                metrics_payload[f"{pfx}range_a_start"] = sm["range_a_start"]
                metrics_payload[f"{pfx}range_a_end"]   = sm["range_a_end"]
                metrics_payload[f"{pfx}range_b_start"] = sm["range_b_start"]
                metrics_payload[f"{pfx}range_b_end"]   = sm["range_b_end"]
                metrics_payload[f"{pfx}metric_a"]      = sm["metric_a_name"]
                metrics_payload[f"{pfx}metric_a_val"]  = sm["metric_a_val"]
                metrics_payload[f"{pfx}metric_b"]      = sm["metric_b_name"]
                metrics_payload[f"{pfx}metric_b_val"]  = sm["metric_b_val"]
                metrics_payload[f"{pfx}operator"]      = sm["operator"]
                metrics_payload[f"{pfx}pct_diff"]      = sm["pct_diff"]
                metrics_payload[f"{pfx}satisfied"]     = sm["satisfied"]

                diff_str = f" [Diff: {sm['pct_diff']:+.2f}%]" if sm["pct_diff"] is not None else ""
                cond_summaries.append(
                    f"Cond {idx}: {sm['metric_a_name']} ({sm['metric_a_val']:.2f}) "
                    f"{sm['operator']} {sm['metric_b_name']} ({sm['metric_b_val']:.2f}){diff_str}"
                )

            # Top-level metric for sorting and display
            metrics_payload["pct_diff"] = pct_diff
            notes = " | ".join(cond_summaries)

            results.append({
                "symbol": symbol,
                "signal_date": signal_date,
                "metrics": metrics_payload,
                "notes": notes,
                "_primary": primary,
            })

    # Sort results
    sort_by = effective_config.get("sort_by", "pct_diff")
    sort_asc = effective_config.get("sort_ascending", False)

    def _sort_key(item: dict[str, Any]) -> Any:
        if sort_by == "symbol":
            return item["symbol"]
        val = item["metrics"].get(sort_by)
        if val is None:
            return float("-inf") if not sort_asc else float("inf")
        return val

    results.sort(key=_sort_key, reverse=not sort_asc)

    duration = time.monotonic() - start_ts

    if show_table:
        _render_results_table(
            results,
            conditions,
            combine_logic,
            total_scanned,
            len(excluded_stocks),
            duration,
        )

    # Clean internal helper keys before returning
    clean_results = []
    for r in results:
        r_copy = dict(r)
        r_copy.pop("_primary", None)
        clean_results.append(r_copy)

    return clean_results


# ---------------------------------------------------------------------------
# Condition Evaluation
# ---------------------------------------------------------------------------
def _evaluate_condition(
    symbol: str,
    df: pd.DataFrame,
    cond: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate a single date range comparison condition for a stock DataFrame."""
    res = {
        "valid": False,
        "satisfied": False,
        "error": "",
        "range_a_start": "",
        "range_a_end": "",
        "range_b_start": "",
        "range_b_end": "",
        "metric_a_name": "",
        "metric_a_val": 0.0,
        "metric_b_name": "",
        "metric_b_val": 0.0,
        "operator": "",
        "pct_diff": None,
        "signal_date": "",
    }

    range_a = cond.get("range_a")
    range_b = cond.get("range_b")
    metric_a_key = cond.get("metric_a", "lowest_low")
    metric_b_key = cond.get("metric_b", "lowest_low")
    op_key = cond.get("operator", "<")
    min_pct = cond.get("min_pct_diff")
    max_pct = cond.get("max_pct_diff")

    # Validate ranges
    v_a = _validate_date_range(range_a)
    if not v_a["valid"]:
        res["error"] = f"Range A invalid: {v_a['error']}"
        return res

    v_b = _validate_date_range(range_b)
    if not v_b["valid"]:
        res["error"] = f"Range B invalid: {v_b['error']}"
        return res

    res["range_a_start"], res["range_a_end"] = v_a["start_str"], v_a["end_str"]
    res["range_b_start"], res["range_b_end"] = v_b["start_str"], v_b["end_str"]
    res["operator"] = op_key

    # Extract price metric definitions
    if metric_a_key not in METRIC_EXTRACTORS:
        res["error"] = f"Unknown metric A: {metric_a_key}"
        return res
    if metric_b_key not in METRIC_EXTRACTORS:
        res["error"] = f"Unknown metric B: {metric_b_key}"
        return res

    name_a, func_a = METRIC_EXTRACTORS[metric_a_key]
    name_b, func_b = METRIC_EXTRACTORS[metric_b_key]
    res["metric_a_name"] = name_a
    res["metric_b_name"] = name_b

    # Slice DataFrame for Range A using shared date utility
    slice_a = slice_by_dates(df, v_a["start"], v_a["end"])
    if slice_a.empty:
        res["error"] = f"No trading records in Range A [{v_a['start_str']} to {v_a['end_str']}]"
        return res

    # Slice DataFrame for Range B using shared date utility
    slice_b = slice_by_dates(df, v_b["start"], v_b["end"])
    if slice_b.empty:
        res["error"] = f"No trading records in Range B [{v_b['start_str']} to {v_b['end_str']}]"
        return res

    # Calculate metrics
    try:
        val_a = func_a(slice_a)
        val_b = func_b(slice_b)
    except Exception as exc:
        res["error"] = f"Metric calculation failed: {exc}"
        return res

    if math.isnan(val_a) or math.isnan(val_b) or val_a <= 0 or val_b <= 0:
        res["error"] = f"Non-positive or NaN values: A={val_a}, B={val_b}"
        return res

    res["metric_a_val"] = val_a
    res["metric_b_val"] = val_b
    res["signal_date"] = str(slice_b.index[-1].date())

    # Calculate percentage difference using shared comparison utility
    pct_diff = percentage_difference(val_a, val_b)
    res["pct_diff"] = pct_diff

    # Comparison operator check
    if op_key not in COMPARISON_OPERATORS:
        res["error"] = f"Unsupported operator: {op_key}"
        return res

    op_symbol, op_func = COMPARISON_OPERATORS[op_key]
    comp_ok = op_func(val_a, val_b)

    # Optional percentage difference filters
    pct_ok = True
    if min_pct is not None and pct_diff < float(min_pct):
        pct_ok = False
    if max_pct is not None and pct_diff > float(max_pct):
        pct_ok = False

    res["valid"] = True
    res["satisfied"] = bool(comp_ok and pct_ok)
    return res


# ---------------------------------------------------------------------------
# Date Range & DataFrame Helpers
# ---------------------------------------------------------------------------
def _validate_date_range(rng: Any) -> dict[str, Any]:
    """Validate a 2-tuple or list of (start_date, end_date)."""
    if not isinstance(rng, (tuple, list)) or len(rng) != 2:
        return {"valid": False, "error": "Must be a (start_date, end_date) pair"}

    start_raw, end_raw = rng
    start_dt = _to_date(start_raw)
    end_dt   = _to_date(end_raw)

    if start_dt is None:
        return {"valid": False, "error": f"Invalid start date: {start_raw!r}"}
    if end_dt is None:
        return {"valid": False, "error": f"Invalid end date: {end_raw!r}"}
    if start_dt > end_dt:
        return {"valid": False, "error": f"Start date ({start_dt}) cannot be after end date ({end_dt})"}

    return {
        "valid": True,
        "start": start_dt,
        "end": end_dt,
        "start_str": start_dt.strftime("%Y-%m-%d"),
        "end_str": end_dt.strftime("%Y-%m-%d"),
    }


def _to_date(val: Any) -> date | None:
    """Convert string, date, or timestamp to datetime.date object."""
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        try:
            return datetime.strptime(val.strip(), "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _slice_df_by_date(df: pd.DataFrame, start_dt: date, end_dt: date) -> pd.DataFrame:
    """Slice DataFrame by DatetimeIndex between start_dt and end_dt inclusive."""
    if df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return pd.DataFrame()

    start_ts = pd.Timestamp(start_dt)
    end_ts   = pd.Timestamp(end_dt) + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return df.loc[(df.index >= start_ts) & (df.index <= end_ts)]


def _normalize_config(config: dict[str, Any]) -> dict[str, Any]:
    """Normalize user config, handling both single and multiple condition shapes."""
    cfg = dict(config)
    if "conditions" not in cfg or not cfg["conditions"]:
        if "range_a" in cfg and "range_b" in cfg:
            cfg["conditions"] = [{
                "range_a":      cfg.get("range_a"),
                "metric_a":     cfg.get("metric_a", "lowest_low"),
                "range_b":      cfg.get("range_b"),
                "metric_b":     cfg.get("metric_b", "lowest_low"),
                "operator":     cfg.get("operator", "<"),
                "min_pct_diff": cfg.get("min_pct_diff"),
                "max_pct_diff": cfg.get("max_pct_diff"),
            }]
        else:
            cfg["conditions"] = get_default_config()["conditions"]

    return cfg


# ---------------------------------------------------------------------------
# Interactive Configuration UI (Menu prompt integration)
# ---------------------------------------------------------------------------
def configure_interactively() -> dict[str, Any] | None:
    """
    Prompt the user interactively in the Rich terminal to configure
    comparison conditions, operators, optional percentage thresholds,
    and sorting preferences.
    """
    console.print()
    console.print(Panel(
        "[bold cyan]CONFIGURING: Date Range High/Low Comparison[/bold cyan]\n"
        "[dim]Compare price extremes across two custom date ranges[/dim]",
        style="cyan",
    ))

    conditions: list[dict[str, Any]] = []

    while True:
        cond_num = len(conditions) + 1
        console.print(f"\n[bold yellow]Condition #{cond_num}[/bold yellow]")

        # Range A
        console.print("[cyan]Range A (First Period):[/cyan]")
        range_a = _prompt_date_range("Range A")
        if range_a is None:
            return None

        # Metric A
        metric_a = _prompt_metric("Range A Price Metric")

        # Range B
        console.print("\n[cyan]Range B (Second Period):[/cyan]")
        range_b = _prompt_date_range("Range B")
        if range_b is None:
            return None

        # Metric B
        metric_b = _prompt_metric("Range B Price Metric")

        # Operator
        op = _prompt_operator()

        # Optional percentage filter
        console.print()
        use_pct = Prompt.ask("Apply percentage difference filter? (((Metric B - Metric A) / Metric A) * 100)", choices=["y", "n"], default="n")
        min_pct = None
        max_pct = None
        if use_pct.lower() == "y":
            min_str = Prompt.ask("Minimum % difference (press Enter to skip)", default="")
            if min_str.strip():
                try:
                    min_pct = float(min_str.strip())
                except ValueError:
                    console.print("[yellow]Invalid number, skipping minimum % filter.[/yellow]")
            max_str = Prompt.ask("Maximum % difference (press Enter to skip)", default="")
            if max_str.strip():
                try:
                    max_pct = float(max_str.strip())
                except ValueError:
                    console.print("[yellow]Invalid number, skipping maximum % filter.[/yellow]")

        condition = {
            "range_a": (range_a[0].strftime("%Y-%m-%d"), range_a[1].strftime("%Y-%m-%d")),
            "metric_a": metric_a,
            "range_b": (range_b[0].strftime("%Y-%m-%d"), range_b[1].strftime("%Y-%m-%d")),
            "metric_b": metric_b,
            "operator": op,
            "min_pct_diff": min_pct,
            "max_pct_diff": max_pct,
        }
        conditions.append(condition)

        add_more = Prompt.ask("\nAdd another comparison condition?", choices=["y", "n"], default="n")
        if add_more.lower() != "y":
            break

    combine_logic = "AND"
    if len(conditions) > 1:
        console.print("\n[cyan]Multiple Conditions Combination Logic:[/cyan]")
        console.print("  [1] AND (Stock must satisfy ALL conditions)")
        console.print("  [2] OR  (Stock must satisfy AT LEAST ONE condition)")
        comb_choice = Prompt.ask("Select logic", choices=["1", "2"], default="1")
        combine_logic = "AND" if comb_choice == "1" else "OR"

    console.print("\n[cyan]Sort Results By:[/cyan]")
    console.print("  [1] Percentage Difference (Descending - Highest First)")
    console.print("  [2] Percentage Difference (Ascending - Lowest First)")
    console.print("  [3] Stock Symbol (Alphabetical)")
    sort_choice = Prompt.ask("Select sorting", choices=["1", "2", "3"], default="1")

    sort_by = "pct_diff"
    sort_asc = False
    if sort_choice == "2":
        sort_by = "pct_diff"
        sort_asc = True
    elif sort_choice == "3":
        sort_by = "symbol"
        sort_asc = True

    return {
        "combine_logic": combine_logic,
        "conditions": conditions,
        "sort_by": sort_by,
        "sort_ascending": sort_asc,
        "show_table": True,
    }


def _prompt_date_range(label: str) -> tuple[date, date] | None:
    """
    Prompt user for a valid start and end date in the terminal.
    """
    try:
        return prompt_date_range(label=label)
    except Exception as exc:
        logger.debug("Date range prompt failed, falling back to basic terminal prompt: %s", exc)
        while True:
            start_str = Prompt.ask(f"  Enter {label} Start Date (YYYY-MM-DD)")
            start_dt = _to_date(start_str)
            if start_dt is None:
                console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")
                continue

            end_str = Prompt.ask(f"  Enter {label} End Date   (YYYY-MM-DD)")
            end_dt = _to_date(end_str)
            if end_dt is None:
                console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")
                continue

            if start_dt > end_dt:
                console.print("[red]Start date cannot be after end date. Try again.[/red]")
                continue

            return start_dt, end_dt


def _prompt_metric(title: str) -> str:
    """Prompt user to select one of the 6 price metrics."""
    console.print(f"\nSelect {title}:")
    for num, key in METRIC_CHOICES:
        label, _ = METRIC_EXTRACTORS[key]
        console.print(f"  [{num}] {label}")
    choice = Prompt.ask("Enter selection [1-6]", choices=[str(i) for i in range(1, 7)], default="1")
    return dict(METRIC_CHOICES)[choice]


def _prompt_operator() -> str:
    """Prompt user to select a comparison operator."""
    console.print("\nSelect Comparison Operator:")
    console.print("  [1] Less than (<)")
    console.print("  [2] Greater than (>)")
    console.print("  [3] Equal to (=)")
    console.print("  [4] Less than or equal to (<=)")
    console.print("  [5] Greater than or equal to (>=)")
    choice = Prompt.ask("Enter selection [1-5]", choices=["1", "2", "3", "4", "5"], default="1")
    op_map = {"1": "<", "2": ">", "3": "=", "4": "<=", "5": ">="}
    return op_map[choice]


# ---------------------------------------------------------------------------
# Results Terminal Presentation
# ---------------------------------------------------------------------------
def _render_results_table(
    results: list[dict[str, Any]],
    conditions: list[dict[str, Any]],
    combine_logic: str,
    total_scanned: int,
    total_excluded: int,
    duration: float,
) -> None:
    """Display qualifying stocks and screening statistics in a Rich terminal table."""
    console.print()
    console.print(Panel(
        f"[bold cyan]Date Range Price Comparison Results[/bold cyan]\n"
        f"Stocks Scanned: [bold]{total_scanned}[/bold]  |  "
        f"Qualifying Matches: [bold green]{len(results)}[/bold green]  |  "
        f"Excluded (No Data): [bold yellow]{total_excluded}[/bold yellow]  |  "
        f"Duration: [bold]{duration:.2f}s[/bold]\n"
        f"Conditions: [dim]{len(conditions)} condition(s) combined with {combine_logic}[/dim]",
        style="cyan",
        box=box.DOUBLE,
    ))

    if not results:
        console.print("[dim yellow]No stocks met the configured comparison conditions.[/dim yellow]\n")
        return

    table = Table(box=box.SIMPLE_HEAVY, show_header=True, header_style="bold cyan")
    table.add_column("Symbol", style="bold white", width=14)
    table.add_column("Range A Dates", style="dim", width=22)
    table.add_column("Metric A", style="cyan", justify="right", width=18)
    table.add_column("Op", justify="center", style="bold yellow", width=4)
    table.add_column("Metric B", style="magenta", justify="right", width=18)
    table.add_column("Range B Dates", style="dim", width=22)
    table.add_column("% Diff", justify="right", style="bold", width=10)
    table.add_column("Result", justify="center", style="bold green", width=8)

    for item in results:
        sym = item["symbol"]
        primary = item.get("_primary")
        if primary:
            ra_dates = f"{primary['range_a_start']} → {primary['range_a_end']}"
            rb_dates = f"{primary['range_b_start']} → {primary['range_b_end']}"
            ma_str = f"{primary['metric_a_name']}\n{primary['metric_a_val']:.2f}"
            mb_str = f"{primary['metric_b_name']}\n{primary['metric_b_val']:.2f}"
            op_str = primary["operator"]
            pct = primary.get("pct_diff")
            pct_str = f"{pct:+.2f}%" if pct is not None else "—"
            pct_style = "green" if pct is not None and pct >= 0 else "red"
            res_tag = "[green]MATCH[/green]"
        else:
            m = item.get("metrics", {})
            ra_dates = f"{m.get('range_a_start', '')} → {m.get('range_a_end', '')}"
            rb_dates = f"{m.get('range_b_start', '')} → {m.get('range_b_end', '')}"
            ma_str = f"{m.get('metric_a', '')}: {m.get('metric_a_val', 0.0):.2f}"
            mb_str = f"{m.get('metric_b', '')}: {m.get('metric_b_val', 0.0):.2f}"
            op_str = m.get("operator", "")
            pct = m.get("pct_diff")
            pct_str = f"{pct:+.2f}%" if pct is not None else "—"
            pct_style = "green" if pct is not None and pct >= 0 else "red"
            res_tag = "[green]MATCH[/green]"

        table.add_row(
            sym,
            ra_dates,
            ma_str,
            op_str,
            mb_str,
            rb_dates,
            f"[{pct_style}]{pct_str}[/{pct_style}]",
            res_tag,
        )

    console.print(table)
    console.print()
