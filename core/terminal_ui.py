"""
core/terminal_ui.py
===================
Rich-based terminal interface for the Indian Stock Screener.

Responsibilities
----------------
- Render all menus, tables, progress bars and status panels.
- Handle user input (numbered menus, date prompts, symbol prompts).
- Delegate all data and scanner operations to the appropriate layer.
- Never contain business logic.

Menu flow
---------
main_menu()
  ├─ 1 → data_update_menu()
  │       ├─ universe_selection_menu()
  │       └─ lookback_menu() → trigger update
  ├─ 2 → view_scanners_menu()
  ├─ 3 → execute_scanner_menu()
  ├─ 4 → execute_multiple_scanners_menu()
  ├─ 5 → execute_all_scanners_menu()
  ├─ 6 → view_history_menu()
  ├─ 7 → configure_universe_menu()
  ├─ 8 → database_status_menu()
  ├─ 9 → settings_menu()
  └─ 0 → exit
"""

from __future__ import annotations

import logging
import sys
from datetime import date, datetime
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn,
)
from rich.prompt import Prompt
from rich.table import Table
from rich import box

from config import user_prefs
from config.settings import CONSOLE_WIDTH, CSV_DIR
from config.universe_manager import (
    add_to_custom,
    list_exported_universe_files,
    list_universes,
    load_individual,
    load_symbols,
    load_symbols_from_file,
    load_universe,
    load_universe_file,
    remove_from_custom,
    view_custom,
)
from core.execution_manager import ExecutionManager
from core.scanner_loader import ScannerLoader
from core import result_manager
from core.exporters import ExportManager
from data.data_manager import DataManager
from data.updater import calculate_requested_start

logger = logging.getLogger(__name__)

console = Console(width=CONSOLE_WIDTH) if CONSOLE_WIDTH else Console()

# ---------------------------------------------------------------------------
# Lookback options
# ---------------------------------------------------------------------------
LOOKBACK_OPTIONS: list[tuple[str, str]] = [
    ("5y",     "Last 5 years"),
    ("3y",     "Last 3 years"),
    ("2y",     "Last 2 years"),
    ("1y",     "Last 1 year"),
    ("6m",     "Last 6 months"),
    ("3m",     "Last 3 months"),
    ("30d",    "Last 30 days"),
    ("15d",    "Last 15 days"),
    ("max",    "All available history"),
    ("custom", "Custom date range"),
]

# ---------------------------------------------------------------------------
# Main menu
# ---------------------------------------------------------------------------

def run_app() -> None:
    """Application entry point. Runs the main menu loop."""
    _print_banner()

    with DataManager() as dm:
        while True:
            _main_menu()
            choice = _prompt_choice(10)

            try:
                if choice == 0:
                    console.print("[bold cyan]Goodbye.[/bold cyan]")
                    sys.exit(0)
                elif choice == 1:
                    data_update_menu(dm)
                elif choice == 2:
                    view_scanners_menu()
                elif choice == 3:
                    execute_scanner_menu(dm)
                elif choice == 4:
                    execute_multiple_scanners_menu(dm)
                elif choice == 5:
                    execute_all_scanners_menu(dm)
                elif choice == 6:
                    view_history_menu(dm)
                elif choice == 7:
                    configure_universe_menu()
                elif choice == 8:
                    database_status_menu(dm)
                elif choice == 9:
                    settings_menu()
                elif choice == 10:
                    _delete_all_exported_results(ExportManager())
                else:
                    _invalid()
            except SystemExit:
                raise
            except Exception as exc:
                logger.error("Error in menu option %s: %s", choice, exc, exc_info=True)
                console.print(f"[red]An error occurred: {exc}[/red]")
                _press_enter()


