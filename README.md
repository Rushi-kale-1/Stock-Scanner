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

## Daily research tracker

The Dashboard tracks recurring research activities, notes, skips, and a rolling
30-day consistency calendar. Green means every scheduled item was completed,
orange means partially completed, and red means none completed. Skipped items
are excluded from the completion rate. Streaks count consecutive fully completed
scheduled days; unscheduled days do not break them, and today is allowed to be
in progress. Edits and archives apply from the day they are made, preserving
older schedules. Use the calendar to review and correct earlier days.

The tracker saves changes immediately in `database/research.db`. To synchronize
with Google Sheets:

1. In Google Cloud, create a project, enable the Google Sheets API, and create a
   service account with a JSON key. Keep that key private and outside this
   repository. Install the dependencies in `requirements.txt` and rebuild the
   desktop app if you use a packaged build.
2. Create a **new, dedicated blank Google spreadsheet**. Share it as Editor with
   the service account's email address. Do not manually edit its first sheet:
   columns A–D contain the tracker's event log. The spreadsheet ID is the part
   between `/d/` and `/edit` in its URL.
3. On the dashboard, choose **Settings → Connect Google Sheet**, enter the ID, and select
   the JSON key. Use the same sheet on another computer to share your history.

The app syncs in the background on launch, after changes, and approximately once
per minute. When offline, changes remain on the computer and are retried later;
failed syncs are shown on the dashboard. Changes are merged by event ID; if the
same item is changed on different devices, the latest timestamp wins. Device
clocks should be accurate. Do not delete the local database until pending changes
have synced. Back up the sheet and the local database separately.

For NSE trading-day activities the tracker refreshes the NSE capital-market
holiday list at startup and when the date changes. The last successfully fetched
list is cached for offline use; 2026 also has a bundled list. The NSE endpoint
normally returns its current published year, so a future year cannot be loaded
until NSE publishes it. Unverified years are labelled provisional on the
dashboard and currently count weekdays as trading days. NSE may change its
endpoint or announce exceptional closures, and special weekend sessions are not
currently included. Check the exchange calendar if those distinctions matter.

If NSE blocks automatic calendar requests (for example, HTTP 403), the app
keeps the last available calendar and shows a warning. On the dashboard choose
**Settings → NSE holidays** to enter the full official annual equity holiday list, one ISO
date per line; it is stored locally and can be replaced when NSE updates it.
The app cannot guarantee automatic retrieval when NSE refuses the connection.
