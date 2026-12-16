"""Update prices with a live progress bar."""

from __future__ import annotations

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QComboBox, QDateEdit, QFormLayout, QHBoxLayout, QLabel, QListWidget,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from config import user_prefs
from ui import services
from ui.widgets import date_edit
from ui.workers import run_task

LOOKBACKS = [("Last 5 years", "5y"), ("Last 3 years", "3y"), ("Last 2 years", "2y"),
             ("Last 1 year", "1y"), ("Last 6 months", "6m"), ("Last 3 months", "3m"),
             ("Last 30 days", "30d"), ("Last 15 days", "15d"), ("All available history", "max"), ("Custom range", "custom")]


class DataScreen(QWidget):
    def __init__(self, on_status, on_updated):
        super().__init__()
        self._status, self._on_updated = on_status, on_updated
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        t = QLabel("Update prices")
        t.setObjectName("pageTitle")
        root.addWidget(t)
        hint = QLabel("Downloads missing daily prices from Yahoo Finance into the local database. Only gaps are fetched.")
        hint.setObjectName("dim")
        root.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(12)
        self.universe = QComboBox()
        self.lookback = QComboBox()
        for label, key in LOOKBACKS:
            self.lookback.addItem(label, key)
        self.start = date_edit(QDate.currentDate().addYears(-1))
        self.end = date_edit(QDate.currentDate())
        self.range_row = QWidget()
        rl = QHBoxLayout(self.range_row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.start)
        rl.addWidget(QLabel("to"))
        rl.addWidget(self.end)
        form.addRow("Stock universe", self.universe)
        form.addRow("Period", self.lookback)
        form.addRow("Date range", self.range_row)
        self.form = form
        root.addLayout(form)
        self.lookback.currentIndexChanged.connect(self._toggle_range)

        self.btn = QPushButton("Update data")
        self.btn.setObjectName("primary")
        self.btn.setFixedWidth(160)
        self.btn.clicked.connect(self._start)
        root.addWidget(self.btn)

        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setStyleSheet("QProgressBar{background:#1F232C;border:none;border-radius:6px;height:14px;text-align:center}"
                               "QProgressBar::chunk{background:#2962FF;border-radius:6px}")
        self.bar.hide()
        root.addWidget(self.bar)
        self.label = QLabel("")
        self.label.setObjectName("dim")
        root.addWidget(self.label)
        self.log = QListWidget()
        root.addWidget(self.log, 1)
        self.reload()

    def _hint_max(self) -> None:
        if self.lookback.currentData() == "max":
            self.label.setText("Fetches each stock from its first listed day. The first run takes a while.")

    def reload(self) -> None:
        cur = self.universe.currentData()
        self.universe.clear()
        for label, key in services.universe_choices():
            self.universe.addItem(label, key)
        want = cur or user_prefs.get("last_universe") or user_prefs.get("default_universe")
        i = self.universe.findData(want)
        self.universe.setCurrentIndex(max(i, 0))
        i = self.lookback.findData(user_prefs.get("default_lookback"))
        if i >= 0 and self.lookback.currentIndex() == 0:
            self.lookback.setCurrentIndex(i)
        self._toggle_range()

    def set_external_busy(self, busy: bool) -> None:
        """Disable manual updates while the background sync is writing to the database."""
        self._ext_busy = busy
        self.btn.setEnabled(not busy)
        self.label.setText("Background sync in progress…" if busy else "")

    def _toggle_range(self) -> None:
        self.form.setRowVisible(self.range_row, self.lookback.currentData() == "custom")
        self._hint_max()

    def _start(self) -> None:
        key, lb = self.universe.currentData(), self.lookback.currentData()
        s = self.start.date().toPython() if lb == "custom" else None
        e = self.end.date().toPython() if lb == "custom" else None
        if lb == "custom" and s > e:
            self.label.setText("Start date must be before end date.")
            return
        user_prefs.set("last_universe", key) if not key.startswith("file:") else None
        self.btn.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.log.clear()
        self.label.setText("Starting…")
        self._status("Updating prices…")
        run_task(lambda p: services.update_prices(key, lb, s, e, p),
                 on_done=self._done, on_error=self._fail, on_progress=self._progress)

    def _progress(self, cur: int, total: int, sym: str) -> None:
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(cur)
        self.bar.setFormat(f"{cur} / {total}")
        self.label.setText(f"Fetching {sym.removesuffix('.NS')}")

    def _done(self, r: dict) -> None:
        self.btn.setEnabled(not getattr(self, '_ext_busy', False))
        self.bar.hide()
        self.label.setText("Finished.")
        for line in (f"Symbols: {r['total']}   ✓ synced {r['successful']}   ✗ failed {r['failed']}   ⚠ partial {r['partial']}",
                     f"Records inserted {r['inserted']:,}   updated {r['updated']:,}",
                     f"Latest market date: {r['latest_market_date'] or '—'}"):
            self.log.addItem(line)
        self._status("Update complete")
        self._on_updated()

    def _fail(self, err: str) -> None:
        self.btn.setEnabled(True)
        self.bar.hide()
        self.label.setText("Update failed")
        self.log.addItem(err.splitlines()[0])
        self._status("Update failed")
