"""Pure-logic tests for chart maths and the watchlist store (no GUI needed)."""

import numpy as np
import pytest

pytest.importorskip("PySide6")

from ui import watchlist
from ui.chart import ema, heikin_ashi, moving_average, resample, sma


def test_sma_matches_manual_average():
    out = sma(np.array([1.0, 2, 3, 4, 5]), 3)
    assert np.isnan(out[:2]).all()
    assert out[2:].tolist() == [2.0, 3.0, 4.0]


def test_sma_period_longer_than_data_is_all_nan():
    assert np.isnan(sma(np.array([1.0, 2.0]), 5)).all()


def test_ema_needs_full_period_and_dispatch():
    vals = np.arange(1.0, 11)
    out = moving_average(vals, "EMA", 4)
    assert np.isnan(out[:3]).all() and not np.isnan(out[3])
    assert np.allclose(moving_average(vals, "SMA", 4), sma(vals, 4), equal_nan=True)
    assert np.allclose(out, ema(vals, 4), equal_nan=True)


def test_heikin_ashi_first_bar():
    o, h, l, c = (np.array([10.0, 11]), np.array([12.0, 13]), np.array([9.0, 10]), np.array([11.0, 12]))
    ho, hh, hl, hc = heikin_ashi(o, h, l, c)
    assert ho[0] == 10.5 and hc[0] == 10.5
    assert (hh >= np.maximum(ho, hc)).all() and (hl <= np.minimum(ho, hc)).all()


def test_weekly_and_monthly_resample():
    dates = [f"2026-01-{d:02d}" for d in (5, 6, 7, 8, 9, 12, 13)]   # Mon-Fri, then Mon-Tue
    d = {"dates": dates, "open": list(range(1, 8)), "high": [x + 1 for x in range(1, 8)],
         "low": [x - 1 for x in range(1, 8)], "close": [x + 0.5 for x in range(1, 8)], "volume": [10] * 7}
    w = resample(d, "W")
    assert len(w) == 2
    assert w.iloc[0]["open"] == 1 and w.iloc[0]["close"] == 5.5 and w.iloc[0]["volume"] == 50
    assert len(resample(d, "M")) == 1


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(watchlist, "PATH", tmp_path / "watchlists.json")
    return watchlist.WatchStore()


def test_watchlist_add_remove_toggle(store):
    assert store.add("TCS.NS") is True
    assert store.add("TCS.NS") is False                     # no duplicates
    assert watchlist.symbols(watchlist.DEFAULT_NAME) == ["TCS.NS"]
    assert store.toggle("TCS.NS") is False
    assert watchlist.symbols(watchlist.DEFAULT_NAME) == []


def test_watchlist_lists_rename_delete(store):
    assert store.create("Swing") and store.active() == "Swing"
    assert not store.create("Swing")
    store.add("INFY.NS")
    assert store.rename("Swing", "Breakouts") and watchlist.symbols("Breakouts") == ["INFY.NS"]
    assert store.delete("Breakouts") and store.active() == watchlist.DEFAULT_NAME
    assert not store.delete(watchlist.DEFAULT_NAME)          # last list can't be deleted


