"""Browse universes and edit the custom watchlist."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from config.universe_manager import list_universes
from ui import services, theme
from ui.widgets import fill_table, make_table


class UniversesScreen(QWidget):
    def __init__(self, on_status, on_changed):
        super().__init__()
        self._status, self._changed = on_status, on_changed
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(12)
        t = QLabel("Universes")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        top = QHBoxLayout()
        self.combo = QComboBox()
        for k in list_universes():
            self.combo.addItem(k, k)
        self.combo.currentIndexChanged.connect(self.reload)
        self.count = QLabel("")
        self.count.setObjectName("dim")
        top.addWidget(self.combo)
        top.addWidget(self.count)
        top.addStretch()
        root.addLayout(top)

        self.table = make_table(["Symbol", "Company", "Sector"])
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        root.addWidget(self.table, 1)

        self.edit = QWidget()
        er = QHBoxLayout(self.edit)
        er.setContentsMargins(0, 0, 0, 0)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Add symbols, comma separated (e.g. RELIANCE, TCS)")
        self.input.returnPressed.connect(self._add)
        add = QPushButton("Add")
        add.setObjectName("primary")
        add.clicked.connect(self._add)
        rem = QPushButton("Remove selected")
        rem.clicked.connect(self._remove)
        er.addWidget(self.input, 1)
        er.addWidget(add)
        er.addWidget(rem)
        root.addWidget(self.edit)
        self.reload()

    def reload(self) -> None:
        key = self.combo.currentData()
        try:
            recs = services.universe_records(key)
        except Exception as exc:  # noqa: BLE001
            recs = []
            self._status(f"Could not load {key}: {exc}")
        self.count.setText(f"{len(recs)} stocks")
        fill_table(self.table, [[theme.clean_symbol(r["symbol"]), r["company_name"], r["sector"]] for r in recs])
        self.edit.setVisible(key == "custom")

    def _add(self) -> None:
        syms = [s.strip() for s in self.input.text().split(",") if s.strip()]
        if not syms:
            return
        st = services.edit_custom(add=syms)
        bad = [k for k, v in st.items() if v == "invalid_format"]
        dup = [k for k, v in st.items() if v == "duplicate"]
        added = sum(v == "added" for v in st.values())
        self._status(f"Added {added}" + (f" · duplicates: {', '.join(dup)}" if dup else "") +
                     (f" · invalid: {', '.join(bad)}" if bad else ""))
        self.input.clear()
        self.reload()
        self._changed()

    def _remove(self) -> None:
        rows = {i.row() for i in self.table.selectedItems()}
        syms = [self.table.item(r, 0).text() + ".NS" for r in rows]
        if not syms:
            return
        services.edit_custom(remove=syms)
        self._status(f"Removed {len(syms)}")
        self.reload()
        self._changed()
