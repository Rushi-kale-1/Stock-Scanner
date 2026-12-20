"""
ui/services.py
==============
Thin, GUI-free functions that call the existing core/data layers.
Each opens its own DataManager so it is safe to run in a worker thread.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from config.settings import DATABASE_PATH
from config.universe_manager import list_universes, load_symbols
from core.execution_manager import ExecutionManager
from data import calendar, fetcher, storage, validator
from data.data_manager import DataManager

INDIA_TZ = ZoneInfo("Asia/Kolkata")
HISTORY_READY = time(15, 55)


def market_history_end(now: datetime | None = None) -> date:
    """Last session eligible for the daily history cache, in exchange time."""
    now = now.astimezone(INDIA_TZ) if now else datetime.now(INDIA_TZ)
    day = now.date() if now.time() >= HISTORY_READY else now.date() - timedelta(days=1)
    return calendar.last_trading_session(day)


def live_poll_interval(symbol: str, now: datetime) -> int | None:
    """Seconds between daily candle requests in Yahoo's regular India quote window."""
    now = now.astimezone(INDIA_TZ)
    if not calendar.is_trading_session(now.date()):
        return None
    clock = now.time()
    if symbol.endswith(".BO") and time(9, 30) <= clock < HISTORY_READY:
        return 300  # BSE quotes arrive 15 minutes behind the exchange
    if (symbol.endswith(".NS") or symbol.startswith("^")) and time(9, 15) <= clock < time(15, 50):
        return 60
    return None


def load_live_prices(symbols: list[str], today: date) -> dict[str, dict]:
    """Read provisional candles for the displayed tickers without writing the history cache."""
    response = fetcher.fetch_ohlcv(symbols, today, today, max_retries=1)
    bars = (bar for rows in response.values() for bar in rows if bar["trading_date"] == today.isoformat())
    return {bar["symbol"]: bar for bar in validator.validate_records(list(bars)).valid}


def load_overview(_progress=None) -> dict[str, Any]:
    """Everything the Dashboard and Database screens need, in one pass."""
    with DataManager() as dm:
        stats = dm.get_db_stats()
        sync_rows = [dict(r) for r in dm.get_all_sync_statuses()]
        with ExecutionManager(dm) as em:
            scanners = [
                {"id": m.scanner_id, "name": m.scanner_name,
                 "description": getattr(m, "description", "")}
                for m in em.available_scanners()
            ]
    history = _history()
    size_mb = DATABASE_PATH.stat().st_size / (1024 * 1024) if DATABASE_PATH.exists() else 0.0

    universes = {}
    for key in list_universes():
        try:
            universes[key] = len(load_symbols(key))
        except Exception:  # missing CSV shouldn't break the dashboard
            universes[key] = 0

    return {
        "stats": stats,
        "sync": sync_rows,
        "scanners": scanners,
        "history": history,
        "db_size_mb": size_mb,
        "universes": universes,
    }


def _history() -> list[dict]:
    conn = storage.get_connection(DATABASE_PATH)
    try:
        return [dict(r) for r in storage.get_execution_history(conn, limit=10)]
    finally:
        conn.close()


def data_age_days(latest: str | None) -> int | None:
    """Calendar days between the newest price row and today."""
    if not latest:
        return None
    try:
        return (date.today() - datetime.fromisoformat(str(latest)[:10]).date()).days
    except ValueError:
        return None


# ===========================================================================
# Universes
# ===========================================================================
import json

from config import user_prefs
from config.universe_manager import (
    add_to_custom, list_exported_universe_files, load_universe,
    load_universe_file, remove_from_custom,
)
from config.settings import DATABASE_PATH as _DB


def universe_records(key: str) -> list[dict]:
    return [r._asdict() for r in load_universe(key)]


def resolve_symbols(universe_key: str) -> list[str]:
    """Symbols for a built-in universe key, or an exported CSV 'file:<path>'."""
    if universe_key.startswith("file:"):
        return [r.symbol for r in load_universe_file(universe_key[5:])]
    if universe_key.startswith("watch:"):
        from ui import watchlist
        return watchlist.symbols(universe_key[6:])
    return load_symbols(universe_key)


