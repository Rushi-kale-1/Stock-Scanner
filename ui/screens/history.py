"""Past scanner runs; double-click one to reopen its results."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ui import services, theme
from ui.widgets import fill_table, make_table
from ui.workers import run_task


class HistoryScreen(QWidget):
    open_run = Signal(dict)
    changed = Signal()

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
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        self.table.cellDoubleClicked.connect(self._open)
        root.addWidget(self.table, 1)
        row = QHBoxLayout()
        b = QPushButton("Open selected")
        b.clicked.connect(lambda: self._open(self.table.currentRow(), 0))
        row.addWidget(b)
        d = QPushButton("Delete selected")
        d.clicked.connect(self._delete_selected)
        row.addWidget(d)
        row.addStretch()
        c = QPushButton("Clear all history")
        c.clicked.connect(self._clear_all)
        row.addWidget(c)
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

    def _confirm(self, text: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Delete history")
        box.setText(text)
        box.setInformativeText("This cannot be undone. Exported CSV/Excel files are not touched.")
        box.setStandardButtons(QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _delete_selected(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        ids = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]
        if not ids:
            self._status("Select one or more runs first")
            return
        if self._confirm(f"Delete {len(ids)} selected run(s)?"):
            self._do_delete(ids)

    def _clear_all(self) -> None:
        if self.table.rowCount() and self._confirm("Delete the entire run history?"):
            self._do_delete(None)

    def _do_delete(self, ids) -> None:
        run_task(lambda _p: services.delete_runs(ids),
                 on_done=lambda n: (self._status(f"Deleted {n} run(s)"), self.reload(), self.changed.emit()),
                 on_error=lambda e: self._status("Delete failed: " + e.splitlines()[0]))
