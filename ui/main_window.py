"""Main window: sidebar navigation + stacked screens + status bar."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QStackedWidget, QWidget,
)

from ui import theme
from ui.screens.dashboard import DashboardScreen
from ui.screens.database import DatabaseScreen
from ui.screens.data import DataScreen
from ui.screens.history import HistoryScreen
from ui.screens.results import ResultsScreen
from ui.screens.scan import ScanScreen
from ui.screens.universes import UniversesScreen
from ui.screens.settings import SettingsScreen
from ui.services import data_age_days, load_overview
from ui.workers import run_task

NAV = ["Dashboard", "Scan", "Results", "History", "Data", "Universes", "Database", "Settings"]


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
        self.scan = ScanScreen(self.flash)
        self.results = ResultsScreen(self.flash)
        self.history = HistoryScreen(self.flash)
        self.data = DataScreen(self.flash, self.refresh)
        self.universes = UniversesScreen(self.flash, self._universes_changed)
        screens = {
            "Dashboard": self.dashboard, "Scan": self.scan, "Results": self.results,
            "History": self.history, "Data": self.data, "Universes": self.universes,
            "Database": self.database, "Settings": self.settings,
        }
        self.scan.finished.connect(self._show_run)
        self.scan.finished_many.connect(lambda _r: (self.refresh(), self._go("History")))
        self.history.open_run.connect(self._show_run)
        self.history.changed.connect(self.refresh)
        self.results.deleted.connect(self.refresh)
        for name in NAV:
            self.stack.addWidget(screens[name])
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        self.dashboard.open_scan.connect(self._open_scan)
        self.sidebar.currentRowChanged.connect(self._on_nav)

        # Status bar
        self.status_data = QLabel("Loading data status…")
        self.status_msg = QLabel("")
        sb = self.statusBar()
        sb.addWidget(self.status_data)
        sb.addPermanentWidget(self.status_msg)

        # Cmd+1..8 jump between screens; Cmd+Shift+R refreshes
        for i, name in enumerate(NAV):
            act = QAction(name, self)
            act.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))   # Ctrl == Cmd on macOS
            act.triggered.connect(lambda _=False, i=i: self.sidebar.setCurrentRow(i))
            self.addAction(act)
        refresh = QAction("Refresh", self)
        refresh.setShortcut(QKeySequence("Ctrl+Shift+R"))
        refresh.triggered.connect(self.refresh)
        self.addAction(refresh)

        self.refresh()

    # ------------------------------------------------------------------
    def _go(self, name: str) -> None:
        self.sidebar.setCurrentRow(NAV.index(name))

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

    def _on_error(self, err: str) -> None:
        self.status_msg.setText("Could not load data")
        self.status_data.setText(err.splitlines()[0])

    def flash(self, msg: str) -> None:
        self.status_msg.setText(msg)
