# Stage 10 — Rich Terminal Interface

## Goal

Wire all previous stages into a complete, navigable terminal application using Rich. Every menu, progress display, and status table is defined here.

---

## Files to Create / Modify

```
main.py                     ← Rewrite from skeleton to full entry point
core/
└── terminal_ui.py          ← All Rich rendering and menu logic
config/
└── user_prefs.py           ← Persist user selections between runs
```

---

## 10.1 — `config/user_prefs.py`

```python
"""
config/user_prefs.py
====================
Persist user preferences between sessions.
Stored as JSON in config/user_prefs.json.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from config.settings import PREFS_FILE

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "default_universe":  "nifty500",
    "default_lookback":  "1y",
    "last_universe":     "nifty500",
    "last_lookback":     "1y",
}


def load() -> dict[str, Any]:
    if PREFS_FILE.exists():
        try:
            return {**DEFAULTS, **json.loads(PREFS_FILE.read_text())}
        except Exception as exc:
            logger.warning("Could not read prefs file: %s", exc)
    return dict(DEFAULTS)


def save(prefs: dict[str, Any]) -> None:
    try:
        PREFS_FILE.parent.mkdir(parents=True, exist_ok=True)
        PREFS_FILE.write_text(json.dumps(prefs, indent=2))
    except Exception as exc:
        logger.warning("Could not save prefs: %s", exc)


def get(key: str) -> Any:
    return load().get(key, DEFAULTS.get(key))


def set(key: str, value: Any) -> None:
    prefs = load()
    prefs[key] = value
    save(prefs)
```

---

## 10.2 — `core/terminal_ui.py`

```python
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
from config.universe_manager import load_symbols, load_universe, list_universes
from core.execution_manager import ExecutionManager
from core.scanner_loader import ScannerLoader
from data.data_manager import DataManager
from data.updater import calculate_requested_start

console = Console()

# ---------------------------------------------------------------------------
# Lookback options
# ---------------------------------------------------------------------------
LOOKBACK_OPTIONS: list[tuple[str, str]] = [
    ("5y",  "Last 5 years"),
    ("3y",  "Last 3 years"),
    ("2y",  "Last 2 years"),
    ("1y",  "Last 1 year"),
    ("6m",  "Last 6 months"),
    ("3m",  "Last 3 months"),
    ("30d", "Last 30 days"),
    ("15d", "Last 15 days"),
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
            choice = _prompt_choice(9)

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
            else:
                _invalid()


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
        symbols = load_symbols(universe_key)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]Error loading universe: {exc}[/red]")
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
    summary = _run_update_with_progress(dm, symbols, lookback_key, universe_key)

    # Display summary
    _print_update_summary(summary, universe_key, lookback_key, start_date, end_date)


def _universe_selection_menu() -> str | None:
    console.print("\n[bold]SELECT STOCK UNIVERSE[/bold]")
    last = user_prefs.get("last_universe")
    options = [
        ("1", "nifty50",  "Nifty 50"),
        ("2", "nifty500", "Nifty 500"),
        ("3", "custom",   "Custom watchlist"),
        ("4", None,       "Select individual stocks"),
        ("0", None,       "Back"),
    ]
    for num, _, label in options:
        default_marker = " [dim](last selected)[/dim]" if _ == last else ""
        console.print(f"  [cyan]{num}[/cyan]  {label}{default_marker}")
    console.print()

    choice = _prompt_choice(4)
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
        from config.universe_manager import load_individual
        records = load_individual(raw.split(","))
        if not records:
            console.print("[red]No valid symbols entered.[/red]")
            return None
        # Create a temporary "individual" universe key — handled specially
        # Store symbols in prefs temporarily
        user_prefs.set("individual_symbols", [r.symbol for r in records])
        return "individual"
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
            start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
            end_str   = Prompt.ask("Enter end date (YYYY-MM-DD)", default=str(end_date))
            end_date  = datetime.strptime(end_str,   "%Y-%m-%d").date()
            if end_date < start_date:
                console.print("[red]End date cannot be before start date.[/red]")
                continue
            return "custom", start_date, end_date
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")


def _run_update_with_progress(dm, symbols, lookback_key, universe_key):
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
        ("Universe",           universe_key),
        ("Period",             f"{lookback_key}  ({start_date} → {end_date})"),
        ("Total selected",     str(summary.total)),
        ("Successfully synced",str(summary.successful)),
        ("Failed",             str(summary.failed)),
        ("Partial / Warnings", str(summary.partial)),
        ("Records inserted",   str(summary.total_inserted)),
        ("Records updated",    str(summary.total_updated)),
        ("Latest market date", summary.latest_market_date or "—"),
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
    universe_k = _universe_selection_menu()
    if universe_k is None:
        return
    symbols = _load_symbols_for_universe(universe_k)
    if not symbols:
        return

    em     = ExecutionManager(dm)
    report = em.run_one(meta.scanner_id, symbols, universe_name=universe_k)
    _print_execution_report(report)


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
        return

    if not selected:
        console.print("[yellow]No valid scanners selected.[/yellow]")
        return

    universe_k = _universe_selection_menu()
    if universe_k is None:
        return
    symbols = _load_symbols_for_universe(universe_k)
    if not symbols:
        return

    em      = ExecutionManager(dm)
    summary = em.run_selected(
        [m.scanner_id for m in selected], symbols, universe_name=universe_k
    )
    _print_bulk_summary(summary)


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

    em      = ExecutionManager(dm)
    summary = em.run_all(symbols, universe_name=universe_k)
    _print_bulk_summary(summary)


# ---------------------------------------------------------------------------
# Menu 6 — View history
# ---------------------------------------------------------------------------

def view_history_menu(dm: DataManager) -> None:
    from data import storage
    em      = ExecutionManager(dm, db_path=dm._db_path)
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
            row["scanner_name"],
            str(row["stock_universe"] or ""),
            f"[{status_style}]{row['execution_status']}[/{status_style}]",
            str(row["stocks_processed"]),
            str(row["matched_stocks"]),
            f"{row['execution_duration']:.2f}",
        )
    console.print(t)
    _press_enter()


# ---------------------------------------------------------------------------
# Menu 7 — Configure universe
# ---------------------------------------------------------------------------

def configure_universe_menu() -> None:
    from config.universe_manager import add_to_custom, remove_from_custom, view_custom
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
        status = add_to_custom(raw.split(","))
        for sym, state in status.items():
            colour = "green" if state == "added" else "yellow"
            console.print(f"  [{colour}]{sym}: {state}[/{colour}]")
        _press_enter()
    elif choice == 3:
        raw = Prompt.ask("Enter symbols to remove (comma-separated)")
        status = remove_from_custom(raw.split(","))
        for sym, state in status.items():
            colour = "green" if state == "removed" else "yellow"
            console.print(f"  [{colour}]{sym}: {state}[/{colour}]")
        _press_enter()


# ---------------------------------------------------------------------------
# Menu 8 — Database status
# ---------------------------------------------------------------------------

def database_status_menu(dm: DataManager) -> None:
    console.print(Panel("[bold]DATABASE AND SYNCHRONIZATION STATUS[/bold]", style="cyan"))
    stats = dm.get_db_stats()
    db_path = dm._db_path
    db_size = db_path.stat().st_size / (1024 * 1024) if db_path.exists() else 0

    t = Table(box=box.SIMPLE_HEAVY, show_header=False)
    t.add_column("", style="dim", width=30)
    t.add_column("", style="bold")
    rows = [
        ("Total active stocks",         str(stats["total_stocks"])),
        ("Total daily price records",   str(stats["total_price_records"])),
        ("Earliest historical date",    str(stats["earliest_date"] or "—")),
        ("Latest historical date",      str(stats["latest_date"] or "—")),
        ("Stale / problem stocks",      str(stats["stale_or_problem_stocks"])),
        ("Last synchronization",        str(stats["last_sync_timestamp"] or "Never")),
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
            t.add_row(r.get("symbol", ""), r.get("signal_date", ""), r.get("notes", ""))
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


def _guard_scanners(metas) -> bool:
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
    try:
        return load_symbols(universe_key)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[red]Error: {exc}[/red]")
        return []
```

