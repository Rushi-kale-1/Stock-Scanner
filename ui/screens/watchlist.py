"""Watchlist: search-and-add, live quotes, chart with ↑/↓ through the list."""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCompleter, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
    QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from config.universe_manager import load_individual
from ui import services, theme, watchlist
from ui.chart import ChartHost
from ui.widgets import fill_table, make_table
from ui.workers import run_task

SEP = "  ·  "


class WatchlistScreen(QWidget):
    def __init__(self, on_status):
        super().__init__()
        self._status = on_status
        self._quotes: dict = {}
        self._names: dict[str, str] = {}
        self._loading = False
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        t = QLabel("Watchlist")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # ---- left: lists, search, quotes -------------------------------------
        left = QWidget()
        ll = QVBoxLayout(left)
        left.setMinimumWidth(380)
        ll.setContentsMargins(0, 0, 10, 0)
        ll.setSpacing(8)
        top = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self._list_chosen)
        new = QPushButton("+")
        new.setStyleSheet("padding:6px 0;font-size:16px;")
        new.setToolTip("New watchlist")
        new.setFixedWidth(34)
        new.clicked.connect(self._new_list)
        more = QPushButton("…")
        more.setStyleSheet("padding:6px 0;font-size:16px;")
        more.setToolTip("Rename or delete this list")
        more.setFixedWidth(34)
        more.clicked.connect(self._list_menu)
        top.addWidget(self.combo, 1)
        top.addWidget(new)
        top.addWidget(more)
        ll.addLayout(top)

        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  Search symbol or company to add…")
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
        ll.addWidget(self.search)

        self.table = make_table(["Symbol", "Last", "Chg", "Chg%"], right_cols=(1, 2, 3))
        self.table.setSortingEnabled(False)
        self.table.horizontalHeader().setSortIndicatorShown(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._row_menu)
        self.table.itemSelectionChanged.connect(self._selected)
        ll.addWidget(self.table, 1)
        QShortcut(QKeySequence("Delete"), self.table, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Backspace"), self.table, activated=self._remove_selected,
                  context=Qt.ShortcutContext.WidgetShortcut)
        self.hint = QLabel("")
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        ll.addWidget(self.hint)
        split.addWidget(left)

        # ---- right: chart -------------------------------------------------------
        self.chart = ChartHost()
        self.chart.step_requested.connect(self._step)
        split.addWidget(self.chart)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        split.setSizes([420, 900])
        root.addWidget(split, 1)

        watchlist.store.changed.connect(self.reload)
        self.reload()

    # ------------------------------------------------------------------
    def reload(self) -> None:
        """Rebuild list chooser + rows from the store, then fetch quotes."""
        self._loading = True
        self.combo.blockSignals(True)
        self.combo.clear()
        for n in watchlist.names():
            self.combo.addItem(n)
        self.combo.setCurrentText(watchlist.store.active())
        self.combo.blockSignals(False)
        self._loading = False
        syms = watchlist.symbols(watchlist.store.active())
        if not self._model.stringList():
            cat = services.symbol_catalog()
            self._names = {s: c for s, c in cat}
            self._model.setStringList([f"{theme.clean_symbol(s)}{SEP}{c}" for s, c in cat])
        self._draw(syms)
        self.hint.setText("" if syms else "Your list is empty. Search above to add stocks, or press “+ Watchlist” on any chart.")
        run_task(lambda _p: services.quotes(syms), on_done=lambda q: self._set_quotes(syms, q))

    def _set_quotes(self, syms: list[str], q: dict) -> None:
        if syms == watchlist.symbols(watchlist.store.active()):
            self._quotes = q
            self._draw(syms)

    def _draw(self, syms: list[str]) -> None:
        cur = self._current_symbol()
        rows, colors = [], {}
        for i, s in enumerate(syms):
            q = self._quotes.get(s)
            if q:
                last, chg, pct = q
                rows.append([theme.clean_symbol(s), theme.fmt_indian(last), f"{chg:+.2f}", f"{pct:+.2f}%"])
                col = theme.UP if chg > 0 else theme.DOWN if chg < 0 else theme.TEXT_DIM
                colors[(i, 2)] = colors[(i, 3)] = col
            else:
                rows.append([theme.clean_symbol(s), "—", "", "no data"])
                colors[(i, 3)] = theme.TEXT_DIM
        self.table.blockSignals(True)
        fill_table(self.table, rows, colors)
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setFont(theme.mono_font(12))
        self.table.setColumnWidth(0, 100)
        self.table.blockSignals(False)
        if cur in syms:
            self.table.selectRow(syms.index(cur))
        elif syms and self.table.currentRow() < 0 and not self.chart.panel._symbol:
            self.table.selectRow(0)
        elif not syms:
            self.chart.clear("")

    def _current_symbol(self) -> str | None:
        items = self.table.selectedItems()
        if not items:
            return None
        sym = items[0].text()
        return next((s for s in watchlist.symbols(watchlist.store.active())
                     if theme.clean_symbol(s) == sym), None)

    # ---- selection / navigation -------------------------------------------------
    def _selected(self) -> None:
        s = self._current_symbol()
        if s:
            self.chart.show_symbol(s, self._names.get(s, ""))

    def _step(self, delta: int) -> None:
        n = self.table.rowCount()
        if not n:
            return
        r = min(max(self.table.currentRow() + delta, 0), n - 1) if self.table.currentRow() >= 0 else 0
        self.table.selectRow(r)
        self.table.scrollToItem(self.table.item(r, 0))

    # ---- adding -----------------------------------------------------------------
    def _picked(self, text: str) -> None:
        sym = text.split(SEP)[0].strip()
        self.search.clear()
        self._add_symbol(sym)

    def _enter(self) -> None:
        text = self.search.text().strip()
        if not text:
            return
        if SEP in text:
            self._picked(text)
            return
        self.search.clear()
        self._add_symbol(text)

    def _add_symbol(self, raw: str) -> None:
        recs = load_individual([raw])
        if not recs:
            self._status(f"“{raw}” is not a valid NSE symbol")
            return
        sym = recs[0].symbol
        if watchlist.store.add(sym):
            self._status(f"Added {theme.clean_symbol(sym)} to {watchlist.store.active()}")
            self.table.selectRow(self.table.rowCount() - 1)
        else:
            self._status(f"{theme.clean_symbol(sym)} is already in {watchlist.store.active()}")

    # ---- removing / lists -------------------------------------------------------------
    def _remove_selected(self) -> None:
        s = self._current_symbol()
        if s:
            r = self.table.currentRow()
            watchlist.store.remove(s)
            self._status(f"Removed {theme.clean_symbol(s)}")
            n = self.table.rowCount()
            if n:
                self.table.selectRow(min(r, n - 1))

    def _row_menu(self, pos) -> None:
        s = self._current_symbol()
        if not s:
            return
        menu = QMenu(self)
        menu.addAction("Remove from watchlist", self._remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _list_chosen(self) -> None:
        if not self._loading and self.combo.currentText():
            watchlist.store.set_active(self.combo.currentText())

    def _new_list(self) -> None:
        name, ok = QInputDialog.getText(self, "New watchlist", "Name:")
        if ok and name.strip():
            if not watchlist.store.create(name):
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