@pytest.fixture
def qt_app(monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def _chart_data(symbol):
    dates = ["2026-12-14", "2026-12-15", "2026-12-16"]
    return {"symbol": symbol, "dates": dates, "rs": None,
            **{key: [10, 11, 12] for key in ("open", "high", "low", "close", "volume")}}


def test_crosshair_follows_mouse_beyond_last_candle(qt_app):
    from PySide6.QtCore import QPointF
    from ui.chart import ChartView

    view = ChartView()
    view.resize(700, 600)
    view.set_data(_chart_data("TCS.NS"))
    view.show()
    qt_app.processEvents()
    view._inside = True
    pos = view.price.vb.mapViewToScene(QPointF(4, 11))
    view._mouse_moved((pos,))

    assert view.vline.isVisible()
    assert view.vline.value() == 4
    assert view.hline.isVisible()
    view.close()


def test_right_click_volume_pane_adds_its_symbol_to_watchlist(qt_app, store, monkeypatch):
    from PySide6.QtCore import QPointF, Qt, QTimer
    from PySide6.QtWidgets import QMenu
    from ui.chart import ChartView

    monkeypatch.setattr(watchlist, "store", store)
    view = ChartView()
    view.set_data(_chart_data("TCS.NS"))

    labels = []

    def select_watchlist():
        menu = view.findChildren(QMenu)[0]
        labels.extend(action.text() for action in menu.actions())
        try:
            add = next(action.menu() for action in menu.actions() if action.text() == "Add to watchlist")
            add.actions()[0].trigger()
        finally:
            menu.close()

    class RightClick:
        def button(self):
            return Qt.MouseButton.RightButton

        def screenPos(self):
            return QPointF(0, 0)

        def accept(self):
            pass

    QTimer.singleShot(0, select_watchlist)
    view.vol.vb.mouseClickEvent(RightClick())

    assert "Add to watchlist" in labels
    assert store.contains("TCS.NS")
    view.close()


@pytest.mark.parametrize("sync,expected", [
    (False, ["TCS.NS", "INFY.NS", "TCS.NS"]),
    (True, ["INFY.NS", "INFY.NS", "INFY.NS"]),
])
def test_typing_ticker_in_second_chart_changes_symbols_according_to_sync(
        qt_app, monkeypatch, sync, expected):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit
    from config import user_prefs
    from ui import services, workers
    from ui.chart import ChartPanel

    monkeypatch.setattr(user_prefs, "get", lambda key: 3 if key == "chart_layout" else None)
    monkeypatch.setattr(services, "symbol_catalog", lambda: [("INFY.NS", "Infosys")])
    monkeypatch.setattr(services, "load_chart", _chart_data)
    monkeypatch.setattr(workers, "run_task", lambda fn, on_done, **_: on_done(fn(None)))
    panel = ChartPanel()
    panel.resize(1300, 650)
    panel.show_data(_chart_data("TCS.NS"))
    panel._sync["symbol"] = sync
    panel.show()
    qt_app.processEvents()

    view = panel._views[1]
    QTest.mouseClick(view.glw.viewport(), Qt.MouseButton.LeftButton)
    assert panel.active_view() is view
    QTest.keyClick(view, Qt.Key.Key_I)
    search = next(edit for edit in view.findChildren(QLineEdit) if edit.isVisible())
    QTest.keyClicks(search, "NFY")
    assert search.text().upper() == "INFY"
    QTest.keyClick(search, Qt.Key.Key_Return)
    qt_app.processEvents()

    assert [item._symbol() for item in panel._views] == expected
    panel.close()


def test_opening_a_chart_checks_only_that_symbol():
    from types import SimpleNamespace
    from ui.main_window import MainWindow

    calls = []
    window = SimpleNamespace(_sync_enabled=lambda: True, _syncing=False, _session_synced=False,
                             ensure_fresh=lambda symbols, *_: calls.append(symbols))
    MainWindow._chart_opened(window, "TCS.NS")
    assert calls == [["TCS.NS"]]


def test_live_poll_cadence_observes_exchange_delays_and_session():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from ui.services import live_poll_interval

    def ist(day, hour, minute):
        return datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo("Asia/Kolkata"))

    assert live_poll_interval("TCS.NS", ist(16, 10, 0)) == 60
    assert live_poll_interval("500325.BO", ist(16, 10, 0)) == 300
    assert live_poll_interval("500325.BO", ist(16, 9, 20)) is None
    assert live_poll_interval("TCS.NS", ist(16, 16, 0)) is None
    assert live_poll_interval("TCS.NS", ist(19, 10, 0)) is None
    assert live_poll_interval("TCS.NS", ist(25, 10, 0)) is None


def test_hidden_chart_defers_load_and_refresh_keeps_panes_independent(qt_app, monkeypatch):
    from config import user_prefs
    from ui import services, workers
    from ui.chart import ChartPanel, bus

    calls = []
    monkeypatch.setattr(user_prefs, "get", lambda key: 3 if key == "chart_layout" else None)
    monkeypatch.setattr(services, "load_chart", lambda symbol: (calls.append(symbol), _chart_data(symbol))[1])
    monkeypatch.setattr(workers, "run_task", lambda fn, on_done, **_: on_done(fn(None)))
    panel = ChartPanel()
    panel.request_symbol("TCS.NS")
    assert calls == []
    panel.show()
    qt_app.processEvents()
    assert calls == ["TCS.NS"]

    panel._sync["symbol"] = False
    middle = panel._views[1]
    panel.request_symbol("INFY.NS", target=middle)
    bus.data_changed.emit({"INFY.NS"})
    assert calls == ["TCS.NS", "INFY.NS", "INFY.NS"]
    assert [item._symbol() for item in panel._views] == ["TCS.NS", "INFY.NS", "TCS.NS"]
    panel.close()


