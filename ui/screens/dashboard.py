"""Home screen: data freshness, universes, quick scanner list, recent runs."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ui import theme
from ui.services import data_age_days
from ui.widgets import StatCard, fill_table, make_table


class DashboardScreen(QWidget):
    open_scan = Signal(str)   # scanner_id

    def __init__(self):
        super().__init__()
        self._scanner_ids: list[str] = []
        self._buttons: list = []
        self._all_buttons: list = []
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        title = QLabel("Dashboard")
        title.setObjectName("pageTitle")
        root.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(14)
        self.c_stocks = StatCard("Stocks tracked")
        self.c_rows = StatCard("Price records")
        self.c_latest = StatCard("Data up to")
        self.c_stale = StatCard("Needs attention")
        for i, c in enumerate((self.c_stocks, self.c_rows, self.c_latest, self.c_stale)):
            grid.addWidget(c, 0, i)
        root.addLayout(grid)

        lbl = QLabel("Quick run")
        lbl.setObjectName("sectionTitle")
        root.addWidget(lbl)
        self.scanner_row = QHBoxLayout()
        self.scanner_row.setSpacing(10)
        self.scanner_row.addStretch()
        root.addLayout(self.scanner_row)

        lbl2 = QLabel("Recent runs")
        lbl2.setObjectName("sectionTitle")
        root.addWidget(lbl2)
        self.history = make_table(["When", "Scanner", "Universe", "Status", "Matches", "Seconds"],
                                  right_cols=(4, 5))
        root.addWidget(self.history, 1)

    def update_overview(self, data: dict) -> None:
        s = data["stats"]
        self.c_stocks.set(f"{s['total_stocks']:,}")
        self.c_rows.set(theme.fmt_indian(s["total_price_records"], 0))

        latest = s.get("latest_date")
        age = data_age_days(latest)
        if latest is None:
            self.c_latest.set("—", "No data yet", theme.WARN)
        else:
            stale = age is not None and age > 4   # allows weekends/holidays
            self.c_latest.set(str(latest)[:10],
                              f"{age} days ago" if age is not None else "",
                              theme.WARN if stale else theme.UP)

        n = s["stale_or_problem_stocks"]
        self.c_stale.set(str(n), "stocks with sync problems" if n else "all good",
                         theme.DOWN if n else theme.UP)

        ids = [sc["id"] for sc in data["scanners"]]
        if ids != self._scanner_ids:
            self._scanner_ids = ids
            for b in self._buttons:          # hide, never delete (avoids Qt/Python teardown races)
                b.hide()
            self._buttons = []
            for sc in data["scanners"]:
                b = QPushButton(f"▶  {sc['name']}")
                b.setToolTip(sc.get("description") or sc["id"])
                b.clicked.connect(lambda _=False, sid=sc["id"]: self.open_scan.emit(sid))
                self.scanner_row.insertWidget(self.scanner_row.count() - 1, b)
                self._buttons.append(b)
                self._all_buttons.append(b)

        rows = [[
            str(h.get("execution_timestamp", ""))[:16].replace("T", " "),
            h.get("scanner_name", ""), h.get("stock_universe", ""),
            h.get("execution_status", ""),
            h.get("matched_stocks") or 0,
            round(h.get("execution_duration") or 0, 1),
        ] for h in data["history"]]
        colors = {}
        for i, r in enumerate(rows):
            colors[(i, 3)] = theme.UP if r[3] == "success" else theme.DOWN if r[3] == "failed" else theme.WARN
        fill_table(self.history, rows, colors)
