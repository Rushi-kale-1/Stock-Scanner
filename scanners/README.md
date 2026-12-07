# Adding a New Scanner

Place a Python file inside this directory, e.g. `scanners/my_scanner.py`.

The application discovers it automatically on next startup.

## Minimum Contract

```python
SCANNER_ID   = "my_scanner"       # snake_case, unique
SCANNER_NAME = "My Scanner"       # human-readable
DESCRIPTION  = "What it does"
VERSION      = "1.0.0"

REQUIRED_HISTORY_DAYS = 200       # minimum trading sessions needed

def run(data: dict, config: dict) -> list[dict]:
    """
    Parameters
    ----------
    data   : dict[symbol -> pd.DataFrame]  — OHLCV data supplied by DataManager
    config : dict                          — scanner-specific overrides

    Returns
    -------
    list of dicts, one per matched stock.
    Each dict must include at least {"symbol": str, "signal_date": str}.
    """
    raise NotImplementedError("Implement run() with your screening logic.")
```

## Rules

- Do NOT import yfinance or manage SQLite directly.
- Do NOT call DataManager.update() — data is pre-loaded by the execution engine.
- Modules starting with `_` are ignored by the loader.
- The module must pass interface validation or it is skipped (error logged).

---

## Scanner Data Contract

When a scanner's `run()` function is called, the `data` argument is a `dict[str, pd.DataFrame]` with the following structure:

```python
# data["RELIANCE.NS"] looks like:
#
#                      symbol   open    high     low   close  adjusted_close     volume
# trading_date
# 2024-01-02      RELIANCE.NS  2800.0  2850.0  2790.0  2820.0          2820.0  5000000
# 2024-01-03      RELIANCE.NS  2820.0  2900.0  2810.0  2890.0          2890.0  6000000
# ...
```

**Rules for scanner authors:**

1. Use `close` for most price-based calculations (raw, unadjusted).
2. Use `adjusted_close` for calculations that must account for splits and dividends.
3. Never assume all sessions are present — check for gaps if your strategy is sensitive to them.
4. Never call `DataManager.update()` from inside `run()`.
5. Access data through `data[symbol]`; if a symbol is missing from the dict, it had no stored data.

