"""
Watchlist screen.

Left column (two panes, stacked):
  - My watchlists : your own lists, search-and-add, remove
  - Markets       : Nifty 50 | Nifty 500 | Indices (tabs, with a filter box)
Right: chart. Clicking any row shows its chart; ↑ / ↓ move within the pane you last used.
"""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCompleter, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
    QMessageBox, QPushButton, QSplitter, QTabWidget, QTableWidget, QVBoxLayout, QWidget,
)

from config.indices import INDICES, INDEX_NAMES
from config.universe_manager import load_individual
from ui import services, theme, watchlist
from ui.chart import ChartHost
from ui.widgets import fill_table, make_table
from ui.workers import run_task

SEP = "  ·  "
ROLE = Qt.ItemDataRole.UserRole


def _quote_table() -> QTableWidget:
    t = make_table(["Symbol", "Last", "Chg", "Chg%"], right_cols=(1, 2, 3))
    t.setSortingEnabled(False)
    t.horizontalHeader().setSortIndicatorShown(False)
    t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    return t


def _section_label(text: str) -> QLabel:
    lb = QLabel(text.upper())
    lb.setObjectName("cardTitle")
    return lb


class WatchlistScreen(QWidget):
    def __init__(self, on_status):
        super().__init__()
        self._status = on_status
        self._quotes: dict = {}
        self._names: dict[str, str] = {}
        self._by_clean: dict[str, str] = {}
        self._market: dict[str, list[str]] = {"Nifty 50": [], "Nifty 500": [], "Total Market": [], "Indices": [s for s, _ in INDICES]}
        self._loading = False
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        t = QLabel("Watchlist")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # ================= left column: two stacked panes =================
        left = QSplitter(Qt.Orientation.Vertical)
        left.setChildrenCollapsible(False)
        left.setMinimumWidth(440)

        # ---- pane 1: my watchlists ----
        mine = QWidget()
        ml = QVBoxLayout(mine)
        ml.setContentsMargins(0, 0, 10, 0)
        ml.setSpacing(8)
        ml.addWidget(_section_label("My watchlists"))
        top = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self._list_chosen)
        new = QPushButton("+")
        new.setToolTip("New watchlist")
        new.setFixedWidth(34)
        new.setStyleSheet("padding:6px 0;font-size:16px;")
        new.clicked.connect(self._new_list)
        more = QPushButton("…")
        more.setToolTip("Rename or delete this list")
        more.setFixedWidth(34)
        more.setStyleSheet("padding:6px 0;font-size:16px;")
        more.clicked.connect(self._list_menu)
        top.addWidget(self.combo, 1)
        top.addWidget(new)
        top.addWidget(more)
        ml.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  Search stock or index to add…")
        self.search.setClearButtonEnabled(True)
        self._model = QStringListModel()
        self.completer = QCompleter(self._model, self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setMaxVisibleItems(12)
        self.completer.popup().setStyleSheet(
            f"QListView{{background:{theme.BG_RAISED};border:1px solid {theme.BORDER};"
            f"selection-background-color:{theme.ACCENT};padding:4px;}}")
        self.completer.activated[str].connect(self._picked)
        self.search.setCompleter(self.completer)
        self.search.returnPressed.connect(self._enter)
        ml.addWidget(self.search)

        self.table = _quote_table()
        self.table.customContextMenuRequested.connect(lambda pos: self._row_menu(self.table, pos))
        ml.addWidget(self.table, 1)
        self.hint = QLabel("")
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        ml.addWidget(self.hint)
        left.addWidget(mine)

        # ---- pane 2: markets (Nifty 50 | Nifty 500 | Indices) ----
        mk = QWidget()
        kl = QVBoxLayout(mk)
        kl.setContentsMargins(0, 0, 10, 0)
        kl.setSpacing(6)
        kl.addWidget(_section_label("Markets"))
        self.mfilter = QLineEdit()
        self.mfilter.setPlaceholderText("Filter this list…")
        self.mfilter.setClearButtonEnabled(True)
        self.mfilter.textChanged.connect(self._apply_filter)
        kl.addWidget(self.mfilter)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.mtables: dict[str, QTableWidget] = {}
        for name in self._market:
            tb = _quote_table()
            tb.customContextMenuRequested.connect(lambda pos, tb=tb: self._row_menu(tb, pos))
            self.mtables[name] = tb
            self.tabs.addTab(tb, name)
        self.tabs.currentChanged.connect(lambda _i: self.mfilter.clear())
        kl.addWidget(self.tabs, 1)
        left.addWidget(mk)
        left.setSizes([330, 400])
        split.addWidget(left)

        # ---- selection wiring: one active table at a time ----
        self._tables = [self.table, *self.mtables.values()]
        self._active: QTableWidget = self.table
        for tb in self._tables:
            tb.itemSelectionChanged.connect(lambda tb=tb: self._table_selected(tb))
        QShortcut(QKeySequence("Delete"), self.table, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Backspace"), self.table, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)

        # ================= right: chart =================
        self.chart = ChartHost()
        self.chart.step_requested.connect(self._step)
        split.addWidget(self.chart)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        split.setSizes([470, 900])
        root.addWidget(split, 1)

        watchlist.store.changed.connect(self.reload)
        self.reload()
        self._load_markets()

    # ------------------------------------------------------------------
    # data
    # ------------------------------------------------------------------
    def _ensure_catalog(self) -> None:
        if self._model.stringList():
            return
        cat = services.symbol_catalog()
        self._names = {s: c for s, c in cat}
        self._by_clean = {theme.clean_symbol(s): s for s, _ in cat}
        self._model.setStringList([f"{theme.clean_symbol(s)}{SEP}{c}" for s, c in cat])

    def _load_markets(self) -> None:
        def load(_p):
            return {"Nifty 50": [r["symbol"] for r in services.universe_records("nifty50")],
                    "Nifty 500": [r["symbol"] for r in services.universe_records("nifty500")],
                    "Total Market": [r["symbol"] for r in services.universe_records("niftytotal")]}
        run_task(load, on_done=self._markets_loaded)

    def _markets_loaded(self, lists: dict) -> None:
        self._market.update(lists)
        self._refresh_quotes()

    def reload(self) -> None:
        """Rebuild list chooser + my rows from the store, then fetch quotes."""
        self._loading = True
        self.combo.blockSignals(True)
        self.combo.clear()
        for n in watchlist.names():
            self.combo.addItem(n)
        self.combo.setCurrentText(watchlist.store.active())
        self.combo.blockSignals(False)
        self._loading = False
        self._ensure_catalog()
        syms = watchlist.symbols(watchlist.store.active())
        self._draw(self.table, syms)
        self.hint.setText("" if syms else "Your list is empty. Search above to add stocks or indices, "
                                          "or press “+ Watchlist” on any chart.")
        self._refresh_quotes()

    def _refresh_quotes(self) -> None:
        syms: dict[str, None] = {}
        for lst in (watchlist.symbols(watchlist.store.active()), *self._market.values()):
            for s in lst:
                syms[s] = None
        wanted = list(syms)
        run_task(lambda _p: services.quotes(wanted), on_done=self._set_quotes)

    def _set_quotes(self, q: dict) -> None:
        self._quotes = q
        self._draw(self.table, watchlist.symbols(watchlist.store.active()))
        for name, tb in self.mtables.items():
            self._draw(tb, self._market.get(name, []))

    # ------------------------------------------------------------------
    # drawing
    # ------------------------------------------------------------------
    def _draw(self, table: QTableWidget, syms: list[str]) -> None:
        cur = self._symbol_of(table)
        rows, colors = [], {}
        for i, s in enumerate(syms):
            q = self._quotes.get(s)
            if q:
                last, chg, pct = q
                rows.append([theme.display_symbol(s), theme.fmt_indian(last), f"{chg:+.2f}", f"{pct:+.2f}%"])
                col = theme.UP if chg > 0 else theme.DOWN if chg < 0 else theme.TEXT_DIM
                colors[(i, 2)] = colors[(i, 3)] = col
            else:
                rows.append([theme.display_symbol(s), "—", "", "no data"])
                colors[(i, 3)] = theme.TEXT_DIM
        hidden = {r for r in range(table.rowCount()) if table.isRowHidden(r)} if table is not self.table else set()
        table.blockSignals(True)
        fill_table(table, rows, colors)
        for i, s in enumerate(syms):
            it = table.item(i, 0)
            it.setData(ROLE, s)                    # full ticker travels with the row
            it.setFont(theme.mono_font(12) if s not in INDEX_NAMES else it.font())
        table.setColumnWidth(0, 130 if table is not self.table else 110)
        table.blockSignals(False)
        if table is not self.table:
            self._apply_filter(self.mfilter.text())
        if cur in syms:
            table.blockSignals(True)
            table.selectRow(syms.index(cur))
            table.blockSignals(False)
        elif table is self.table and syms and self._active is self.table and not self.chart.panel._symbol:
            table.selectRow(0)
        elif table is self.table and not syms and self._active is self.table:
            self.chart.clear("")

    def _symbol_of(self, table: QTableWidget) -> str | None:
        r = table.currentRow()
        if r < 0 or not table.selectedItems():
            return None
        it = table.item(r, 0)
        return it.data(ROLE) if it else None

    def _apply_filter(self, text: str) -> None:
        tb = self.tabs.currentWidget()
        text = text.strip().lower()
        for r in range(tb.rowCount()):
            it = tb.item(r, 0)
            sym = it.data(ROLE) or ""
            hay = f"{it.text()} {self._names.get(sym, '')}".lower()
            tb.setRowHidden(r, bool(text) and text not in hay)

    # ------------------------------------------------------------------
    # selection / navigation
    # ------------------------------------------------------------------
    def _table_selected(self, tb: QTableWidget) -> None:
        sym = self._symbol_of(tb)
        if not sym:
            return
        self._active = tb
        for other in self._tables:                 # only one pane shows a selection
            if other is not tb and other.selectedItems():
                other.blockSignals(True)
                other.clearSelection()
                other.blockSignals(False)
        self.chart.show_symbol(sym, self._names.get(sym, ""))

    def _step(self, delta: int) -> None:
        tb = self._active
        rows = [r for r in range(tb.rowCount()) if not tb.isRowHidden(r)]
        if not rows:
            return
        cur = tb.currentRow()
        pos = rows.index(cur) if cur in rows and tb.selectedItems() else (0 if delta > 0 else len(rows) - 1)
        if cur in rows and tb.selectedItems():
            pos = min(max(pos + delta, 0), len(rows) - 1)
        tb.selectRow(rows[pos])
        tb.scrollToItem(tb.item(rows[pos], 0))

    # ------------------------------------------------------------------
    # adding / removing
    # ------------------------------------------------------------------
    def _picked(self, text: str) -> None:
        self.search.clear()
        self._add_symbol(text.split(SEP)[0].strip())

    def _enter(self) -> None:
        text = self.search.text().strip()
        if not text:
            return
        self.search.clear()
        self._add_symbol(text.split(SEP)[0].strip())

    def _add_symbol(self, raw: str) -> None:
        self._ensure_catalog()
        sym = self._by_clean.get(raw.upper()) or self._by_clean.get(raw)
        if sym is None:
            recs = load_individual([raw]) if not raw.startswith("^") else []
            if not recs:
                self._status(f"“{raw}” is not a valid NSE symbol")
                return
            sym = recs[0].symbol
        if watchlist.store.add(sym):
            self._status(f"Added {theme.display_symbol(sym)} to {watchlist.store.active()}")
            self._active = self.table
            self.table.selectRow(self.table.rowCount() - 1)
        else:
            self._status(f"{theme.display_symbol(sym)} is already in {watchlist.store.active()}")

    def _remove_selected(self) -> None:
        s = self._symbol_of(self.table)
        if s:
            r = self.table.currentRow()
            watchlist.store.remove(s)
            self._status(f"Removed {theme.display_symbol(s)}")
            if self.table.rowCount():
                self.table.selectRow(min(r, self.table.rowCount() - 1))

    def _row_menu(self, tb: QTableWidget, pos) -> None:
        item = tb.itemAt(pos)
        if item is None:
            return
        sym = tb.item(item.row(), 0).data(ROLE)
        menu = QMenu(self)
        if tb is self.table:
            menu.addAction("Remove from watchlist", lambda: (tb.selectRow(item.row()), self._remove_selected()))
        else:
            active = watchlist.store.active()
            if watchlist.store.contains(sym):
                menu.addAction(f"Already in “{active}”").setEnabled(False)
            else:
                menu.addAction(f"Add to “{active}”", lambda: self._add_symbol(theme.clean_symbol(sym)
                                                                              if sym not in INDEX_NAMES else sym))
        menu.exec(tb.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------
    # list management
    # ------------------------------------------------------------------
    def _list_chosen(self) -> None:
        if not self._loading and self.combo.currentText():
            watchlist.store.set_active(self.combo.currentText())

    def _new_list(self) -> None:
        name, ok = QInputDialog.getText(self, "New watchlist", "Name:")
        if ok and name.strip() and not watchlist.store.create(name):
            self._status("A list with that name already exists")

    def _list_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Rename list…", self._rename)
        menu.addAction("Delete list…", self._delete)
        menu.exec(self.combo.mapToGlobal(self.combo.rect().bottomRight()))

    def _rename(self) -> None:
        old = watchlist.store.active()
        name, ok = QInputDialog.getText(self, "Rename watchlist", "Name:", text=old)
        if ok and name.strip() and not watchlist.store.rename(old, name):
            self._status("Could not rename (name empty or already used)")

    def _delete(self) -> None:
        name = watchlist.store.active()
        if len(watchlist.names()) <= 1:
            self._status("You need at least one watchlist")
            return
        ans = QMessageBox.warning(self, "Delete watchlist", f"Delete “{name}” and its stocks?\n\nThis cannot be undone.",
                                  QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
                                  QMessageBox.StandardButton.Cancel)
        if ans == QMessageBox.StandardButton.Yes:
            watchlist.store.delete(name)