---

## 10.3 — `main.py` (final version)

```python
"""
main.py
=======
Entry point for the Indian Stock Screener.

Usage
-----
    python3 main.py

Initialises logging, ensures the database schema is ready,
then hands off to the terminal UI.
"""

import logging
import sys
from pathlib import Path

from config.settings import LOG_DIR, LOG_LEVEL, DATABASE_PATH
from data.storage import get_connection, init_database


def _setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / "app.log"

    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            # Only WARNING+ goes to stderr so the Rich UI stays clean.
            logging.StreamHandler(sys.stderr),
        ],
    )
    logging.getLogger("yfinance").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _ensure_db() -> None:
    """Create schema on first run; no-op on subsequent runs."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    init_database(conn)
    conn.close()


def main() -> None:
    _setup_logging()
    _ensure_db()

    from core.terminal_ui import run_app
    run_app()


if __name__ == "__main__":
    main()
```

---

## Acceptance Tests for Stage 10

- [ ] `python3 main.py` starts without errors and shows the main menu.
- [ ] Selecting option 1 → data update → Nifty 50 → 1 year runs the update (live network test).
- [ ] Selecting option 2 shows "No scanner modules found" when `scanners/` is empty of valid modules.
- [ ] Selecting option 8 shows the database status table.
- [ ] Entering `0` at the main menu exits cleanly.
- [ ] User preferences (last universe, last lookback) are remembered between runs.
- [ ] An invalid menu entry does not crash the application.

---

## Stage Checklist

- [ ] `config/user_prefs.py` created
- [ ] `core/terminal_ui.py` created with all 9 menu handlers
- [ ] `main.py` rewritten with logging and DB init
- [ ] Progress bar displays during data update
- [ ] All menus navigate correctly
- [ ] User selections are persisted in `config/user_prefs.json`

➡️ **Next: `11_result_manager.md`**
