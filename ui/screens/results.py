"""Results table with filter, export buttons and a chart for the selected stock."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from ui import services, theme
from ui.chart import ChartPanel
from ui.widgets import fill_table, make_table
from ui.workers import run_task


def _fmt_metric(v):
    if isinstance(v, float):
        return round(v, 2)
    return v


class ResultsScreen(QWidget):
    def __init__(self, on_status):
        super().__init__()
        self._status = on_status
        self.run: dict | None = None
        self._rows: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)

        self.title = QLabel("Results")
        self.title.setObjectName("pageTitle")
        self.sub = QLabel("Run a scan to see matches here, or open one from History.")
        self.sub.setObjectName("dim")
        root.addWidget(self.title)
        root.addWidget(self.sub)

        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by symbol, company or sector…")
        self.filter.textChanged.connect(self._apply_filter)
        bar.addWidget(self.filter, 1)
        self.btns = []
        for label, kind in (("Export CSV", "csv"), ("Export Excel", "excel"), ("Fyers list", "fyers")):
            b = QPushButton(label)
            b.setEnabled(False)
            b.clicked.connect(lambda _=False, k=kind: self._export(k))
            bar.addWidget(b)
            self.btns.append(b)
        root.addLayout(bar)

        split = QSplitter(Qt.Orientation.Vertical)
        self.table = make_table([], ())
        self.table.itemSelectionChanged.connect(self._selected)
        split.addWidget(self.table)
        self.chart = ChartPanel()
        split.addWidget(self.chart)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)

    # ------------------------------------------------------------------
    def show_run(self, run: dict) -> None:
        self.run = run
        self._rows = run["rows"]
        when = str(run.get("timestamp", ""))[:16].replace("T", " ")
        self.title.setText(run["scanner_name"])
        self.sub.setText(f"{run['matched']} matches · universe {run['universe']} · "
                         f"{run['processed']} scanned · {when}")
        for b in self.btns:
            b.setEnabled(bool(self._rows))

        metric_keys: list[str] = []
        for r in self._rows:
            for k in r["metrics"]:
                if k not in metric_keys:
                    metric_keys.append(k)
        metric_keys = metric_keys[:8]
        headers = ["Symbol", "Company", "Sector", "Price", "Change", "Signal date"] + \
                  [k.replace("_", " ").capitalize() for k in metric_keys]
        t = self.table
        t.clear()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t._right_cols = (3, 4) + tuple(range(6, len(headers)))
        rows, colors = [], {}
        for i, r in enumerate(self._rows):
            close, chg = r.get("close"), r.get("change_pct")
            rows.append([
                theme.clean_symbol(r["symbol"]), r.get("company", ""), r.get("sector", ""),
                close if close is not None else "",
                chg if chg is not None else "",
                r.get("signal_date", ""),
                *[_fmt_metric(r["metrics"].get(k, "")) for k in metric_keys],
            ])
            if chg is not None:
                colors[(i, 4)] = theme.UP if chg > 0 else theme.DOWN if chg < 0 else theme.TEXT_DIM
        fill_table(t, rows, colors)
        # Price/change get ticker-style text but stay numerically sortable
        for i, r in enumerate(self._rows):
            if r.get("close") is not None:
                t.item(i, 3).setText(theme.fmt_price(r["close"]))
                t.item(i, 4).setText(theme.fmt_pct(r["change_pct"]))
                t.item(i, 0).setFont(theme.mono_font(12))
        self.filter.clear()
        if self._rows:
            t.selectRow(0)
        else:
            self.chart.clear("No matches")

    def _apply_filter(self, text: str) -> None:
        text = text.strip().lower()
        for r in range(self.table.rowCount()):
            hay = " ".join(self.table.item(r, c).text().lower() for c in range(3))
            self.table.setRowHidden(r, bool(text) and text not in hay)

    def _selected(self) -> None:
        items = self.table.selectedItems()
        if not items:
            return
        sym = items[0].text()
        full = next((r["symbol"] for r in self._rows if theme.clean_symbol(r["symbol"]) == sym), sym + ".NS")
        name = next((r.get("company", "") for r in self._rows if r["symbol"] == full), "")
        run_task(lambda _p: services.load_chart(full),
                 on_done=lambda d, n=name: self.chart.show_data(d, n))

    def _export(self, kind: str) -> None:
        if not self.run:
            return
        self._status("Exporting…")
        run_task(lambda _p: services.export_run(self.run, kind),
                 on_done=lambda p: self._status(f"Saved {p}" if p else "Nothing exported"),
                 on_error=lambda e: self._status("Export failed: " + e.splitlines()[0]))