def _main_menu() -> None:
    console.print()
    console.print(Panel(
        "[bold]INDIAN STOCK SCREENER[/bold]",
        style="bold cyan", expand=False,
    ))
    items = [
        ("1", "Update stock market data"),
        ("2", "View available scanners"),
        ("3", "Execute a scanner"),
        ("4", "Execute multiple scanners"),
        ("5", "Execute all scanners"),
        ("6", "View previous execution history"),
        ("7", "Configure stock universe"),
        ("8", "Database and data synchronization status"),
        ("9", "Settings"),
        ("10", "Delete all exported results"),
        ("0", "Exit"),
    ]
    for num, label in items:
        console.print(f"  [bold cyan]{num}[/bold cyan]  {label}")
    console.print()


# ---------------------------------------------------------------------------
# Menu 1 — Data update
# ---------------------------------------------------------------------------

def data_update_menu(dm: DataManager) -> None:
    console.print(Panel("[bold]UPDATE STOCK MARKET DATA[/bold]", style="cyan"))

    # Universe selection
    universe_key = _universe_selection_menu()
    if universe_key is None:
        return

    # Lookback selection
    lookback_result = _lookback_menu()
    if lookback_result is None:
        return
    lookback_key, start_date, end_date = lookback_result

    # Load symbols
    try:
        symbols = _load_symbols_for_universe(universe_key)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]Error loading universe: {exc}[/red]")
        _press_enter()
        return

    if not symbols:
        console.print(f"[yellow]No symbols found for universe '{universe_key}'.[/yellow]")
        _press_enter()
        return

    _print_update_plan(universe_key, lookback_key, start_date, end_date, len(symbols))

    # Confirm
    confirm = Prompt.ask("Proceed with update?", choices=["y", "n"], default="y")
    if confirm.lower() != "y":
        return

    # Save prefs
    user_prefs.set("last_universe", universe_key)
    user_prefs.set("last_lookback", lookback_key)

    # Run update with progress bar
    summary = _run_update_with_progress(
        dm, symbols, lookback_key, universe_key, start_date=start_date, end_date=end_date
    )

    # Display summary
    _print_update_summary(summary, universe_key, lookback_key, start_date, end_date)
    _press_enter()


def _universe_selection_menu() -> str | None:
    console.print("\n[bold]SELECT STOCK UNIVERSE[/bold]")
    last = user_prefs.get("last_universe")
    options = [
        ("1", "nifty50",  "Nifty 50"),
        ("2", "nifty500", "Nifty 500"),
        ("3", "custom",   "Custom watchlist"),
        ("4", None,       "Select individual stocks"),
        ("5", None,       "Select from exported scanner CSV universe"),
        ("6", "ipo",      "IPO stocks"),
        ("0", None,       "Back"),
    ]
    for num, opt_key, label in options:
        default_marker = " [dim](last selected)[/dim]" if opt_key == last else ""
        console.print(f"  [cyan]{num}[/cyan]  {label}{default_marker}")
    console.print()

    choice = _prompt_choice(6)
    if choice == 0:
        return None
    if choice == 1:
        return "nifty50"
    if choice == 2:
        return "nifty500"
    if choice == 3:
        return "custom"
    if choice == 4:
        raw = Prompt.ask("Enter symbols separated by commas (e.g. RELIANCE,TCS)")
        records = load_individual([s.strip() for s in raw.split(",") if s.strip()])
        if not records:
            console.print("[red]No valid symbols entered.[/red]")
            _press_enter()
            return None
        # Create a temporary "individual" universe key — handled specially
        # Store symbols in prefs temporarily
        user_prefs.set("individual_symbols", [r.symbol for r in records])
        return "individual"
    if choice == 5:
        exported_files = list_exported_universe_files()
        if not exported_files:
            console.print("[yellow]No exported CSV universe files found in results/csv/.[/yellow]")
            _press_enter()
            return None

        console.print("\n[bold]Select an exported CSV universe:[/bold]")
        for idx, fpath in enumerate(exported_files[:10], 1):
            try:
                rec_count = len(load_universe_file(fpath))
                console.print(f"  [cyan]{idx}[/cyan]  {fpath.name}  [dim]({rec_count} stocks)[/dim]")
            except Exception:
                console.print(f"  [cyan]{idx}[/cyan]  {fpath.name}")
        console.print("  [cyan]0[/cyan]  Back\n")

        sub_choice = _prompt_choice(min(len(exported_files), 10))
        if sub_choice == 0:
            return None
        chosen_path = exported_files[sub_choice - 1]
        symbols = load_symbols_from_file(chosen_path)
        if not symbols:
            console.print("[red]No valid symbols found in selected file.[/red]")
            _press_enter()
            return None
        user_prefs.set("exported_csv_symbols", symbols)
        return "exported_csv"
    if choice == 6:
        return "ipo"
    return None