def universe_choices() -> list[tuple[str, str]]:
    """(label, key) pairs for every selectable universe."""
    labels = {"nifty50": "Nifty 50", "nifty500": "Nifty 500", "niftytotal": "Nifty Total Market",
              "niftybank": "Nifty Bank", "niftyfin": "Nifty Financial Services", "niftypharma": "Nifty Pharma",
              "niftyit": "Nifty IT",
              "niftyauto": "Nifty Auto",
              "niftyfmcg": "Nifty FMCG",
              "niftymetal": "Nifty Metal",
              "niftyenergy": "Nifty Energy",
              "niftyrealty": "Nifty Realty",
              "niftypsubank": "Nifty PSU Bank",
              "niftyinfrastructure": "Nifty Infrastructure",
              "niftypse": "Nifty PSE",
              "niftymnc": "Nifty MNC",
              "niftyindiaconsumption": "Nifty India Consumption",
              "niftynext50": "Nifty Next 50",
              "niftymidcap50": "Nifty Midcap 50",
              "nifty100": "Nifty 100",
              "nifty200": "Nifty 200",
              "custom": "Custom watchlist", "ipo": "IPO stocks"}
    out = [(labels.get(k, k), k) for k in list_universes()]
    from ui import watchlist
    out += [(f"Watchlist: {n}", f"watch:{n}") for n in watchlist.names()]
    for f in list_exported_universe_files()[:10]:
        out.append((f"Export: {f.name}", f"file:{f}"))
    return out


def edit_custom(add: list[str] | None = None, remove: list[str] | None = None) -> dict:
    status = {}
    if add:
        status.update(add_to_custom(add))
    if remove:
        status.update(remove_from_custom(remove))
    return status


_company_cache: dict[str, dict] = {}


def company_lookup() -> dict[str, dict]:
    """symbol -> {company_name, sector}, merged across every built-in universe."""
    if not _company_cache:
        for key in list_universes():
            try:
                for r in load_universe(key):
                    cur = _company_cache.setdefault(r.symbol, {"company_name": "", "sector": ""})
                    cur["company_name"] = cur["company_name"] or r.company_name
                    cur["sector"] = cur["sector"] or r.sector
            except Exception:
                continue
        from config.indices import INDICES
        for sym, name in INDICES:
            _company_cache[sym] = {"company_name": name, "sector": "Index"}
    return _company_cache


# ===========================================================================
# Data update
# ===========================================================================

def update_prices(universe_key: str, lookback_key: str,
                  start: date | None, end: date | None, progress) -> dict:
    symbols = resolve_symbols(universe_key)
    with DataManager() as dm:
        kwargs = {}
        if lookback_key == "custom":
            kwargs = {"start_date": start, "end_date": end}
        summary = dm.update(
            symbols, lookback_key=lookback_key,
            progress_callback=lambda sym, cur, tot: progress(cur, tot, sym),
            **kwargs,
        )
    return {
        "total": summary.total, "successful": summary.successful,
        "failed": summary.failed, "partial": summary.partial,
        "inserted": summary.total_inserted, "updated": summary.total_updated,
        "latest_market_date": summary.latest_market_date,
    }


# ===========================================================================
# Scanners
# ===========================================================================

def scanner_info() -> list[dict]:
    """Scanner metadata plus its default config (for building the settings form)."""
    from core.scanner_loader import ScannerLoader
    loader = ScannerLoader()
    out = []
    for m in loader.discover():
        mod = loader.get_scanner_module(m.scanner_id)
        cfg = {}
        if mod is not None and callable(getattr(mod, "get_default_config", None)):
            try:
                cfg = mod.get_default_config()
            except Exception:
                cfg = {}
        out.append({"id": m.scanner_id, "name": m.scanner_name,
                    "description": m.description, "default_config": cfg,
                    "required_days": m.required_history_days})
    return out


