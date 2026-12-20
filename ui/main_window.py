"""Main window: sidebar navigation + stacked screens + status bar."""

from __future__ import annotations

import os
from datetime import datetime
from time import monotonic

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QProgressBar, QStackedWidget, QWidget,
)

from config import user_prefs
from ui import services, theme
from ui.chart import ChartPanel, DetachedChartWindow, bus as chart_bus
from ui.popout import ScreenSlot, ScreenWindow
from ui.screens.dashboard import DashboardScreen
from ui.screens.data import DataScreen
from ui.screens.database import DatabaseScreen
from ui.screens.history import HistoryScreen
from ui.screens.logs import LogsScreen
from ui.screens.results import ResultsScreen
from ui.screens.scan import ScanScreen
from ui.screens.settings import SettingsScreen
from ui.screens.universes import UniversesScreen
from ui.screens.watchlist import WatchlistScreen
from ui.services import data_age_days, load_overview
from ui.workers import run_task

NAV = ["Dashboard", "Watchlist", "Scan", "Results", "History", "Data", "Universes", "Database", "Logs", "Settings"]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Indian Stock Screener")
        self.resize(1280, 800)

        root = QWidget()
        root.setObjectName("root")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(190)
        for name in NAV:
            self.sidebar.addItem(QListWidgetItem(name))
        lay.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.dashboard = DashboardScreen()
        self.database = DatabaseScreen()
        self.settings = SettingsScreen(self.flash)
        self.logs = LogsScreen()
        self.scan = ScanScreen(self.flash, self.ensure_fresh)
        self.watch = WatchlistScreen(self.flash)
        self.results = ResultsScreen(self.flash)
        self.history = HistoryScreen(self.flash)
        self.data = DataScreen(self.flash, self._manual_update_done)
        self.universes = UniversesScreen(self.flash, self._universes_changed)
        screens = {
            "Dashboard": self.dashboard, "Watchlist": self.watch, "Scan": self.scan, "Results": self.results,
            "History": self.history, "Data": self.data, "Universes": self.universes,
            "Database": self.database, "Logs": self.logs, "Settings": self.settings,
        }
        self.scan.finished.connect(self._show_run)
        self.scan.finished_many.connect(lambda _r: (self.refresh(), self._go("History")))
        self.history.open_run.connect(self._show_run)
        self.history.changed.connect(self.refresh)
        self.results.deleted.connect(self.refresh)
        self._slots: dict[str, ScreenSlot] = {}
        self._windows: dict[str, ScreenWindow] = {}
        self._popped: set[str] = set()
        for name in NAV:
            slot = ScreenSlot(name, screens[name])
            slot.pop_out_requested.connect(self.pop_out)
            slot.pop_in_requested.connect(self.pop_in)
            self._slots[name] = slot
            self.stack.addWidget(slot)
        self.sidebar.currentRowChanged.connect(self._row_changed)
        self.sidebar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sidebar.customContextMenuRequested.connect(self._sidebar_menu)
        self.sidebar.setCurrentRow(0)
        self.dashboard.open_scan.connect(self._open_scan)
        self.sidebar.currentRowChanged.connect(self._on_nav)

        # Status bar
        self.status_data = QLabel("Loading data status…")
        self.status_msg = QLabel("")
        sb = self.statusBar()
        sb.addWidget(self.status_data)
        self.sync_bar = QProgressBar()
        self.sync_bar.setFixedWidth(160)
        self.sync_bar.setFixedHeight(10)
        self.sync_bar.setTextVisible(False)
        self.sync_bar.setStyleSheet("QProgressBar{background:#1F232C;border:none;border-radius:5px}"
                                    "QProgressBar::chunk{background:#2962FF;border-radius:5px}")
        self.sync_bar.hide()
        self.sync_label = QLabel("")
        sb.addWidget(self.sync_label)
        sb.addWidget(self.sync_bar)
        self._syncing = False
        self._waiters: list = []
        self._live_busy = False
        self._live_last: dict[str, float] = {}
        self._live_session = services.market_history_end()
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(5000)  # check visibility and due times without hitting Yahoo
        self._live_timer.timeout.connect(self._poll_live)
        self._live_timer.start()
        chart_bus.opened.connect(self._chart_opened)
        sb.addPermanentWidget(self.status_msg)

        # Cmd+1..8 jump between screens; Cmd+Shift+R refreshes
        for i, name in enumerate(NAV):
            act = QAction(name, self)
            act.setShortcut(QKeySequence(f"Ctrl+{i + 1}" if i < 9 else "Ctrl+0"))   # Ctrl == Cmd on macOS
            act.triggered.connect(lambda _=False, n=name: self._go(n))
            self.addAction(act)
        toggle = QAction("Pop out / in", self)
        toggle.setShortcut(QKeySequence("Ctrl+Shift+O"))
        toggle.triggered.connect(lambda: self.toggle_pop(NAV[self.stack.currentIndex()]))
        self.addAction(toggle)
        refresh = QAction("Refresh", self)
        refresh.setShortcut(QKeySequence("Ctrl+Shift+R"))
        refresh.triggered.connect(self.refresh)
        self.addAction(refresh)

        self._restore_state()
        self.refresh()

    # ---- remember window + last screen ------------------------------------------------
    def _restore_state(self) -> None:
        try:
            st = user_prefs.get("window_state") or {}
            if st.get("geometry"):
                self.restoreGeometry(QByteArray.fromBase64(st["geometry"].encode()))
            if st.get("screen") in NAV:
                self.sidebar.setCurrentRow(NAV.index(st["screen"]))
            self.watch.restore_session(st.get("watchlist", {}))
            run_id = st.get("results_run")
            if isinstance(run_id, str) and run_id:
                try:
                    self.results.show_run(services.load_stored_run(run_id))
                except Exception:
                    pass  # a deleted scan should not prevent startup
            self.results.chart._debounce.stop()
            self.results.chart._pending = None
            self.results.chart.panel.restore_session(st.get("results_chart", {}))
            QTimer.singleShot(0, lambda st=st: self._restore_windows(st))
        except Exception:
            pass  # a bad saved state must never block startup

    def _restore_windows(self, st: dict) -> None:
        for name, geometry in st.get("popped_screens", {}).items():
            if name in NAV and isinstance(geometry, str):
                self.pop_out(name)
                self._windows[name].restoreGeometry(QByteArray.fromBase64(geometry.encode()))
        for name, host in (("watchlist", self.watch.chart), ("results", self.results.chart)):
            geometry = st.get("popped_charts", {}).get(name)
            if isinstance(geometry, str):
                host.pop_out()
                host._win.restoreGeometry(QByteArray.fromBase64(geometry.encode()))
        for item in st.get("detached_charts", []):
            if not isinstance(item, dict):
                continue
            win = DetachedChartWindow()
            win.panel.restore_session(item.get("chart", {}))
            geometry = item.get("geometry")
            if isinstance(geometry, str):
                win.restoreGeometry(QByteArray.fromBase64(geometry.encode()))
            win.show()

    def closeEvent(self, ev) -> None:
        try:
            def geometry(window):
                return bytes(window.saveGeometry().toBase64()).decode()
            for host in (self.watch.chart, self.results.chart):
                if host._pending:
                    host._debounce.stop()
                    host._load()
            state = {
                "geometry": geometry(self), "screen": NAV[self.stack.currentIndex()],
                "watchlist": self.watch.session_state(),
                "results_run": (self.results.run or {}).get("execution_id"),
                "results_chart": self.results.chart.panel.session_state(),
                "popped_screens": {name: geometry(self._windows[name]) for name in self._popped},
                "popped_charts": {name: geometry(host._win) for name, host in
                                  (("watchlist", self.watch.chart), ("results", self.results.chart))
                                  if host._win_open},
                "detached_charts": [{"geometry": geometry(win), "chart": win.panel.session_state()}
                                    for win in DetachedChartWindow._open if win.isVisible()],
            }
            user_prefs.set("window_state", state)
        except Exception:
            pass
        for w in QApplication.topLevelWidgets():
            if w is not self and w.isVisible():
                w.close()
        super().closeEvent(ev)

    # ------------------------------------------------------------------
    def _go(self, name: str) -> None:
        if name == "History":
            self.history.reload()
        if name in self._popped:                  # already in its own window: bring that forward
            win = self._windows[name]
            win.show()
            win.raise_()
            win.activateWindow()
            return
        self.sidebar.setCurrentRow(NAV.index(name))

    def _row_changed(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        name = NAV[row]
        if name in self._popped:
            self._windows[name].raise_()

    # ---- pop out / pop in -------------------------------------------------------------
    def toggle_pop(self, name: str) -> None:
        (self.pop_in if name in self._popped else self.pop_out)(name)

    def pop_out(self, name: str) -> None:
        if name in self._popped:
            self._windows[name].raise_()
            return
        slot = self._slots[name]
        win = self._windows.get(name)
        if win is None:                           # created once, then reused
            win = self._windows[name] = ScreenWindow(name)
            win.closed.connect(self.pop_in)
        win.adopt(slot.detach())
        self._popped.add(name)
        self._relabel(name)
        win.show()
        win.raise_()

    def pop_in(self, name: str) -> None:
        if name not in self._popped:
            return
        win = self._windows[name]
        self._popped.discard(name)
        win.release(self._slots[name].screen)
        self._slots[name].attach(self._slots[name].screen)
        win.hide()
        self._relabel(name)

    def _relabel(self, name: str) -> None:
        self.sidebar.item(NAV.index(name)).setText(f"{name}   ⧉" if name in self._popped else name)

    def _sidebar_menu(self, pos) -> None:
        item = self.sidebar.itemAt(pos)
        if item is None:
            return
        name = NAV[self.sidebar.row(item)]
        menu = QMenu(self)
        menu.addAction("Pop in" if name in self._popped else "Pop out", lambda: self.toggle_pop(name))
        menu.exec(self.sidebar.viewport().mapToGlobal(pos))

    def _on_nav(self, row: int) -> None:
        if NAV[row] == "History":
            self.history.reload()

    def _open_scan(self, scanner_id: str) -> None:
        self.scan.select_scanner(scanner_id)
        self._go("Scan")

    def _show_run(self, run: dict) -> None:
        self.results.show_run(run)
        self._go("Results")
        self.refresh()

    def _universes_changed(self) -> None:
        self.scan.reload()
        self.data.reload()

    def refresh(self) -> None:
        self.status_msg.setText("Refreshing…")
        run_task(load_overview, on_done=self._on_overview, on_error=self._on_error)

    def _on_overview(self, data: dict) -> None:
        self.dashboard.update_overview(data)
        self.database.update_overview(data)
        s = data["stats"]
        latest = s.get("latest_date")
        age = data_age_days(latest)
        warn = age is not None and age > 4
        color = theme.WARN if warn else theme.UP
        text = (f"<span style='color:{color}'>●</span> Data up to {str(latest)[:10]}"
                f" · {s['total_stocks']:,} symbols") if latest else "No price data yet"
        self.status_data.setText(text)
        self.flash("Ready")
        self.watch.reload()

    # ---- on-demand sync: before scans and when a chart opens (never at launch) -------
    @staticmethod
    def _sync_enabled() -> bool:
        return not os.environ.get("STOCK_SCREENER_NO_SYNC") and bool(user_prefs.get("auto_sync"))

    def _lookback(self) -> str:
        return user_prefs.get("sync_lookback") or "1y"

    def ensure_fresh(self, symbols: list[str], label: str, then) -> None:
        """Sync any stale symbols among `symbols`, then call `then()` (also if the sync fails)."""
        if not self._sync_enabled():
            then()
            return
        if self._syncing:                     # wait for the running sync, then re-check
            self._waiters.append(lambda: self.ensure_fresh(symbols, label, then))
            return

        def decide(stale: list[str]) -> None:
            if self._syncing:
                self._waiters.append(lambda: self.ensure_fresh(symbols, label, then))
                return
            if not stale:
                then()
                return
            lb = self._lookback()
            self._start_sync(f"{label} ({len(stale)} stale)", lambda p: services.sync_symbols(stale, lb, p),
                             then=then, then_on_fail=True)
        run_task(lambda _p: services.stale_symbols(symbols), on_done=decide,
                 on_error=lambda _e: then())

    def _chart_opened(self, symbol: str) -> None:
        self.ensure_fresh([symbol], f"Updating {theme.display_symbol(symbol)}", lambda: None)

    def _poll_live(self) -> None:
        if (not self._sync_enabled() or self._live_busy or self._syncing
                or QApplication.applicationState() != Qt.ApplicationState.ApplicationActive):
            return
        symbols = {symbol for panel in QApplication.allWidgets() if isinstance(panel, ChartPanel)
                   for symbol in panel.visible_symbols()}
        if not symbols:
            return

        now = datetime.now(services.INDIA_TZ)
        completed = services.market_history_end(now)
        if completed != self._live_session:
            self._live_session = completed
            self._live_last.clear()
            self.ensure_fresh(sorted(symbols), "Updating completed session", lambda: None)
            return

        started = monotonic()
        due = []
        for symbol in sorted(symbols):
            interval = services.live_poll_interval(symbol, now)
            if interval is not None and started - self._live_last.get(symbol, -interval) >= interval:
                due.append(symbol)
        if not due:
            return
        self._live_last.update(dict.fromkeys(due, started))
        self._live_busy = True
        run_task(lambda _p: services.load_live_prices(due, now.date()),
                 on_done=self._live_done, on_error=lambda _e: self._live_done({}))

    def _live_done(self, prices: dict) -> None:
        self._live_busy = False
        if prices:
            chart_bus.live_prices.emit(prices)

    def _manual_update_done(self) -> None:
        self.refresh()
        chart_bus.data_changed.emit(None)

    def _start_sync(self, label: str, fn, then=None, then_on_fail: bool = False) -> None:
        if self._syncing:
            if then:
                self._waiters.append(then)
            return
        self._then = then
        self._then_on_fail = then_on_fail
        self._syncing = True
        self.data.set_external_busy(True)
        self.sync_label.setText(label + "…")
        self.sync_bar.setRange(0, 0)
        self.sync_bar.show()
        run_task(fn, on_done=self._sync_done, on_error=self._sync_failed, on_progress=self._sync_progress)

    def _sync_progress(self, cur: int, total: int, sym: str) -> None:
        self.sync_bar.setRange(0, max(total, 1))
        self.sync_bar.setValue(cur)
        self.sync_label.setText(f"Syncing prices {cur}/{total}  {sym.removesuffix('.NS')}")

    def _sync_done(self, r: dict) -> None:
        self._end_sync()
        self.flash(f"Sync done: {r['successful']} ok, {r['failed']} failed, {r['inserted']:,} new rows")
        self.refresh()
        chart_bus.data_changed.emit(r["symbols"])
        then, self._then = getattr(self, "_then", None), None
        if then:
            then()
        self._run_waiters()

    def _sync_failed(self, err: str) -> None:
        self._end_sync()
        self.flash("Sync failed: " + err.splitlines()[0])
        then, self._then = getattr(self, "_then", None), None
        if then and getattr(self, "_then_on_fail", False):
            then()
        self._run_waiters()

    def _run_waiters(self) -> None:
        waiters, self._waiters = self._waiters, []
        for w in waiters:
            w()

    def _end_sync(self) -> None:
        self._syncing = False
        self.data.set_external_busy(False)
        self.sync_bar.hide()
        self.sync_label.setText("")

    def _on_error(self, err: str) -> None:
        self.status_msg.setText("Could not load data")
        self.status_data.setText(err.splitlines()[0])

    def flash(self, msg: str) -> None:
        self.status_msg.setText(msg)
