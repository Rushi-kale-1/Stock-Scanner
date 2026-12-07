# Indian Stock Screener

A modular stock screening application for the NSE (India), with a terminal UI and a PySide6 desktop UI.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py      # terminal UI
python3 gui.py       # desktop UI (dark theme, PySide6)
```

The price database (`database/stock_data.db`) is not tracked in git; it is created on first run and filled via the Data update screen.

## Documentation

See `docs/stages/` for the full implementation specification.
See `scanners/README.md` for instructions on adding a new scanner.