def _lookback_menu() -> tuple[str, date, date] | None:
    console.print("\n[bold]SELECT HISTORICAL DATA PERIOD[/bold]")
    last = user_prefs.get("last_lookback")
    end_date = date.today()

    for idx, (key, label) in enumerate(LOOKBACK_OPTIONS, 1):
        marker = " [dim](last selected)[/dim]" if key == last else ""
        console.print(f"  [cyan]{idx}[/cyan]  {label}{marker}")
    console.print("  [cyan]0[/cyan]  Back\n")

    choice = _prompt_choice(len(LOOKBACK_OPTIONS))
    if choice == 0:
        return None

    if 1 <= choice <= len(LOOKBACK_OPTIONS) - 1:
        key, _ = LOOKBACK_OPTIONS[choice - 1]
        start_date = calculate_requested_start(key, reference=end_date)
        return key, start_date, end_date

    # Custom date range
    while True:
        try:
            start_str = Prompt.ask("Enter start date (YYYY-MM-DD)")
            start_date = datetime.strptime(start_str.strip(), "%Y-%m-%d").date()
            end_str   = Prompt.ask("Enter end date (YYYY-MM-DD)", default=str(end_date))
            end_date_val = datetime.strptime(end_str.strip(), "%Y-%m-%d").date()
            if end_date_val < start_date:
                console.print("[red]End date cannot be before start date.[/red]")
                continue
            return "custom", start_date, end_date_val
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")


def _run_update_with_progress(
    dm: DataManager,
    symbols: list[str],
    lookback_key: str,
    universe_key: str,
    start_date: date | None = None,
    end_date: date | None = None,
):
    total = len(symbols)
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("Updating ...", total=total)

        def _cb(symbol, current, _total):
            progress.update(task, completed=current,
                            description=f"[cyan]{symbol}[/cyan]")

        if lookback_key == "custom" and start_date is not None:
            summary = dm.update(
                symbols,
                lookback_key=lookback_key,
                end_date=end_date,
                start_date=start_date,
                progress_callback=_cb,
            )
        else:
            summary = dm.update(
                symbols,
                lookback_key=lookback_key,
                progress_callback=_cb,
            )
    return summary


def _print_update_plan(universe_key, lookback_key, start_date, end_date, count):
    console.print(f"\n  Universe:  [bold]{universe_key}[/bold]")
    console.print(f"  Period:    [bold]{lookback_key}[/bold]  ({start_date} → {end_date})")
    console.print(f"  Symbols:   [bold]{count}[/bold]")
    console.print()


def _print_update_summary(summary, universe_key, lookback_key, start_date, end_date):
    t = Table(title="Update Summary", box=box.SIMPLE_HEAVY, show_header=False)
    t.add_column("", style="dim", width=30)
    t.add_column("", style="bold")
    rows = [
        ("Universe",            str(universe_key)),
        ("Period",              f"{lookback_key}  ({start_date} → {end_date})"),
        ("Total selected",      str(getattr(summary, "total", 0))),
        ("Successfully synced", str(getattr(summary, "successful", 0))),
        ("Failed",              str(getattr(summary, "failed", 0))),
        ("Partial / Warnings",  str(getattr(summary, "partial", 0))),
        ("Records inserted",    str(getattr(summary, "total_inserted", 0))),
        ("Records updated",     str(getattr(summary, "total_updated", 0))),
        ("Latest market date",  str(getattr(summary, "latest_market_date", "—") or "—")),
    ]
    for k, v in rows:
        t.add_row(k, v)
    console.print(t)


