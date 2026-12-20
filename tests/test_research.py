from datetime import date
import json

from data import research, research_holidays


def test_history_and_schedules_survive_changes(tmp_path):
    path = tmp_path / 'research.db'
    key = research.save_activity('IPO watchlist', 'trading', effective=date(2026, 3, 2), path=path)
    research.save_check(key, date(2026, 3, 2), 'done', 'Two candidates', path=path)
    research.save_activity('IPO review', 'weekends', activity_id=key, effective=date(2026, 3, 4), path=path)
    events = research.read_events(path)
    assert research.day_rows(events, date(2026, 3, 2))[0][1]['status'] == 'done'
    assert research.day_rows(events, date(2026, 3, 3)) == []  # Holi
    assert research.day_rows(events, date(2026, 3, 4)) == []
    assert research.day_rows(events, date(2026, 3, 7))[0][0]['name'] == 'IPO review'


def test_skipped_days_excluded_and_correction(tmp_path):
    path = tmp_path / 'research.db'
    key = research.save_activity('Review', 'daily', effective=date(2026, 3, 1), path=path)
    research.save_check(key, date(2026, 3, 1), 'done', path=path)
    research.save_check(key, date(2026, 3, 2), 'done', path=path)
    research.save_check(key, date(2026, 3, 2), 'skipped', path=path)
    done, total, _, _ = research.summary(research.read_events(path), date(2026, 3, 2), 2)
    assert (done, total) == (1, 1)


def test_holiday_refresh_preserves_prior_year_and_rejects_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(research_holidays, 'CACHE', tmp_path / 'holidays.json')
    research_holidays.cached.cache_clear()
    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {'CM': [{'tradingDate': f'{n:02d}-Jan-2027'} for n in range(1, 7)]}
    class Session:
        headers = {}
        def get(self, *args, **kwargs): return Response()
    monkeypatch.setattr(research_holidays.requests, 'Session', Session)
    assert research_holidays.refresh() == [2027]
    assert research_holidays.known(2027)
    assert not research_holidays.is_session(date(2027, 1, 4))
    assert research_holidays.known(2026)
    research_holidays.cached.cache_clear()


def test_sync_merges_and_retry_does_not_duplicate(tmp_path):
    class Call:
        def __init__(self, fn): self.fn = fn
        def execute(self): return self.fn()
    class API:
        def __init__(self): self.rows = []; self.fail_after_append = True
        def values(self): return self
        def get(self, **kwargs): return Call(lambda: {'values': self.rows[:]})
        def append(self, **kwargs):
            def execute():
                self.rows.extend(kwargs['body']['values'])
                if self.fail_after_append:
                    self.fail_after_append = False
                    raise OSError('connection lost after server accepted write')
                return {}
            return Call(execute)
    api = API()
    one, two = tmp_path / 'one.db', tmp_path / 'two.db'
    key = research.save_activity('IPO', 'daily', effective=date(2026, 1, 1), path=one)
    import pytest
    with pytest.raises(OSError): research.sync_sheet('id', 'key', one, api)
    research.sync_sheet('id', 'key', one, api)
    assert len(api.rows) == 1
    research.sync_sheet('id', 'key', two, api)
    research.save_check(key, date(2026, 1, 2), 'done', path=two)
    research.sync_sheet('id', 'key', two, api)
    research.sync_sheet('id', 'key', one, api)
    assert research.day_rows(research.read_events(one), date(2026, 1, 2))[0][1]['status'] == 'done'
    assert len(api.rows) == 2


def test_manual_holiday_list_validates_and_preserves_cached_years(tmp_path, monkeypatch):
    monkeypatch.setattr(research_holidays, 'CACHE', tmp_path / 'holidays.json')
    research_holidays.cached.cache_clear()
    import pytest
    with pytest.raises(ValueError):
        research_holidays.import_dates(2027, ['2026-01-26'])
    assert research_holidays.import_dates(2027, [f'2027-01-{day:02d}' for day in range(1, 7)]) == 6
    assert research_holidays.known(2027)
    assert not research_holidays.is_session(date(2027, 1, 4))
    research_holidays.cached.cache_clear()
