"""Small reusable widgets."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ui import theme


class _SortItem(QTableWidgetItem):
    """Shows formatted text but sorts on a numeric value."""

    def __lt__(self, other):
        a, b = self.data(Qt.ItemDataRole.UserRole), other.data(Qt.ItemDataRole.UserRole)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return a < b
        if isinstance(a, (int, float)):
            return False           # blanks sort to the end ascending
        if isinstance(b, (int, float)):
            return True
        return super().__lt__(other)


class StatCard(QFrame):
    """A titled number, e.g. 'Stocks tracked  498'."""

    def __init__(self, title: str, value: str = "—"):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(4)
        self._title = QLabel(title.upper())
        self._title.setObjectName("cardTitle")
        self._value = QLabel(value)
        self._value.setObjectName("cardValue")
        self._value.setFont(theme.mono_font(18))
        self._sub = QLabel("")
        self._sub.setObjectName("dim")
        lay.addWidget(self._title)
        lay.addWidget(self._value)
        lay.addWidget(self._sub)

    def set(self, value: str, sub: str = "", color: str | None = None) -> None:
        self._value.setText(value)
        self._sub.setText(sub)
        self._value.setStyleSheet(f"color: {color};" if color else "")


def make_table(headers: list[str], right_cols: tuple[int, ...] = ()) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.setShowGrid(False)
    t.setSortingEnabled(True)
    t.horizontalHeader().setStretchLastSection(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    t.verticalHeader().setDefaultSectionSize(30)
    t._right_cols = right_cols  # type: ignore[attr-defined]
    return t


def fill_table(t: QTableWidget, rows: list[list], colors: dict[tuple[int, int], str] | None = None) -> None:
    """rows hold display strings; numbers sort correctly if passed as int/float."""
    was_sorting = t.isSortingEnabled()
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            if isinstance(val, tuple):            # (sort value, display text)
                item = _SortItem(val[1])
                item.setData(Qt.ItemDataRole.UserRole, val[0])
            else:
                item = QTableWidgetItem()
            if isinstance(val, tuple):
                pass
            elif isinstance(val, (int, float)):
                item.setData(Qt.ItemDataRole.DisplayRole, val)
            else:
                item.setText("" if val is None else str(val))
            if c in getattr(t, "_right_cols", ()):
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setFont(theme.mono_font(12))
            if colors and (r, c) in colors:
                item.setForeground(QColor(colors[(r, c)]))
            t.setItem(r, c, item)
    t.setSortingEnabled(was_sorting)
    t.resizeColumnsToContents()