# ---------------------------------------------------------------------------
# Menu 2 — View available scanners
# ---------------------------------------------------------------------------

def view_scanners_menu() -> None:
    loader = ScannerLoader()
    metas  = loader.discover()
    console.print(Panel("[bold]AVAILABLE SCANNERS[/bold]", style="cyan"))

    if not metas:
        console.print(
            "[yellow]No scanner modules found in the scanners/ directory.[/yellow]\n"
            "To add a scanner:\n"
            "  1. Copy  scanners/_example_template.py  to  scanners/my_scanner.py\n"
            "  2. Set the SCANNER_ID, SCANNER_NAME, DESCRIPTION, VERSION, "
            "REQUIRED_HISTORY_DAYS constants.\n"
            "  3. Implement the  run(data, config)  function.\n"
            "  4. The application will discover it automatically on the next run."
        )
        _press_enter()
        return

    t = Table(box=box.SIMPLE_HEAVY)
    t.add_column("#",           style="cyan",  width=4)
    t.add_column("ID",          style="bold",  width=24)
    t.add_column("Name",        width=28)
    t.add_column("Version",     width=8)
    t.add_column("Min sessions",width=12)
    t.add_column("Description")

    for i, m in enumerate(metas, 1):
        t.add_row(
            str(i), m.scanner_id, m.scanner_name,
            m.version, str(m.required_history_days), m.description,
        )
    console.print(t)
    _press_enter()


# ---------------------------------------------------------------------------
# Menu 3 — Execute a single scanner
# ---------------------------------------------------------------------------

def execute_scanner_menu(dm: DataManager) -> None:
    loader = ScannerLoader()
    metas  = loader.discover()
    if not _guard_scanners(metas):
        return

    console.print(Panel("[bold]EXECUTE A SCANNER[/bold]", style="cyan"))
    for i, m in enumerate(metas, 1):
        console.print(f"  [cyan]{i}[/cyan]  {m.scanner_name}  [dim]({m.scanner_id})[/dim]")
    console.print("  [cyan]0[/cyan]  Back\n")

    choice = _prompt_choice(len(metas))
    if choice == 0:
        return

    meta       = metas[choice - 1]
    scanner_mod = loader.get_scanner_module(meta.scanner_id)
    scanner_config = None
    if scanner_mod and hasattr(scanner_mod, "configure_interactively") and callable(scanner_mod.configure_interactively):
        scanner_config = scanner_mod.configure_interactively()
        if scanner_config is None:
            return

    universe_k = _universe_selection_menu()
    if universe_k is None:
        return
    symbols = _load_symbols_for_universe(universe_k)
    if not symbols:
        return

    with ExecutionManager(dm, db_path=getattr(dm, "_db_path", None)) as em:
        report = em.run_one(meta.scanner_id, symbols, config=scanner_config, universe_name=universe_k)

    _post_execution_menu(report, dm, universe_name=universe_k)


# ---------------------------------------------------------------------------
# Menu 4 — Execute multiple scanners
# ---------------------------------------------------------------------------

def execute_multiple_scanners_menu(dm: DataManager) -> None:
    loader = ScannerLoader()
    metas  = loader.discover()
    if not _guard_scanners(metas):
        return

    console.print(Panel("[bold]EXECUTE MULTIPLE SCANNERS[/bold]", style="cyan"))
    for i, m in enumerate(metas, 1):
        console.print(f"  [cyan]{i}[/cyan]  {m.scanner_name}")
    console.print("  [cyan]0[/cyan]  Back\n")

    raw = Prompt.ask("Enter scanner numbers (comma-separated, e.g. 1,3)")
    try:
        indices = [int(x.strip()) for x in raw.split(",") if x.strip()]
        selected = [metas[i - 1] for i in indices if 1 <= i <= len(metas)]
    except (ValueError, IndexError):
        console.print("[red]Invalid selection.[/red]")
        _press_enter()
        return

    if not selected:
        console.print("[yellow]No valid scanners selected.[/yellow]")
        _press_enter()
        return

    universe_k = _universe_selection_menu()
    if universe_k is None:
        return
    symbols = _load_symbols_for_universe(universe_k)
    if not symbols:
        return

    with ExecutionManager(dm, db_path=getattr(dm, "_db_path", None)) as em:
        summary = em.run_selected(
            [m.scanner_id for m in selected], symbols, universe_name=universe_k
        )

    _bulk_post_execution_menu(summary, dm, universe_name=universe_k)