def _latest_prices(conn, symbols: list[str]) -> dict[str, tuple[float, float]]:
    """symbol -> (last close, % change vs previous close)."""
    out = {}
    for s in symbols:
        rows = conn.execute(
            "SELECT close FROM daily_prices WHERE symbol=? ORDER BY trading_date DESC LIMIT 2",
            (s,)).fetchall()
        if rows and rows[0][0]:
            last = float(rows[0][0])
            prev = float(rows[1][0]) if len(rows) > 1 and rows[1][0] else None
            out[s] = (last, (last / prev - 1) * 100 if prev else 0.0)
    return out


def _flatten(metrics: dict) -> dict:
    return {k: v for k, v in (metrics or {}).items() if isinstance(v, (int, float, str, bool)) or v is None}


def _enrich(rows: list[dict]) -> list[dict]:
    lookup = company_lookup()
    conn = storage.get_connection(_DB)
    try:
        prices = _latest_prices(conn, [r["symbol"] for r in rows])
    finally:
        conn.close()
    try:
        rs = latest_rs([r["symbol"] for r in rows])
    except Exception:
        rs = {}
    for r in rows:
        info = lookup.get(r["symbol"], {})
        r["company"] = info.get("company_name", "")
        r["sector"] = info.get("sector", "")
        r["close"], r["change_pct"] = prices.get(r["symbol"], (None, None))
        r["rs"] = rs.get(r["symbol"])
    return rows


def _report_to_run(report, universe: str) -> dict:
    rows = [{
        "symbol": r["symbol"], "signal_date": r.get("signal_date", ""),
        "notes": r.get("notes", ""), "metrics": _flatten(r.get("metrics", {})),
    } for r in report.results]
    return {
        "execution_id": report.execution_id, "scanner_id": report.scanner_id,
        "scanner_name": report.scanner_name, "universe": universe,
        "status": report.execution_status, "processed": report.stocks_processed,
        "matched": report.matched_stocks, "duration": report.execution_duration,
        "timestamp": report.execution_timestamp, "errors": list(report.errors),
        "rows": _enrich(rows),
        "raw_results": report.results,
    }


def run_scanner(scanner_id: str, universe_key: str, config: dict | None, progress) -> dict:
    progress(0, 0, "Running scanner…")
    symbols = resolve_symbols(universe_key)
    with DataManager() as dm:
        with ExecutionManager(dm, db_path=DATABASE_PATH) as em:
            report = em.run_one(scanner_id, symbols, config=config, universe_name=universe_key)
    return _report_to_run(report, universe_key)


def run_all_scanners(universe_key: str, progress) -> list[dict]:
    runs = []
    infos = scanner_info()
    for i, info in enumerate(infos):
        progress(i, len(infos), info["name"])
        cfg = dict(info["default_config"])
        if "show_table" in cfg:
            cfg["show_table"] = False
        runs.append(run_scanner(info["id"], universe_key, cfg or None, lambda *_: None))
    progress(len(infos), len(infos), "Done")
    return runs


# ===========================================================================
# History
# ===========================================================================

def load_history(limit: int = 200) -> list[dict]:
    conn = storage.get_connection(DATABASE_PATH)
    try:
        return [dict(r) for r in storage.get_execution_history(conn, limit=limit)]
    finally:
        conn.close()


def load_stored_run(execution_id: str) -> dict:
    conn = storage.get_connection(DATABASE_PATH)
    try:
        ex = conn.execute(
            "SELECT * FROM scanner_execution_history WHERE execution_id=?",
            (execution_id,)).fetchone()
        res = conn.execute(
            "SELECT symbol, signal_date, result_data FROM scanner_results "
            "WHERE execution_id=? ORDER BY symbol", (execution_id,)).fetchall()
    finally:
        conn.close()
    if ex is None:
        raise ValueError("Run not found")
    rows = []
    for r in res:
        try:
            m = json.loads(r["result_data"] or "{}")
        except ValueError:
            m = {}
        rows.append({"symbol": r["symbol"], "signal_date": r["signal_date"],
                     "notes": "", "metrics": _flatten(m)})
    rows = _enrich(rows)
    raw = [{"symbol": r["symbol"], "signal_date": r["signal_date"],
            "metrics": r["metrics"], "notes": ""} for r in rows]
    return {
        "execution_id": execution_id, "scanner_id": ex["scanner_id"],
        "scanner_name": ex["scanner_name"], "universe": ex["stock_universe"],
        "status": ex["execution_status"], "processed": ex["stocks_processed"],
        "matched": ex["matched_stocks"], "duration": ex["execution_duration"],
        "timestamp": ex["execution_timestamp"], "errors": [],
        "rows": rows, "raw_results": raw,
    }


