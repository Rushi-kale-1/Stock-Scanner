"""Cached NSE capital-market holiday lists for the research tracker."""
from datetime import date, datetime, timezone
from functools import lru_cache
import json

import requests
from config.settings import DATABASE_DIR
from data.calendar import _YEAR_SPECIFIC_HOLIDAYS

CACHE = DATABASE_DIR / 'research_holidays.json'
URL = 'https://www.nseindia.com/api/holiday-master?type=trading'


@lru_cache(maxsize=1)
def cached():
    try:
        return json.loads(CACHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def known(year):
    return str(year) in cached() or year == 2026


def is_session(day):
    if day.weekday() >= 5:
        return False
    entry = cached().get(str(day.year))
    if entry:
        return day.isoformat() not in entry['holidays']
    if day.year == 2026:
        return (day.month, day.day) not in _YEAR_SPECIFIC_HOLIDAYS[2026]
    # Provisional only; the UI warns that this year is not verified.
    return True


def refresh():
    session = requests.Session()
    session.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; ResearchTracker/1.0)', 'Accept': 'application/json,text/html,*/*', 'Referer': 'https://www.nseindia.com/'})
    # Some networks block the homepage but allow the API. Try it either way.
    try:
        session.get('https://www.nseindia.com/', timeout=12)
    except requests.RequestException:
        pass
    response = session.get(URL, timeout=12)
    response.raise_for_status()
    entries = response.json().get('CM')
    if not isinstance(entries, list):
        raise ValueError('NSE did not return capital-market holidays.')
    by_year = {}
    for entry in entries:
        raw = entry['tradingDate']
        try:
            d = datetime.strptime(raw, '%d-%b-%Y').date()
        except ValueError:
            d = datetime.strptime(raw, '%d-%B-%Y').date()
        by_year.setdefault(d.year, set()).add(d.isoformat())
    # Reject incomplete responses, and never replace a year with a short partial list.
    valid = {year: sorted(dates) for year, dates in by_year.items() if len(dates) >= 5}
    if not valid:
        raise ValueError('NSE returned an incomplete holiday list.')
    saved = dict(cached())
    for year, dates in valid.items():
        saved[str(year)] = {'holidays': dates, 'refreshed': datetime.now(timezone.utc).isoformat(), 'source': URL}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix('.tmp')
    tmp.write_text(json.dumps(saved, indent=2), encoding='utf-8')
    tmp.replace(CACHE)
    cached.cache_clear()
    return sorted(valid)


def import_dates(year, values):
    """Save dates copied from an official NSE annual holiday list."""
    dates = set()
    for value in values:
        value = value.strip()
        if not value:
            continue
        parsed = date.fromisoformat(value)
        if parsed.year != year:
            raise ValueError('All dates must be in the selected year.')
        dates.add(parsed.isoformat())
    if len(dates) < 5:
        raise ValueError('Enter at least five holiday dates from the full annual list.')
    saved = dict(cached())
    saved[str(year)] = {'holidays': sorted(dates), 'refreshed': datetime.now(timezone.utc).isoformat(), 'source': 'manually imported NSE list'}
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE.with_suffix('.tmp')
    tmp.write_text(json.dumps(saved, indent=2), encoding='utf-8')
    tmp.replace(CACHE)
    cached.cache_clear()
    return len(dates)