# ---------------------------------------------------------------------------
# Menu 5 — Execute all scanners
# ---------------------------------------------------------------------------

def execute_all_scanners_menu(dm: DataManager) -> None:
    loader = ScannerLoader()
    metas  = loader.discover()
    if not _guard_scanners(metas):
        return

    universe_k = _universe_selection_menu()
    if universe_k is None:
        return
    symbols = _load_symbols_for_universe(universe_k)
    if not symbols:
        return

    with ExecutionManager(dm, db_path=getattr(dm, "_db_path", None)) as em:
        summary = em.run_all(symbols, universe_name=universe_k)

    _bulk_post_execution_menu(summary, dm, universe_name=universe_k)


# ---------------------------------------------------------------------------
# Menu 6 — View history
# ---------------------------------------------------------------------------

def view_history_menu(dm: DataManager) -> None:
    with ExecutionManager(dm, db_path=getattr(dm, "_db_path", None)) as em:
        history = em.get_history(limit=20)
    console.print(Panel("[bold]EXECUTION HISTORY[/bold]", style="cyan"))

    if not history:
        console.print("[dim]No execution history found.[/dim]")
        _press_enter()
        return

    t = Table(box=box.SIMPLE_HEAVY)
    t.add_column("Timestamp",    width=22)
    t.add_column("Scanner",      width=24)
    t.add_column("Universe",     width=10)
    t.add_column("Status",       width=10)
    t.add_column("Processed",    width=10)
    t.add_column("Matched",      width=8)
    t.add_column("Duration(s)",  width=10)

    for row in history:
        status_style = "green" if row["execution_status"] == "success" else "red"
        t.add_row(
            str(row["execution_timestamp"])[:19],
            str(row["scanner_name"]),
            str(row["stock_universe"] or ""),
            f"[{status_style}]{row['execution_status']}[/{status_style}]",
            str(row["stocks_processed"]),
            str(row["matched_stocks"]),
            f"{float(row['execution_duration'] or 0.0):.2f}",
        )
    console.print(t)
    _press_enter()


# ---------------------------------------------------------------------------
# Menu 7 — Configure universe
# ---------------------------------------------------------------------------

def configure_universe_menu() -> None:
    console.print(Panel("[bold]CONFIGURE STOCK UNIVERSE[/bold]", style="cyan"))
    console.print("  [cyan]1[/cyan]  View custom watchlist")
    console.print("  [cyan]2[/cyan]  Add symbols to custom watchlist")
    console.print("  [cyan]3[/cyan]  Remove symbols from custom watchlist")
    console.print("  [cyan]0[/cyan]  Back\n")

    choice = _prompt_choice(3)
    if choice == 0:
        return
    elif choice == 1:
        records = view_custom()
        if not records:
            console.print("[dim]Custom watchlist is empty.[/dim]")
        else:
            t = Table(box=box.SIMPLE)
            t.add_column("Symbol")
            t.add_column("Company")
            t.add_column("Sector")
            for r in records:
                t.add_row(r.symbol, r.company_name, r.sector)
            console.print(t)
        _press_enter()
    elif choice == 2:
        raw = Prompt.ask("Enter symbols to add (comma-separated)")
        symbols = [s.strip() for s in raw.split(",") if s.strip()]
        if symbols:
            status = add_to_custom(symbols)
            for sym, state in status.items():
                colour = "green" if state == "added" else "yellow"
                console.print(f"  [{colour}]{sym}: {state}[/{colour}]")
        else:
            console.print("[yellow]No symbols provided.[/yellow]")
        _press_enter()
    elif choice == 3:
        raw = Prompt.ask("Enter symbols to remove (comma-separated)")
        symbols = [s.strip() for s in raw.split(",") if s.strip()]
        if symbols:
            status = remove_from_custom(symbols)
            for sym, state in status.items():
                colour = "green" if state == "removed" else "yellow"
                console.print(f"  [{colour}]{sym}: {state}[/{colour}]")
        else:
            console.print("[yellow]No symbols provided.[/yellow]")
        _press_enter()