# ===========================================================================
# Export + chart data
# ===========================================================================

def export_run(run: dict, kind: str) -> str | None:
    from core.exporters import ExportManager
    em = ExportManager()
    results = run["raw_results"]
    name = run["scanner_name"]
    path = {"csv": em.export_csv, "excel": em.export_excel,
            "fyers": em.export_fyers_csv}[kind](results, scanner_name=name)
    return str(path) if path else None


def load_chart(symbol: str, sessions: int = 12000, with_rs: bool = True) -> dict:
    """OHLCV arrays (oldest first) for the candlestick chart, plus the RS rating line."""
    conn = storage.get_connection(DATABASE_PATH)
    try:
        rows = conn.execute(
            "SELECT trading_date, open, high, low, close, volume FROM daily_prices "
            "WHERE symbol=? ORDER BY trading_date DESC LIMIT ?", (symbol, sessions)).fetchall()
    finally:
        conn.close()
    rows = rows[::-1]
    out = {
        "symbol": symbol,
        "dates": [str(r[0])[:10] for r in rows],
        "open": [r[1] for r in rows], "high": [r[2] for r in rows],
        "low": [r[3] for r in rows], "close": [r[4] for r in rows],
        "volume": [r[5] or 0 for r in rows],
        "rs": None,
    }
    if with_rs and rows:
        try:
            out["rs"] = rs_series(symbol)
        except Exception:                      # the chart must never fail because of the RS line
            import logging
            logging.getLogger(__name__).warning("RS rating failed for %s", symbol, exc_info=True)
    return out


# ===========================================================================
# Relative Strength (Minervini) — ranked against the Nifty Total Market (750) universe
# ===========================================================================
import threading

RS_UNIVERSE = "niftytotal"
RS_MIN_STOCKS = 50          # fewer ranked stocks than this on a day -> ratings are not computed
_rs_lock = threading.Lock()
_rs: dict[str, Any] = {"key": None}      # replaced wholesale (never mutated) so readers see a consistent state


