"""
ui/indicators.py
================
Indicators popup (moving averages for now), TradingView-style.
Rows are created once and shown/hidden, never deleted.
"""

from __future__ import annotations

import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ui import theme
from ui.chart_settings import DEFAULTS, MA_COLORS, MAX_MAS, settings


def _swatch_css(color: str) -> str:
    return f"QPushButton{{background:{color};border:1px solid {theme.BORDER};border-radius:4px;}}"


class _Row(QWidget):
    """One moving-average row: [✓] [SMA|EMA] [period] [colour] [✕]."""

    def __init__(self, on_change, on_remove, removable: bool = True):
        super().__init__()
        self._color = MA_COLORS[0]
        self._on_change = on_change
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox()
        self.kind = QComboBox()
        self.kind.addItems(["SMA", "EMA"])
        self.period = QSpinBox()
        self.period.setRange(2, 1000)
        self.color = QPushButton()
        self.color.setFixedSize(26, 22)
        self.color.clicked.connect(self._pick)
        self.rm = QPushButton("×")
        self.rm.setFixedWidth(30)
        self.rm.setToolTip("Remove")
        self.rm.setStyleSheet("padding:2px 0;font-size:16px;")
        self.rm.setVisible(removable)
        self.rm.clicked.connect(lambda: on_remove(self))
        for w in (self.on, self.kind, self.period, self.color, self.rm):
            h.addWidget(w)
        h.addStretch()
        self.on.toggled.connect(lambda *_: on_change())
        self.kind.currentIndexChanged.connect(lambda *_: on_change())
        self.period.valueChanged.connect(lambda *_: on_change())

    def load(self, ma: dict) -> None:
        for w in (self.on, self.kind, self.period):
            w.blockSignals(True)
        self.on.setChecked(ma["on"])
        self.kind.setCurrentText(ma["kind"])
        self.period.setValue(ma["period"])
        for w in (self.on, self.kind, self.period):
            w.blockSignals(False)
        self._set_color(ma["color"])

    def value(self) -> dict:
        return {"on": self.on.isChecked(), "kind": self.kind.currentText(),
                "period": self.period.value(), "color": self._color}

    def _set_color(self, c: str) -> None:
        self._color = c
        self.color.setStyleSheet(_swatch_css(c))

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self, "Line colour")
        if c.isValid():
            self._set_color(c.name())
            self._on_change()


class IndicatorsDialog(QDialog):
    """Edits the moving averages of one timeframe; changes apply live."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Indicators")
        self.setMinimumWidth(380)
        self.tf = "D"
        self._loading = False

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        self.title = QLabel("")
        self.title.setObjectName("sectionTitle")
        lay.addWidget(self.title)
        sec = QLabel("MOVING AVERAGES (price)")
        sec.setObjectName("cardTitle")
        lay.addWidget(sec)
        self.rows = [_Row(self._changed, self._remove) for _ in range(MAX_MAS)]
        for r in self.rows:
            lay.addWidget(r)
        self.add_btn = QPushButton("＋  Add moving average")
        self.add_btn.clicked.connect(self._add)
        lay.addWidget(self.add_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        sec2 = QLabel("VOLUME")
        sec2.setObjectName("cardTitle")
        lay.addWidget(sec2)
        self.vol = _Row(self._changed, lambda _r: None, removable=False)
        lay.addWidget(self.vol)

        foot = QHBoxLayout()
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(lambda: settings.reset(self.tf))
        close = QPushButton("Done")
        close.setObjectName("primary")
        close.clicked.connect(self.hide)
        foot.addWidget(reset)
        foot.addStretch()
        foot.addWidget(close)
        lay.addLayout(foot)
        settings.changed.connect(self._external_change)

    # ------------------------------------------------------------------
    def open_for(self, tf: str, label: str) -> None:
        self.tf = tf
        self.title.setText(f"{label} chart")
        self._populate()
        self.show()
        self.raise_()

    def _populate(self) -> None:
        cfg = settings.get(self.tf)
        self._loading = True
        for i, r in enumerate(self.rows):
            if i < len(cfg["mas"]):
                r.load(cfg["mas"][i])
                r.show()
            else:
                r.hide()
        self.add_btn.setEnabled(len(cfg["mas"]) < MAX_MAS)
        self.vol.load(cfg["vol_ma"])
        self._loading = False

    def _collect(self) -> dict:
        cfg = copy.deepcopy(settings.get(self.tf))
        cfg["mas"] = [r.value() for r in self.rows if not r.isHidden()]
        cfg["vol_ma"] = self.vol.value()
        return cfg

    def _changed(self) -> None:
        if not self._loading:
            settings.set(self.tf, self._collect())

    def _remove(self, row: _Row) -> None:
        cfg = self._collect()
        idx = [r for r in self.rows if not r.isHidden()].index(row)
        del cfg["mas"][idx]
        settings.set(self.tf, cfg)
        self._populate()

    def _add(self) -> None:
        cfg = self._collect()
        if len(cfg["mas"]) >= MAX_MAS:
            return
        used = {m["color"] for m in cfg["mas"]}
        color = next((c for c in MA_COLORS if c not in used), MA_COLORS[len(cfg["mas"]) % len(MA_COLORS)])
        cfg["mas"].append({"on": True, "kind": "SMA", "period": 20, "color": color})
        settings.set(self.tf, cfg)
        self._populate()

    def _external_change(self, tf: str) -> None:
        if tf == self.tf and self.isVisible():
            self._populate()
