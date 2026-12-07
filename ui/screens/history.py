"""Past scanner runs; double-click one to reopen its results."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui import services, theme
from ui.widgets import fill_table, make_table
from ui.workers import run_task


class HistoryScreen(QWidget):
    open_run = Signal(dict)

    def __init__(self, on_status):
        super().__init__()
        self._status = on_status
        self._ids: dict[int, str] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        t = QLabel("History")
        t.setObjectName("pageTitle")
        root.addWidget(t)
        hint = QLabel("Double-click a run to reopen its results instantly.")
        hint.setObjectName("dim")
        root.addWidget(hint)
        self.table = make_table(["When", "Scanner", "Universe", "Status", "Scanned", "Matches", "Seconds"],
                                right_cols=(4, 5, 6))
        self.table.cellDoubleClicked.connect(self._open)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        b = QPushButton("Open selected")
        b.clicked.connect(lambda: self._open(self.table.currentRow(), 0))
        row.addWidget(b)
        row.addStretch()
        root.addLayout(row)

    def reload(self) -> None:
        run_task(lambda _p: services.load_history(), on_done=self._fill)

    def _fill(self, hist: list) -> None:
        rows, colors = [], {}
        self._hist = hist
        for i, h in enumerate(hist):
            st = h.get("execution_status", "")
            rows.append([str(h.get("execution_timestamp", ""))[:16].replace("T", " "),
                         h.get("scanner_name", ""), h.get("stock_universe", ""), st,
                         h.get("stocks_processed") or 0, h.get("matched_stocks") or 0,
                         round(h.get("execution_duration") or 0, 1)])
            colors[(i, 3)] = theme.UP if st == "success" else theme.DOWN if st == "failed" else theme.WARN
        fill_table(self.table, rows, colors)
        # sorting reorders rows, so remember the id on the first cell
        for i, h in enumerate(hist):
            self.table.item(i, 0).setData(Qt.ItemDataRole.UserRole, h["execution_id"])

    def _open(self, row: int, _col: int) -> None:
        if row < 0:
            return
        eid = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self._status("Loading run…")
        run_task(lambda _p: services.load_stored_run(eid), on_done=self.open_run.emit,
                 on_error=lambda e: self._status("Could not open run: " + e.splitlines()[0]))