# ---------------------------------------------------------------------------
# Menu 8 — Database status
# ---------------------------------------------------------------------------

def database_status_menu(dm: DataManager) -> None:
    console.print(Panel("[bold]DATABASE AND SYNCHRONIZATION STATUS[/bold]", style="cyan"))
    stats = dm.get_db_stats()
    db_path = getattr(dm, "_db_path", None)
    db_size = db_path.stat().st_size / (1024 * 1024) if (db_path and db_path.exists()) else 0

    t = Table(box=box.SIMPLE_HEAVY, show_header=False)
    t.add_column("", style="dim", width=30)
    t.add_column("", style="bold")
    rows = [
        ("Total active stocks",         str(stats.get("total_stocks", 0))),
        ("Total daily price records",   str(stats.get("total_price_records", 0))),
        ("Earliest historical date",    str(stats.get("earliest_date") or "—")),
        ("Latest historical date",      str(stats.get("latest_date") or "—")),
        ("Stale / problem stocks",      str(stats.get("stale_or_problem_stocks", 0))),
        ("Last synchronization",        str(stats.get("last_sync_timestamp") or "Never")),
        ("Database file size",          f"{db_size:.2f} MB"),
    ]
    for k, v in rows:
        t.add_row(k, v)
    console.print(t)
    _press_enter()


# ---------------------------------------------------------------------------
# Menu 9 — Settings
# ---------------------------------------------------------------------------

def settings_menu() -> None:
    prefs = user_prefs.load()
    console.print(Panel("[bold]SETTINGS[/bold]", style="cyan"))
    console.print(f"  Default universe:  [bold]{prefs.get('default_universe')}[/bold]")
    console.print(f"  Default lookback:  [bold]{prefs.get('default_lookback')}[/bold]")
    console.print()
    console.print("  [cyan]1[/cyan]  Reset to defaults")
    console.print("  [cyan]0[/cyan]  Back\n")
    choice = _prompt_choice(1)
    if choice == 1:
        user_prefs.save(dict(user_prefs.DEFAULTS))
        console.print("[green]Preferences reset to defaults.[/green]")
    _press_enter()


# ---------------------------------------------------------------------------
# Shared display helpers
# ---------------------------------------------------------------------------

