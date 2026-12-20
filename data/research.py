"""Offline-first research checklist, stored as immutable syncable events."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from config.settings import DATABASE_DIR
from data.research_holidays import is_session as is_trading_session

DB_PATH = DATABASE_DIR / 'research.db'


def connect(path: Path = DB_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, created TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, synced INTEGER NOT NULL DEFAULT 0)')
    db.commit()
    return db


def add_event(kind, payload, path=DB_PATH):
    event = (uuid.uuid4().hex, datetime.now(timezone.utc).isoformat(timespec='microseconds'), kind, json.dumps(payload, ensure_ascii=False))
    with connect(path) as db:
        db.execute('INSERT INTO events(id,created,kind,payload) VALUES(?,?,?,?)', event)
    return event[0]


def read_events(path=DB_PATH):
    with connect(path) as db:
        return [(i, t, k, json.loads(p)) for i, t, k, p in db.execute('SELECT id,created,kind,payload FROM events ORDER BY created,id')]


def save_activity(name, schedule, days=None, activity_id=None, active=True, effective=None, path=DB_PATH):
    name = name.strip()
    if not name:
        raise ValueError('Enter an activity name.')
    if schedule not in ('trading', 'daily', 'weekdays', 'weekends', 'custom'):
        raise ValueError('Invalid schedule.')
    if schedule == 'custom' and not days:
        raise ValueError('Select at least one day.')
    activity_id = activity_id or uuid.uuid4().hex
    add_event('activity', {'activity_id': activity_id, 'name': name, 'schedule': schedule, 'days': days or [], 'active': active, 'effective': (effective or date.today()).isoformat()}, path)
    return activity_id


def save_check(activity_id, day, status, note='', path=DB_PATH):
    if status not in ('done', 'pending', 'skipped'):
        raise ValueError('Invalid status')
    add_event('check', {'activity_id': activity_id, 'date': day.isoformat(), 'status': status, 'note': note}, path)


def state(events, day):
    """Resolve activity versions as of day and the latest check per item."""
    activities, checks = {}, {}
    for _, _, kind, payload in events:
        if kind == 'activity' and payload['effective'] <= day.isoformat():
            key = payload['activity_id']
            old = activities.get(key)
            if old is None or payload['effective'] >= old['effective']:
                activities[key] = payload
        elif kind == 'check' and payload['date'] == day.isoformat():
            checks[payload['activity_id']] = payload
    return activities, checks


def due(activity, day):
    if not activity['active']:
        return False
    schedule = activity['schedule']
    return (is_trading_session(day) if schedule == 'trading' else
            True if schedule == 'daily' else
            day.weekday() < 5 if schedule == 'weekdays' else
            day.weekday() >= 5 if schedule == 'weekends' else
            day.weekday() in activity.get('days', []))


def day_rows(events, day):
    activities, checks = state(events, day)
    return [(a, checks.get(key, {'status': 'pending', 'note': ''})) for key, a in activities.items() if due(a, day)]


def summary(events, today, days=30):
    completed = total = 0
    calendar = []
    per_activity = {}
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        rows = day_rows(events, day)
        eligible = [(a, c) for a, c in rows if c['status'] != 'skipped']
        done = sum(c['status'] == 'done' for _, c in eligible)
        calendar.append((day, done, len(eligible)))
        completed += done
        total += len(eligible)
        for a, c in eligible:
            counts = per_activity.setdefault(a['activity_id'], [a['name'], 0, 0])
            counts[0] = a['name']
            counts[1] += c['status'] == 'done'
            counts[2] += 1
    return completed, total, calendar, list(per_activity.values())


def sync_sheet(spreadsheet_id, credentials_path, path=DB_PATH, api=None):
    """Merge an append-only event log. Retrying an uncertain append is idempotent."""
    if api is None:
        try:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError('Install Google dependencies: pip install -r requirements.txt') from exc
        credentials = service_account.Credentials.from_service_account_file(credentials_path, scopes=['https://www.googleapis.com/auth/spreadsheets'])
        api = build('sheets', 'v4', credentials=credentials, cache_discovery=False).spreadsheets()
    # The first sheet is dedicated to the event log; A:D must not be edited manually.
    result = api.values().get(spreadsheetId=spreadsheet_id, range="A:D").execute()
    rows = result.get('values', [])
    remote = {}
    for row in rows:
        if len(row) != 4:
            raise ValueError('The sheet contains invalid rows. Use an empty dedicated sheet.')
        json.loads(row[3])
        remote[row[0]] = row
    with connect(path) as db:
        for row in remote.values():
            db.execute('INSERT OR IGNORE INTO events(id,created,kind,payload,synced) VALUES(?,?,?,?,1)', row)
        local = list(db.execute('SELECT id,created,kind,payload FROM events'))
        missing = [list(row) for row in local if row[0] not in remote]
        if missing:
            api.values().append(spreadsheetId=spreadsheet_id, range='A:D', valueInputOption='RAW', insertDataOption='INSERT_ROWS', body={'values': missing}).execute()
        db.executemany('UPDATE events SET synced=1 WHERE id=?', [(row[0],) for row in local])
    return len(missing)


def streak(events, reference):
    """Count completed scheduled days, allowing today to still be in progress."""
    count = 0
    day = reference
    activity_dates = [date.fromisoformat(p['effective']) for _, _, kind, p in events if kind == 'activity']
    if not activity_dates:
        return 0
    first = min(activity_dates)
    while day >= first:
        rows = day_rows(events, day)
        eligible = [check for _, check in rows if check['status'] != 'skipped']
        if eligible:
            if all(check['status'] == 'done' for check in eligible):
                count += 1
            elif day != reference:
                break
        day -= timedelta(days=1)
    return count
