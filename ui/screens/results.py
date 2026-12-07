"""Results table with filter, export buttons and a chart for the selected stock."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from ui import services, theme
from ui.chart import ChartPanel, ChartWindow
from ui.widgets import fill_table, make_table
from ui.workers import run_task


def _fmt_metric(v):
    if isinstance(v, float):
        return round(v, 2)
    return v


class ResultsScreen(QWidget):
    deleted = Signal()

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
        self.del_btn = QPushButton("Delete run")
        self.del_btn.setEnabled(False)
        self.del_btn.clicked.connect(self._delete_run)
        bar.addWidget(self.del_btn)
        root.addLayout(bar)

        split = QSplitter(Qt.Orientation.Vertical)
        self.table = make_table([], ())
        self.table.itemSelectionChanged.connect(self._selected)
        split.addWidget(self.table)
        self.chart = ChartPanel()
        self.chart.step_requested.connect(self._step)
        self.chart.pop_out_requested.connect(self._pop_out)
        self.host = QWidget()
        hl = QVBoxLayout(self.host)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.chart)
        self.placeholder = QWidget()
        pl = QVBoxLayout(self.placeholder)
        pl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg = QLabel("The chart is open in its own window.\nUse ↑ / ↓ there to move through this list.")
        msg.setObjectName("dim")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        back = QPushButton("Bring chart back")
        back.clicked.connect(lambda: self._win_open and self._win.close())
        pl.addWidget(msg)
        pl.addWidget(back, alignment=Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(self.placeholder)
        self.placeholder.hide()
        split.addWidget(self.host)
        self._win: ChartWindow | None = None
        self._win_open = False
        self._req = 0
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(60)
        self._debounce.timeout.connect(self._load_chart)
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
        self.del_btn.setEnabled(bool(run.get("execution_id")))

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
                (close, theme.fmt_price(close)) if close is not None else "",
                (chg, theme.fmt_pct(chg)) if chg is not None else "",
                r.get("signal_date", ""),
                *[_fmt_metric(r["metrics"].get(k, "")) for k in metric_keys],
            ])
            if chg is not None:
                colors[(i, 4)] = theme.UP if chg > 0 else theme.DOWN if chg < 0 else theme.TEXT_DIM
        fill_table(t, rows, colors)
        for i in range(t.rowCount()):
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
        if self.table.selectedItems():
            self._debounce.start()      # holding ↑/↓ shouldn't fire a load per row

    def _current_symbol(self) -> str | None:
        items = self.table.selectedItems()
        if not items:
            return None
        sym = items[0].text()
        return next((r["symbol"] for r in self._rows if theme.clean_symbol(r["symbol"]) == sym), sym + ".NS")

    def _load_chart(self) -> None:
        full = self._current_symbol()
        if not full:
            return
        name = next((r.get("company", "") for r in self._rows if r["symbol"] == full), "")
        self._req += 1
        req = self._req
        if self._win_open:
            self._win.setWindowTitle(f"{theme.clean_symbol(full)}  {name}")
        run_task(lambda _p: services.load_chart(full),
                 on_done=lambda d, n=name, q=req: q == self._req and self.chart.show_data(d, n))

    def _step(self, delta: int) -> None:
        """Move the selection to the previous / next visible row."""
        rows = [r for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)]
        if not rows:
            return
        cur = self.table.currentRow()
        pos = rows.index(cur) if cur in rows else (0 if delta > 0 else len(rows) - 1)
        if cur in rows:
            pos = min(max(pos + delta, 0), len(rows) - 1)
        self.table.selectRow(rows[pos])
        self.table.scrollToItem(self.table.item(rows[pos], 0))

    def _pop_out(self) -> None:
        if self._win_open:
            self._win.raise_()
            return
        if self._win is None:                # created once, then reused (never deleted)
            self._win = ChartWindow()
            self._win.closed.connect(self._dock)
        self.host.layout().removeWidget(self.chart)
        self._win.adopt(self.chart)
        self._win_open = True
        self.placeholder.show()
        self._load_chart()
        self._win.show()
        self._win.raise_()
        self.chart.setFocus()

    def _dock(self) -> None:
        if not self._win_open:
            return
        self._win_open = False
        panel = self._win.release()
        panel.set_popped(False)
        self.host.layout().insertWidget(0, panel)
        panel.show()
        self.placeholder.hide()

    def _export(self, kind: str) -> None:
        if not self.run:
            return
        self._status("Exporting…")
        run_task(lambda _p: services.export_run(self.run, kind),
                 on_done=lambda p: self._status(f"Saved {p}" if p else "Nothing exported"),
                 on_error=lambda e: self._status("Export failed: " + e.splitlines()[0]))

    def _delete_run(self) -> None:
        if not self.run or not self.run.get("execution_id"):
            return
        ans = QMessageBox.warning(
            self, "Delete run", f"Delete this {self.run['scanner_name']} run from history?\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Cancel)
        if ans != QMessageBox.StandardButton.Yes:
            return
        eid = self.run["execution_id"]
        run_task(lambda _p: services.delete_runs([eid]), on_done=lambda _n: self._deleted(),
                 on_error=lambda e: self._status("Delete failed: " + e.splitlines()[0]))

    def _deleted(self) -> None:
        self.run, self._rows = None, []
        self.table.setRowCount(0)
        self.title.setText("Results")
        self.sub.setText("Run deleted. Run a scan or open one from History.")
        for b in (*self.btns, self.del_btn):
            b.setEnabled(False)
        self.chart.clear("")
        self._status("Run deleted")
        self.deleted.emit()