def _post_execution_menu(report: Any, dm: DataManager, universe_name: str = "") -> None:
    if not report.matched_stocks:
        _print_execution_report(report)
        return

    export_mgr = ExportManager()

    while True:
        console.print(Panel("[bold]SCANNER EXECUTION COMPLETED[/bold]", style="cyan"))
        console.print(f"  Scanner: [bold]{report.scanner_name}[/bold]")
        console.print(f"  Matched Stocks: [green]{report.matched_stocks}[/green] / {report.stocks_processed}")
        console.print(f"  Duration: {report.execution_duration:.2f}s\n")

        console.print("  [cyan]1[/cyan]  View results.")
        console.print("  [cyan]2[/cyan]  Export to Excel.")
        console.print("  [cyan]3[/cyan]  Export to CSV.")
        console.print("  [cyan]4[/cyan]  Export both formats.")
        console.print("  [cyan]5[/cyan]  Return to main menu.")
        console.print("  [cyan]6[/cyan]  Export Fyres Compatible CSV.")
        console.print("  [cyan]7[/cyan]  Delete all exported CSV, Excel, and log results.\n")

        choice = _prompt_choice(7)
        if choice == 1:
            _print_execution_report(report)
        elif choice == 2:
            if not report.results:
                console.print("[yellow]No qualifying stocks to export.[/yellow]")
            else:
                p = export_mgr.export_excel(report)
                if p:
                    console.print(f"[bold green]✓ Exported to Excel:[/bold green] {p}")
                else:
                    console.print("[red]Excel export failed.[/red]")
            _press_enter()
        elif choice == 3:
            if not report.results:
                console.print("[yellow]No qualifying stocks to export.[/yellow]")
            else:
                p = export_mgr.export_csv(report)
                if p:
                    console.print(f"[bold green]✓ Exported to CSV:[/bold green] {p}")
                else:
                    console.print("[red]CSV export failed.[/red]")
            _press_enter()
        elif choice == 4:
            if not report.results:
                console.print("[yellow]No qualifying stocks to export.[/yellow]")
            else:
                out = export_mgr.export_both(report)
                if out.get("excel"):
                    console.print(f"[bold green]✓ Exported to Excel:[/bold green] {out['excel']}")
                if out.get("csv"):
                    console.print(f"[bold green]✓ Exported to CSV:[/bold green] {out['csv']}")
            _press_enter()
        elif choice == 6:
            if not report.results:
                console.print("[yellow]No qualifying stocks to export.[/yellow]")
            else:
                p = export_mgr.export_fyers_csv(report)
                if p:
                    console.print(f"[bold green]✓ Exported Fyres Compatible CSV:[/bold green] {p}")
                else:
                    console.print("[red]Fyres Compatible CSV export failed.[/red]")
            _press_enter()
        elif choice == 7:
            _delete_all_exported_results(export_mgr)
        elif choice == 5 or choice == 0:
            break


def _bulk_post_execution_menu(summary: Any, dm: DataManager, universe_name: str = "") -> None:
    if not summary.total_matches:
        _print_bulk_summary(summary)
        return

    export_mgr = ExportManager()
    total_duration = sum(getattr(r, "execution_duration", 0.0) for r in getattr(summary, "reports", []))

    while True:
        console.print(Panel("[bold]SCANNER EXECUTION COMPLETED[/bold]", style="cyan"))
        console.print(f"  Total Scanners: {summary.total_scanners}")
        console.print(f"  Total Matches: [green]{summary.total_matches}[/green]")
        console.print(f"  Duration: {total_duration:.2f}s\n")

        console.print("  [cyan]1[/cyan]  View summary.")
        console.print("  [cyan]2[/cyan]  Export all scanners (Excel & CSV).")
        console.print("  [cyan]3[/cyan]  Export individual scanner results.")
        console.print("  [cyan]4[/cyan]  Return to main menu.")
        console.print("  [cyan]5[/cyan]  Delete all exported CSV, Excel, and log results.\n")

        choice = _prompt_choice(5)
        if choice == 1:
            _print_bulk_summary(summary)
        elif choice == 2:
            for r in summary.reports:
                if r.results:
                    out = export_mgr.export_both(r)
                    if out.get("excel"):
                        console.print(f"[bold green]✓ Excel ({r.scanner_name}):[/bold green] {out['excel']}")
                    if out.get("csv"):
                        console.print(f"[bold green]✓ CSV ({r.scanner_name}):[/bold green] {out['csv']}")
            _press_enter()
        elif choice == 3:
            valid_reports = [r for r in summary.reports if r.results]
            if not valid_reports:
                console.print("[yellow]None of the scanners produced qualifying results to export.[/yellow]")
                _press_enter()
                continue

            console.print("\n[bold]Select scanner to export:[/bold]")
            for idx, r in enumerate(valid_reports, 1):
                console.print(f"  [cyan]{idx}[/cyan]  {r.scanner_name} ({len(r.results)} matches)")
            console.print("  [cyan]0[/cyan]  Back\n")

            sub_choice = _prompt_choice(len(valid_reports))
            if sub_choice > 0:
                selected_rep = valid_reports[sub_choice - 1]
                _post_execution_menu(selected_rep, dm, universe_name)
        elif choice == 5:
            _delete_all_exported_results(export_mgr)
        elif choice == 4 or choice == 0:
            break