def test_live_daily_bar_updates_only_matching_chart_and_preserves_zoom(qt_app, monkeypatch):
    from config import user_prefs
    from ui.chart import ChartPanel, bus

    monkeypatch.setattr(user_prefs, "get", lambda key: 3 if key == "chart_layout" else None)
    panel = ChartPanel()
    panel.show_data(_chart_data("TCS.NS"))
    panel._sync["symbol"] = False
    panel._activate(panel._views[1])
    panel.show_data(_chart_data("INFY.NS"))
    panel.resize(1300, 650)
    panel.show()
    qt_app.processEvents()

    view = panel._views[0]
    view.price.setXRange(-12, 6, padding=0)
    original = view.price.viewRange()[0]
    record = {"symbol": "TCS.NS", "trading_date": "2026-12-16", "open": 12.0,
              "high": 14.0, "low": 12.0, "close": 14.0, "volume": 90}
    bus.live_prices.emit({"TCS.NS": record})

    assert view._daily["dates"] == _chart_data("TCS.NS")["dates"]
    assert view._daily["close"][-1] == 14
    assert view.price.viewRange()[0] == pytest.approx(original)
    assert panel._views[1]._daily["close"][-1] == 12
    panel.close()


def test_live_poll_batches_visible_unique_symbols(qt_app, monkeypatch):
    from datetime import datetime
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from ui import main_window, services
    from ui.chart import ChartPanel

    now = datetime(2026, 12, 16, 10, 0, tzinfo=services.INDIA_TZ)
    monkeypatch.setattr(main_window, "datetime", SimpleNamespace(now=lambda _tz: now))
    monkeypatch.setattr(QApplication, "applicationState", lambda: Qt.ApplicationState.ApplicationActive)
    fetches = []

    def fetch(symbols, day):
        fetches.append((symbols, day))
        return {}

    monkeypatch.setattr(services, "load_live_prices", fetch)
    monkeypatch.setattr(main_window, "run_task", lambda fn, on_done, **_: on_done(fn(None)))
    window = SimpleNamespace(_sync_enabled=lambda: True, _syncing=False, _live_busy=False, _live_last={},
                             _live_session=services.market_history_end(now), _live_done=lambda _: None)
    front, detached, hidden = ChartPanel(), ChartPanel(standalone_tf="D"), ChartPanel()
    try:
        for panel, ticker in [(front, "TCS.NS"), (detached, "TCS.NS"), (hidden, "INFY.NS")]:
            panel.show_data(_chart_data(ticker))
        front.show()
        detached.show()
        qt_app.processEvents()
        main_window.MainWindow._poll_live(window)
        window._live_busy = False
        main_window.MainWindow._poll_live(window)
        assert fetches == [(["TCS.NS"], now.date())]
    finally:
        for panel in (front, detached, hidden):
            panel.close()


