# Indian Stock Screener — Project Overview & Stage Map

## Purpose

Build a modular, extensible, terminal-based stock screening application for the Indian stock market (NSE).  
This document is the **master index** for all implementation stages.

---

## Two Core Responsibilities

| Responsibility | What it covers |
|---|---|
| **Data Infrastructure** | Universe management · Downloading OHLCV data · Incremental updates · SQLite storage · Sync metadata |
| **Scanner Infrastructure** | Plugin discovery · Interface validation · Execution engine · Result management · Export |

---

## Technology Stack

| Component | Library |
|---|---|
| Language | Python 3.11+ |
| Market data | `yfinance` |
| Data processing | `pandas` |
| Numerical ops | `numpy` |
| Local database | `sqlite3` (stdlib) |
| Terminal UI | `rich` |
| Excel export | `openpyxl` |
| Testing | `pytest` |

---

## Implementation Stages

| Stage | File | Focus |
|---|---|---|
| 0 | `00_overview.md` | This document — project map |
| 1 | `01_environment_setup.md` | macOS environment · venv · dependencies · directory scaffold |
| 2 | `02_stock_universe.md` | CSV universes · Nifty 50/500 · custom watchlist · runtime selection |
| 3 | `03_database_schema.md` | SQLite schema · all tables · migrations · initialization |
| 4 | `04_data_fetcher.md` | yfinance integration · OHLCV retrieval · normalization |
| 5 | `05_incremental_updater.md` | Coverage checking · missing-range detection · overlap · sync metadata |
| 6 | `06_data_manager.md` | Central data access layer for scanners · coverage validation |
| 7 | `07_scanner_interface.md` | Scanner Protocol/ABC · contract · metadata schema |
| 8 | `08_scanner_loader.md` | Dynamic discovery · interface validation · error isolation |
| 9 | `09_scanner_runner.md` | Execution engine · single/multi/all · history · failure isolation |
| 10 | `10_terminal_ui.md` | Rich menus · all workflows · progress bars · status displays |
| 11 | `11_result_manager.md` | CSV/Excel export · execution history · timestamped files |
| 12 | `12_testing.md` | pytest suite · mocks · deterministic data · all test categories |
| 13 | `13_configuration.md` | settings.py · user-persisted preferences · all tuneable knobs |
| 14 | `14_logging_errors.md` | Logging setup · per-module logs · error policies |
| 15 | `15_acceptance_checklist.md` | Final acceptance criteria checklist |

---

## Guiding Principles

1. **Correctness first** — never silently swallow bad data.
2. **Clear module boundaries** — each file has exactly one responsibility.
3. **Incremental downloads** — never re-fetch data that already exists.
4. **Plugin extensibility** — add a scanner by dropping a `.py` file; nothing else changes.
5. **No strategy code yet** — scanner infrastructure only at this stage.
6. **No paid APIs** — yfinance only; document its limitations.
7. **macOS local** — no cloud, no external DB server.

---

## Key Invariants

- `(symbol, trading_date)` is the unique key for all price records → enforced via SQLite `UNIQUE` constraint + `ON CONFLICT DO UPDATE`.
- Shorter lookback selections **never delete** older stored records.
- Weekends and NSE holidays are **never counted** as missing trading sessions.
- One stock failure during an update **never aborts** the remaining stocks.
- One scanner failure **never aborts** the remaining scanners.

---

## How to Use These Docs

Work through stages **in order**.  
Each stage document contains:

- **Goal** — what this stage produces.
- **Files to create / modify** — exact paths.
- **Implementation spec** — detailed requirements for every function/class.
- **Acceptance tests** — what must pass before moving to the next stage.
- **Checklist** — ✅ boxes to tick before proceeding.

Start with **Stage 1 → `01_environment_setup.md`**.