def _print_execution_report(report) -> None:
    status_colour = "green" if report.execution_status == "success" else "yellow"
    console.print(Panel(
        f"[bold]{report.scanner_name}[/bold]\n"
        f"Status: [{status_colour}]{report.execution_status}[/{status_colour}]  |  "
        f"Matched: [bold]{report.matched_stocks}[/bold] / {report.stocks_processed}  |  "
        f"Duration: {report.execution_duration:.2f}s",
        style="cyan",
    ))

    if report.results:
        t = Table(box=box.SIMPLE)
        t.add_column("Symbol")
        t.add_column("Signal Date")
        t.add_column("Notes")
        for r in report.results:
            t.add_row(str(r.get("symbol", "")), str(r.get("signal_date", "")), str(r.get("notes", "")))
        console.print(t)
    else:
        console.print("[dim]No stocks matched.[/dim]")

    if report.errors:
        for err in report.errors:
            console.print(f"  [yellow]⚠ {err}[/yellow]")

    _press_enter()


def _print_bulk_summary(summary) -> None:
    console.print(Panel(
        f"[bold]Execution Summary[/bold]\n"
        f"Scanners: {summary.total_scanners}  |  "
        f"Successful: [green]{summary.successful}[/green]  |  "
        f"Failed: [red]{summary.failed}[/red]  |  "
        f"Skipped: [yellow]{summary.skipped}[/yellow]  |  "
        f"Total matches: [bold]{summary.total_matches}[/bold]",
        style="cyan",
    ))
    for report in summary.reports:
        status_colour = "green" if report.execution_status == "success" else "red"
        console.print(
            f"  [{status_colour}]{report.scanner_name}[/{status_colour}]  "
            f"matched={report.matched_stocks}  "
            f"duration={report.execution_duration:.2f}s"
        )
    _press_enter()


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _delete_all_exported_results(export_mgr: ExportManager) -> None:
    """Confirm and remove every generated CSV, Excel, and log file."""
    confirm = Prompt.ask(
        "[bold red]Delete all exported CSV, Excel, and log files? This cannot be undone[/bold red]",
        choices=["y", "n"],
        default="n",
    )
    if confirm.lower() != "y":
        console.print("[yellow]Export deletion cancelled.[/yellow]")
        _press_enter()
        return

    deleted = export_mgr.delete_all_exports()
    total = deleted["csv"] + deleted["excel"] + deleted["log"]
    console.print(
        f"[bold green]✓ Deleted {total} export file(s):[/bold green] "
        f"{deleted['csv']} CSV, {deleted['excel']} Excel, {deleted['log']} log."
    )
    _press_enter()

def _print_banner() -> None:
    console.print()
    console.print(Panel(
        "[bold cyan]INDIAN STOCK SCREENER[/bold cyan]\n"
        "[dim]NSE · Powered by yfinance · Data stored locally in SQLite[/dim]",
        style="bold cyan",
        expand=False,
    ))


def _prompt_choice(max_choice: int) -> int:
    while True:
        raw = Prompt.ask(f"Enter choice [0–{max_choice}]")
        try:
            n = int(raw.strip())
            if 0 <= n <= max_choice:
                return n
        except ValueError:
            pass
        console.print(f"[red]Please enter a number between 0 and {max_choice}.[/red]")


def _press_enter() -> None:
    Prompt.ask("\n[dim]Press Enter to continue[/dim]", default="")


def _invalid() -> None:
    console.print("[red]Invalid choice. Please try again.[/red]")


def _guard_scanners(metas: list) -> bool:
    if not metas:
        console.print(
            "[yellow]No scanners found. See scanners/README.md for instructions.[/yellow]"
        )
        _press_enter()
        return False
    return True


def _load_symbols_for_universe(universe_key: str) -> list[str]:
    if universe_key == "individual":
        return user_prefs.get("individual_symbols") or []
    if universe_key == "exported_csv":
        return user_prefs.get("exported_csv_symbols") or []
    try:
        return load_symbols(universe_key)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]Error: {exc}[/red]")
        return []