def _rs_db_key() -> tuple:
    """Cheap fingerprint of the price data (index lookups only, read-only, no table scan)."""
    import sqlite3
    try:
        conn = sqlite3.connect(f"file:{DATABASE_PATH}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return (None,)
    try:
        # one MAX() per statement: SQLite only uses its instant min/max index lookup that way
        return tuple(conn.execute(q).fetchone()[0] for q in (
            "SELECT MAX(rowid) FROM daily_prices", "SELECT MAX(trading_date) FROM daily_prices",
            "SELECT MAX(last_sync_timestamp) FROM sync_status"))
    finally:
        conn.close()


def _load_close_matrix() -> tuple[list[str], list[str], "Any"]:
    """(dates, symbols, closes[T x N] float32), streamed from SQLite in chunks so no
    per-row Python objects pile up (the old pandas route peaked at ~750 MB)."""
    import numpy as np
    conn = storage.get_connection(DATABASE_PATH)
    try:
        cur = conn.execute(
            "SELECT symbol, CAST(julianday(trading_date) - 2440587.5 AS INTEGER), close "
            "FROM daily_prices WHERE close IS NOT NULL")
        sym_ids: dict[str, int] = {}
        codes, days, vals = [], [], []
        while True:
            rows = cur.fetchmany(100_000)
            if not rows:
                break
            syms, d, c = zip(*rows)
            codes.append(np.fromiter((sym_ids.setdefault(x, len(sym_ids)) for x in syms), np.int32, len(syms)))
            days.append(np.asarray(d, dtype=np.int32))
            vals.append(np.asarray(c, dtype=np.float32))
            del rows, syms, d, c
    finally:
        conn.close()
    if not codes:
        return [], [], None
    code, day, val = np.concatenate(codes), np.concatenate(days), np.concatenate(vals)
    uniq, row = np.unique(day, return_inverse=True)
    mat = np.full((len(uniq), len(sym_ids)), np.nan, dtype=np.float32)
    mat[row, code] = val
    dates = [str(x) for x in uniq.astype("datetime64[D]")]
    return dates, list(sym_ids), mat


def _rs_state() -> dict[str, Any]:
    """Close matrix + universe ratings, built once per database state and then reused."""
    global _rs
    import numpy as np
    import pandas as pd
    from shared.indicators.relative_strength import rs_rating, rs_score, sorted_scores

    if _rs["key"] == _rs_db_key():
        return _rs
    with _rs_lock:
        key = _rs_db_key()
        if _rs["key"] == key:
            return _rs
        dates, symbols, mat = _load_close_matrix()
        if mat is None:
            _rs = {"key": key, "close": None}
            return _rs
        uni_set = set(load_symbols(RS_UNIVERSE))
        cols = np.array([s in uni_set for s in symbols])
        # Ratings are only meaningful once enough universe stocks trade; start a year before that
        # (the 252-session look-back). Skips decades of near-empty rows when a few symbols go back to 1990.
        if cols.any():
            enough = np.flatnonzero(np.isfinite(mat[:, cols]).sum(axis=1) >= RS_MIN_STOCKS)
            if len(enough):
                start = max(int(enough[0]) - 260, 0)
                mat, dates = mat[start:], dates[start:]
        close = pd.DataFrame(mat, index=pd.Index(dates), columns=symbols).ffill(limit=10)
        del mat
        uni = [s for s in symbols if s in uni_set]
        scores = rs_score(close[uni].to_numpy(np.float64))
        s_sorted, s_n = sorted_scores(scores)
        rating = rs_rating(pd.DataFrame(scores, index=close.index, columns=uni)).astype(np.float32)
        _rs = {"key": key, "dates": dates, "close": close, "universe": set(uni),
               "rating": rating, "sorted": s_sorted.astype(np.float32), "n": s_n}
        return _rs


def rs_series(symbol: str) -> dict | None:
    """{'dates': [...], 'rating': [...]} (1-99, None where unrated) for one symbol, or None."""
    import numpy as np
    from shared.indicators.relative_strength import rate_against, rs_score

    st = _rs_state()
    if st.get("close") is None or symbol not in st["close"].columns:
        return None
    if symbol in st["universe"]:
        r = st["rating"][symbol].to_numpy()
    else:                                        # outside the universe: rate against it, don't re-rank it
        r = rate_against(rs_score(st["close"][symbol].to_numpy(float)), st["sorted"], st["n"])
    ok = np.isfinite(r)
    if not ok.any():
        return None
    first = int(np.argmax(ok))
    return {"dates": st["dates"][first:], "rating": [None if not np.isfinite(v) else float(v) for v in r[first:]]}


def latest_rs(symbols: list[str]) -> dict[str, float]:
    """symbol -> newest RS rating for each symbol that has one."""
    import numpy as np
    from shared.indicators.relative_strength import rate_against, rs_score

    st = _rs_state()
    out: dict[str, float] = {}
    if st.get("close") is None:
        return out
    for s in symbols:
        if s not in st["close"].columns:
            continue
        if s in st["universe"]:
            v = st["rating"][s].iloc[-1]
        else:
            sc = rs_score(st["close"][s].to_numpy(float))
            v = rate_against(sc[-1:], st["sorted"][-1:], st["n"][-1:])[0]
        if np.isfinite(v):
            out[s] = float(v)
    return out


def delete_runs(execution_ids: list[str] | None = None) -> int:
    """Delete the given runs (None = every run) and their stored results."""
    conn = storage.get_connection(DATABASE_PATH)
    try:
        with storage.transaction(conn):
            if execution_ids is None:
                conn.execute("DELETE FROM scanner_results")
                n = conn.execute("DELETE FROM scanner_execution_history").rowcount
            else:
                n = 0
                for eid in execution_ids:
                    conn.execute("DELETE FROM scanner_results WHERE execution_id=?", (eid,))
                    n += conn.execute(
                        "DELETE FROM scanner_execution_history WHERE execution_id=?", (eid,)).rowcount
        return n
    finally:
        conn.close()


# ===========================================================================
# Watchlist + on-demand sync
# ===========================================================================

def symbol_catalog() -> list[tuple[str, str]]:
    """(symbol, company) for every stock we know about, for search-as-you-type."""
    from ui import watchlist

    known = {sym: info.get("company_name", "") for sym, info in company_lookup().items()}
    for sym in watchlist.all_symbols():
        known.setdefault(sym, "")
    return sorted(known.items())


def quotes(symbols: list[str]) -> dict[str, tuple[float, float, float]]:
    """symbol -> (last close, change, change %). Missing symbols are omitted."""
    conn = storage.get_connection(DATABASE_PATH)
    out = {}
    try:
        for s in symbols:
            rows = conn.execute(
                "SELECT close FROM daily_prices WHERE symbol=? ORDER BY trading_date DESC LIMIT 2",
                (s,)).fetchall()
            if rows and rows[0][0]:
                last = float(rows[0][0])
                prev = float(rows[1][0]) if len(rows) > 1 and rows[1][0] else None
                out[s] = (last, last - prev if prev else 0.0, (last / prev - 1) * 100 if prev else 0.0)
    finally:
        conn.close()
    return out


def all_sync_symbols() -> list[str]:
    """Every built-in universe plus every watchlist, de-duplicated."""
    from ui import watchlist
    seen: dict[str, None] = {}
    for key in list_universes():
        try:
            for s in load_symbols(key):
                seen[s] = None
        except Exception:
            continue
    from config.indices import INDICES
    for sym, _name in INDICES:
        seen[sym] = None
    for s in watchlist.all_symbols():
        seen[s] = None
    return list(seen)


def last_sync_age_hours() -> float | None:
    conn = storage.get_connection(DATABASE_PATH)
    try:
        ts = conn.execute("SELECT MAX(last_sync_timestamp) FROM sync_status").fetchone()[0]
    finally:
        conn.close()
    if not ts:
        return None
    try:
        from datetime import timezone
        t = datetime.fromisoformat(str(ts))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() / 3600
    except ValueError:
        return None


def sync_symbols(symbols: list[str], lookback_key: str, progress) -> dict:
    """Incremental price update for an explicit symbol list."""
    with DataManager() as dm:
        summary = dm.update(symbols, lookback_key=lookback_key, end_date=market_history_end(),
                            progress_callback=lambda sym, cur, tot: progress(cur, tot, sym))
    return {"total": summary.total, "successful": summary.successful, "failed": summary.failed,
            "symbols": {r.symbol for r in summary.results if r.inserted or r.updated},
            "partial": summary.partial, "inserted": summary.total_inserted,
            "updated": summary.total_updated, "latest_market_date": summary.latest_market_date}


def sync_all(lookback_key: str, progress) -> dict:
    return sync_symbols(all_sync_symbols(), lookback_key, progress)


def stale_symbols(symbols: list[str], max_age_hours: float = 4.0) -> list[str]:
    """Check sync age and refresh once a newly completed session becomes eligible."""
    now = datetime.now(timezone.utc)
    eligible_since = datetime.combine(market_history_end(now), HISTORY_READY, INDIA_TZ)
    if not symbols:
        return []
    stale = []
    conn = storage.get_connection(DATABASE_PATH)
    try:
        for symbol in dict.fromkeys(symbols):
            status = storage.get_sync_status(conn, symbol)
            timestamp = status["last_sync_timestamp"] if status else None
            try:
                synced = datetime.fromisoformat(timestamp) if timestamp else None
            except ValueError:
                synced = None
            if synced is not None and synced.tzinfo is None:
                synced = synced.replace(tzinfo=timezone.utc)
            if synced is None or synced < eligible_since or now - synced > timedelta(hours=max_age_hours):
                stale.append(symbol)
    finally:
        conn.close()
    return stale
