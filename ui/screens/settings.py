"""Default universe / lookback preferences (stored in config/user_prefs.json)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from config import user_prefs
from config.universe_manager import list_universes
from core.terminal_ui import LOOKBACK_OPTIONS


class SettingsScreen(QWidget):
    def __init__(self, on_status):
        super().__init__()
        self._status = on_status
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)
        t = QLabel("Settings")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        form = QFormLayout()
        form.setSpacing(12)
        self.universe = QComboBox()
        self.universe.addItems(list_universes())
        self.lookback = QComboBox()
        for key, label in LOOKBACK_OPTIONS:
            if key != "custom":
                self.lookback.addItem(label, key)
        form.addRow("Default universe", self.universe)
        form.addRow("Default lookback", self.lookback)
        self.auto_sync = QCheckBox("Sync prices for all universes and watchlists when the app starts")
        self.sync_lb = QComboBox()
        for key, label in LOOKBACK_OPTIONS:
            if key != "custom":
                self.sync_lb.addItem(label, key)
        form.addRow("Startup sync", self.auto_sync)
        form.addRow("Startup sync period", self.sync_lb)
        root.addLayout(form)

        row = QHBoxLayout()
        save = QPushButton("Save")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        row.addWidget(save)
        row.addWidget(reset)
        row.addStretch()
        root.addLayout(row)
        root.addStretch()
        self._load()

    def _load(self) -> None:
        p = user_prefs.load()
        self.universe.setCurrentText(p.get("default_universe", "nifty500"))
        i = self.lookback.findData(p.get("default_lookback", "1y"))
        self.lookback.setCurrentIndex(max(i, 0))
        self.auto_sync.setChecked(bool(p.get("auto_sync", True)))
        self.sync_lb.setCurrentIndex(max(self.sync_lb.findData(p.get("sync_lookback", "1y")), 0))

    def _save(self) -> None:
        p = user_prefs.load()
        p["default_universe"] = self.universe.currentText()
        p["default_lookback"] = self.lookback.currentData()
        p["auto_sync"] = self.auto_sync.isChecked()
        p["sync_lookback"] = self.sync_lb.currentData()
        user_prefs.save(p)
        self._status("Settings saved")

    def _reset(self) -> None:
        prefs = user_prefs.load()
        prefs.update(user_prefs.DEFAULTS)       # only the settings on this screen; keep chart/window state
        user_prefs.save(prefs)
        self._load()
        self._status("Preferences reset to defaults")
