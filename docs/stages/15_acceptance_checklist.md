# Stage 15 — Final Acceptance Criteria & Quality Checklist

## Goal

Provide a comprehensive, itemized verification rubric based on the Master Development Prompt to confirm the complete system is production-ready, modular, and adhering to all specifications before production deployment.

---

## 15.1 — Master Acceptance Verification Matrix

| # | Requirement | Stage | Verification Command / Procedure | Pass Criteria |
|---|---|---|---|---|
| **1** | **macOS Compatibility & Entrypoint** | Stage 1, 10 | `python3 main.py` | Terminal interface launches cleanly on macOS without errors. |
| **2** | **Universe Support** | Stage 2 | Inspect `config/universes/` and select each universe in UI | `nifty50.csv`, `nifty500.csv`, and custom watchlists load correctly. |
| **3** | **Default Configurations** | Stage 1, 13 | Inspect `config/settings.py` and initial launch state | Defaults to Nifty 500 and 1-year lookback period. |
| **4** | **Runtime Lookback Selection** | Stage 5, 10 | Run update menu and select 5y, 3y, 2y, 1y, 6m, 3m, 30d, 15d, Custom | Correct start date is computed using calendar date arithmetic. |
| **5** | **Daily OHLCV via yfinance** | Stage 4 | Run data update on 1 stock (e.g. `RELIANCE.NS`) | Daily candles fetched; Open, High, Low, Close, Adj Close, Volume populated. |
| **6** | **SQLite Storage & Persistence** | Stage 3 | Query `database/stock_data.db` via `sqlite3` CLI | All 8 tables and indexes exist; data persists across process restarts. |
| **7** | **Initial Historical Ingestion** | Stage 4, 5 | Clear DB, run update for 1 stock for 1 year | All available daily candles within the period are stored. |
| **8** | **Subsequent Incremental Updates** | Stage 5 | Run update immediately again on the same stock | Zero redundant older records fetched; only overlap sessions refreshed. |
| **9** | **Lookback Expansion** | Stage 5 | Run 1y update, then run 2y update | Only the missing older 1-year segment is downloaded; existing data kept. |
| **10** | **UPSERT Idempotency** | Stage 3, 5 | Re-run update on identical date ranges | `ON CONFLICT(symbol, trading_date) DO UPDATE` fires; count remains unchanged. |
| **11** | **Duplicate Record Prevention** | Stage 3, 4 | Check SQLite `daily_prices` composite primary key | `(symbol, trading_date)` is strictly unique; duplicates impossible. |
| **12** | **No Deletion on Shorter Lookback** | Stage 5, 6 | Run 2y update, then run 30d update; check `MIN(trading_date)` | Earliest date remains 2 years ago; records are never deleted. |
| **13** | **Missing Trading Session Detection** | Stage 5 | Remove a row from DB mid-series, run coverage check | Internal gap flagged as `missing_sessions`; weekends/holidays ignored. |
| **14** | **Per-Stock Sync Metadata** | Stage 3, 5 | Inspect `sync_status` table | Earliest date, latest date, last sync timestamp, and status are accurate. |
| **15** | **Central Data Access for Scanners** | Stage 6 | Run scanner via `DataManager.get_ohlcv()` | Scanner receives `dict[str, pd.DataFrame]` directly from SQLite. |
| **16** | **Dynamic Scanner Discovery** | Stage 7, 8 | Add dummy scanner file to `scanners/` | Loader detects and displays it in menu without code changes to core. |
| **17** | **Single Scanner Execution** | Stage 9, 10 | Select option 3 in menu and run discovered scanner | Executes, records timing, outputs report, and writes to database. |
| **18** | **Multiple Scanner Execution** | Stage 9, 10 | Select option 4/5 in menu and run batch scanners | Discovered scanners execute sequentially; summary table rendered. |
| **19** | **Error Isolation** | Stage 8, 9 | Place a broken scanner raising `Exception` | Broken scanner marked `failed`; other scanners proceed normally. |
| **20** | **Results & History Export** | Stage 11 | Run scanner, check `results/csv/` and `results/excel/` | Timestamped CSV, multi-tab Excel, and execution history logged. |
| **21** | **Rich Terminal UI** | Stage 10 | Navigate through all 9 menus in `python3 main.py` | Professional styling, progress spinners, interactive prompts. |
| **22** | **Automated Test Suite** | Stage 12 | `python3 -m pytest tests/` | 100% test pass rate with mocked network dependencies. |

---

## 15.2 — Pre-Flight Sanity Commands

Before declaring the implementation complete, run this command sequence in terminal:

```bash
# 1. Activate environment
source .venv/bin/activate

# 2. Run static validation & imports
python3 -c "import config.settings, data.storage, data.fetcher, data.updater, core.scanner_loader; print('Imports verified')"

# 3. Execute complete test suite
python3 -m pytest tests/ -v

# 4. Verify scanner discovery with example template
python3 -c "from core.scanner_loader import ScannerLoader; print('Discovered:', ScannerLoader().discover())"

# 5. Launch UI
python3 main.py
```

---

## 15.3 — Completion Sign-Off

When all 22 criteria above are verified:
1. The infrastructure layer is complete.
2. The system is ready to host real screening strategies (e.g., CAN SLIM, Stage Analysis, Breakouts) simply by dropping files into `scanners/`.