def test_chart_symbol_search_arrow_keys_choose_result(qt_app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLineEdit, QListWidget
    from ui import services, workers
    from ui.chart import ChartPanel

    monkeypatch.setattr(services, 'symbol_catalog', lambda: [('INFY.NS', 'Infosys'), ('INDIGO.NS', 'Indigo')])
    monkeypatch.setattr(services, 'load_chart', _chart_data)
    monkeypatch.setattr(workers, 'run_task', lambda fn, on_done, **_: on_done(fn(None)))
    panel = ChartPanel()
    panel.show()
    panel.show_data(_chart_data('TCS.NS'))
    qt_app.processEvents()
    view = panel.active_view()
    QTest.keyClick(view, Qt.Key.Key_I)
    search = next(edit for edit in view.findChildren(QLineEdit) if edit.isVisible())
    results = next(widget for widget in view.findChildren(QListWidget) if widget.isVisible())
    assert results.currentRow() == 0
    QTest.keyClick(search, Qt.Key.Key_Down)
    assert results.currentRow() == 1
    expected = results.currentItem().data(Qt.ItemDataRole.UserRole)[0]
    QTest.keyClick(search, Qt.Key.Key_Return)
    qt_app.processEvents()
    assert view._symbol() == expected
    panel.close()


def test_market_constituents_are_shared_symbols():
    from config.universe_manager import load_symbols
    bank, fin, pharma = (load_symbols(key) for key in ('niftybank', 'niftyfin', 'niftypharma'))
    assert len(bank) == 14 and len(fin) == 20 and len(pharma) == 20
    assert 'HDFCBANK.NS' in bank and 'HDFCBANK.NS' in fin
    assert 'SUNPHARMA.NS' in pharma


def test_independent_symbol_window(qt_app, monkeypatch):
    from ui import services, workers
    from ui.chart import ChartPanel, open_symbol_window
    monkeypatch.setattr(services, 'load_chart', _chart_data)
    monkeypatch.setattr(workers, 'run_task', lambda fn, on_done, **_: on_done(fn(None)))
    panel = ChartPanel()
    panel.show()
    panel.show_data(_chart_data('TCS.NS'))
    window = open_symbol_window('INFY.NS')
    qt_app.processEvents()
    assert window.panel.active_view()._symbol() == 'INFY.NS'
    panel.request_symbol('HDFCBANK.NS')
    assert window.panel.active_view()._symbol() == 'INFY.NS'
    assert window.panel.layout_combo.isVisible()
    window.close()
    panel.close()


def test_sector_additions_preserve_index_membership_and_deduplicate():
    from ui.screens.watchlist import sector_additions
    members = {'Nifty IT': ['TCS.NS', 'INFY.NS'], 'Nifty Pharma': ['SUNPHARMA.NS']}
    records = [
        {'symbol': 'TCS.NS', 'sector': 'Information Technology'},
        {'symbol': 'OTHER.NS', 'sector': 'Information Technology'},
        {'symbol': 'OTHER.NS', 'sector': 'Information Technology'},
        {'symbol': 'HOSPITAL.NS', 'sector': 'Healthcare'},
        {'symbol': 'CHEM.NS', 'sector': 'Chemicals'},
    ]
    extras = sector_additions(members, records)
    assert extras['Nifty IT'] == ['OTHER.NS']
    assert extras['Nifty Pharma'] == ['HOSPITAL.NS']
    assert extras['Sector: Chemicals'] == ['CHEM.NS']
    assert 'Nifty Bank' not in extras


def test_all_total_market_sectors_are_covered():
    from config.universe_manager import load_universe
    from ui.screens.watchlist import MARKET_SECTORS, OTHER_SECTORS
    covered = set(OTHER_SECTORS).union(*MARKET_SECTORS.values())
    assert {record.sector for record in load_universe('niftytotal')} <= covered


def test_nearby_cache_discards_obsolete_and_invalidated_loads(qt_app, monkeypatch):
    from ui import services, workers
    from ui.chart import _NearbyChartCache

    pending = []
    monkeypatch.setattr(services, 'load_chart', _chart_data)
    monkeypatch.setattr(workers, 'run_task', lambda fn, on_done, **_: pending.append((fn, on_done)))
    cache = _NearbyChartCache()
    cache.set_nearby('C.NS', ['D.NS', 'B.NS', 'E.NS', 'A.NS'])
    cache._timer.stop()
    cache._start_next()
    assert len(pending) == 1
    cache.set_nearby('X.NS', ['Y.NS'])
    fn, finish = pending.pop()
    finish(fn(None))
    assert cache.get('D.NS') is None
    cache._timer.stop()
    cache._start_next()
    fn, finish = pending.pop()
    cache.invalidate(None)
    finish(fn(None))
    assert not cache._data and not cache._queue
    cache.deleteLater()


def test_nearby_cache_reuses_chart_and_prunes_old_data(qt_app, monkeypatch):
    from ui import services, workers
    from ui.chart import _NearbyChartCache
    monkeypatch.setattr(services, 'load_chart', _chart_data)
    monkeypatch.setattr(workers, 'run_task', lambda fn, on_done, **_: on_done(fn(None)))
    cache = _NearbyChartCache()
    cache.set_nearby('C.NS', ['D.NS', 'B.NS', 'E.NS', 'A.NS'])
    for _ in range(4):
        cache._timer.stop()
        cache._start_next()
    assert cache.get('D.NS')['symbol'] == 'D.NS'
    assert len(cache._data) == 4
    cache.set_nearby('D.NS', ['C.NS', 'E.NS', 'F.NS'])
    assert set(cache._data) == {'D.NS', 'E.NS'}
    cache.clear()
    assert not cache._data
    cache.deleteLater()


def test_chart_session_restores_independent_panes(qt_app, monkeypatch):
    from config import user_prefs
    from ui import services, workers
    from ui.chart import ChartPanel
    monkeypatch.setattr(user_prefs, 'get', lambda _key: None)
    monkeypatch.setattr(user_prefs, 'set', lambda *_args: None)
    monkeypatch.setattr(services, 'load_chart', _chart_data)
    monkeypatch.setattr(workers, 'run_task', lambda fn, on_done, **_: on_done(fn(None)))
    original = ChartPanel()
    original.layout_combo.setCurrentIndex(3)
    original._sync_acts['symbol'].setChecked(False)
    original.request_symbol('TCS.NS', target=original._pool[0])
    original.request_symbol('INFY.NS', target=original._pool[1])
    original._activate(original._pool[1])
    state = original.session_state()
    restored = ChartPanel()
    restored.restore_session(state)
    restored.show()
    qt_app.processEvents()
    assert restored.layout_combo.currentIndex() == 3
    assert restored._sync['symbol'] is False
    assert restored.active_view() is restored._pool[1]
    assert [restored._wanted[v][0] for v in restored._pool[:2]] == ['TCS.NS', 'INFY.NS']
    original.close()
    restored.close()
