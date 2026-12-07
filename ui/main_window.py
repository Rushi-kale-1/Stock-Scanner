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
from ui.screens.placeholder import PlaceholderScreen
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
        soon = {
            "Scan": "Pick a scanner, universe and date, then run it. Coming next.",
            "Results": "Sortable results table with a candlestick chart. Coming next.",
            "History": "Reopen past runs instantly. Coming next.",
            "Data": "Update prices with a live progress bar. Coming next.",
            "Universes": "Edit your custom stock list. Coming next.",
        }
        screens = {
            "Dashboard": self.dashboard, "Database": self.database, "Settings": self.settings,
            **{k: PlaceholderScreen(k, v) for k, v in soon.items()},
        }
        for name in NAV:
            self.stack.addWidget(screens[name])
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        self.dashboard.open_scan.connect(lambda _id: self.sidebar.setCurrentRow(NAV.index("Scan")))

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
