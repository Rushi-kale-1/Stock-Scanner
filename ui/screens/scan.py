"""Choose a scanner + universe, tweak its settings, run it."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget,
)

from config import user_prefs
from ui import services
from ui.widgets import date_edit
from ui.workers import run_task

METRICS = [("Lowest Low", "lowest_low"), ("Highest High", "highest_high"),
           ("Lowest Open", "lowest_open"), ("Highest Open", "highest_open"),
           ("Lowest Close", "lowest_close"), ("Highest Close", "highest_close")]
OPERATORS = ["<", ">", "<=", ">=", "="]


def _qdate(s: str) -> QDate:
    return QDate.fromString(s, "yyyy-MM-dd")


def _date_edit(s: str) -> QDateEdit:
    return date_edit(_qdate(s))


class DateRangeForm(QWidget):
    """Single-condition editor for the Date Range comparison scanner."""

    def __init__(self, default: dict):
        super().__init__()
        c = default["conditions"][0]
        lay = QFormLayout(self)
        lay.setSpacing(10)
        self.a1, self.a2 = _date_edit(c["range_a"][0]), _date_edit(c["range_a"][1])
        self.b1, self.b2 = _date_edit(c["range_b"][0]), _date_edit(c["range_b"][1])
        self.ma, self.mb, self.op = QComboBox(), QComboBox(), QComboBox()
        for l, k in METRICS:
            self.ma.addItem(l, k)
            self.mb.addItem(l, k)
        self.ma.setCurrentIndex(self.ma.findData(c["metric_a"]))
        self.mb.setCurrentIndex(self.mb.findData(c["metric_b"]))
        self.op.addItems(OPERATORS)
        self.op.setCurrentText(c["operator"])
        self.lo, self.hi = QLineEdit(), QLineEdit()
        self.lo.setPlaceholderText("optional, e.g. -5")
        self.hi.setPlaceholderText("optional, e.g. 10")

        def row(w1, w2):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(w1)
            h.addWidget(QLabel("to"))
            h.addWidget(w2)
            return w

        lay.addRow("Range A", row(self.a1, self.a2))
        lay.addRow("Metric A", self.ma)
        lay.addRow("Condition", self.op)
        lay.addRow("Range B", row(self.b1, self.b2))
        lay.addRow("Metric B", self.mb)
        lay.addRow("Min % difference", self.lo)
        lay.addRow("Max % difference", self.hi)

    def config(self) -> dict:
        def f(t):
            t = t.text().strip()
            return float(t) if t else None
        iso = lambda d: d.date().toString("yyyy-MM-dd")
        return {
            "combine_logic": "AND", "sort_by": "pct_diff", "sort_ascending": False,
            "show_table": False,
            "conditions": [{
                "range_a": (iso(self.a1), iso(self.a2)), "metric_a": self.ma.currentData(),
                "range_b": (iso(self.b1), iso(self.b2)), "metric_b": self.mb.currentData(),
                "operator": self.op.currentText(),
                "min_pct_diff": f(self.lo), "max_pct_diff": f(self.hi),
            }],
        }


class GenericForm(QWidget):
    """Builds fields from a scanner's scalar default config."""

    def __init__(self, default: dict):
        super().__init__()
        self._default = default
        self._w: dict[str, QWidget] = {}
        lay = QFormLayout(self)
        lay.setSpacing(10)
        for k, v in default.items():
            if k in ("show_table", "sort_ascending") or isinstance(v, (list, dict, tuple)):
                continue
            if isinstance(v, bool):
                w = QCheckBox()
                w.setChecked(v)
            elif isinstance(v, int):
                w = QSpinBox()
                w.setRange(0, 100000)
                w.setValue(v)
            elif isinstance(v, float):
                w = QDoubleSpinBox()
                w.setRange(0, 100000)
                w.setDecimals(2)
                w.setValue(v)
            else:
                w = QLineEdit(str(v))
            self._w[k] = w
            lay.addRow(k.replace("_", " ").capitalize(), w)
        if not self._w:
            lay.addRow(QLabel("This scanner has no settings."))

    def config(self) -> dict:
        cfg = dict(self._default)
        for k, w in self._w.items():
            if isinstance(w, QCheckBox):
                cfg[k] = w.isChecked()
            elif isinstance(w, QLineEdit):
                cfg[k] = w.text()
            else:
                cfg[k] = w.value()
        if "show_table" in cfg:
            cfg["show_table"] = False     # never print a Rich table from the GUI
        return cfg


class ScanScreen(QWidget):
    finished = Signal(dict)        # one run -> Results
    finished_many = Signal(list)   # run-all -> History

    def __init__(self, on_status, ensure_fresh=None):
        super().__init__()
        self._status = on_status
        # ensure_fresh(symbols, label, then): sync stale prices of the universe first, then run
        self._ensure_fresh = ensure_fresh or (lambda _syms, _label, then: then())
        self._infos: list[dict] = []
        self._forms: dict[str, QWidget] = {}
        self._form_sig: list = []
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        t = QLabel("Scan")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        top = QFormLayout()
        top.setSpacing(12)
        self.scanner = QComboBox()
        self.universe = QComboBox()
        top.addRow("Scanner", self.scanner)
        self.desc = QLabel("")
        self.desc.setObjectName("dim")
        self.desc.setWordWrap(True)
        top.addRow("", self.desc)
        top.addRow("Stock universe", self.universe)
        root.addLayout(top)

        self.box = QGroupBox("Scanner settings")
        self.box_lay = QVBoxLayout(self.box)
        self.forms = QStackedWidget()
        self.box_lay.addWidget(self.forms)
        root.addWidget(self.box)

        row = QHBoxLayout()
        self.run_btn = QPushButton("▶  Run scan   ⌘R")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self._run)
        self.all_btn = QPushButton("Run all scanners")
        self.all_btn.clicked.connect(self._run_all)
        row.addWidget(self.run_btn)
        row.addWidget(self.all_btn)
        row.addStretch()
        root.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setStyleSheet("QProgressBar{background:#1F232C;border:none;border-radius:3px}"
                               "QProgressBar::chunk{background:#2962FF;border-radius:3px}")
        self.bar.hide()
        root.addWidget(self.bar)
        self.msg = QLabel("")
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        root.addWidget(self.msg)
        root.addStretch()

        self.scanner.currentIndexChanged.connect(self._scanner_changed)
        self.scanner.activated.connect(lambda _i: user_prefs.set("last_scanner", self.scanner.currentData()))
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self._run)
        self.reload()

    # ------------------------------------------------------------------
    def reload(self) -> None:
        keep = self.scanner.currentData()
        self._infos = services.scanner_info()
        self.scanner.blockSignals(True)
        self.scanner.clear()
        for i in self._infos:
            self.scanner.addItem(i["name"], i["id"])
        self.scanner.blockSignals(False)
        cur = self.universe.currentData()
        self.universe.clear()
        for label, key in services.universe_choices():
            self.universe.addItem(label, key)
        want = cur or user_prefs.get("last_universe") or user_prefs.get("default_universe")
        self.universe.setCurrentIndex(max(self.universe.findData(want), 0))
        last = user_prefs.get("last_scanner")
        self.select_scanner(keep or (last if self.scanner.findData(last) >= 0 else None) or (self._infos[0]["id"] if self._infos else None))

    def select_scanner(self, scanner_id: str | None) -> None:
        i = self.scanner.findData(scanner_id)
        self.scanner.setCurrentIndex(max(i, 0))
        self._scanner_changed()

    def _scanner_changed(self) -> None:
        if not self._infos:
            return
        info = self._infos[max(self.scanner.currentIndex(), 0)]
        self.desc.setText(f"{info['description']}  ·  needs ≥ {info['required_days']} sessions of history")
        form = self._forms.get(info["id"])
        if form is None:
            cfg = info["default_config"]
            form = DateRangeForm(cfg) if info["id"] == "date_range_comparison" and cfg.get("conditions") \
                else GenericForm(cfg)
            self._forms[info["id"]] = form
            self.forms.addWidget(form)
        self.forms.setCurrentWidget(form)

    @property
    def _form(self):
        return self.forms.currentWidget()

    # ------------------------------------------------------------------
    def _busy(self, on: bool, text: str = "") -> None:
        self.run_btn.setEnabled(not on)
        self.all_btn.setEnabled(not on)
        self.bar.setVisible(on)
        if on:
            self.bar.setRange(0, 0)
        self.msg.setText(text)
        self._status(text or "Ready")

    def _run(self) -> None:
        if not self.run_btn.isEnabled() or not self._infos or self._form is None:
            return
        sid, uni = self.scanner.currentData(), self.universe.currentData()
        try:
            cfg = self._form.config()
        except ValueError:
            self.msg.setText("Check the settings: a number field is not valid.")
            return
        if not uni.startswith("file:"):
            user_prefs.set("last_universe", uni)
        label = f"Running {self.scanner.currentText()} on {self.universe.currentText()}…"

        def go():
            self._busy(True, label)
            run_task(lambda p: services.run_scanner(sid, uni, cfg, p), on_done=self._done, on_error=self._fail)
        self._fresh_then(uni, go)

    def _fresh_then(self, uni: str, go) -> None:
        """Bring the universe's prices up to date (stale symbols only), then start the scan."""
        self._busy(True, "Checking prices are up to date…")
        try:
            symbols = services.resolve_symbols(uni)
        except Exception:
            symbols = []
        self._ensure_fresh(symbols, "Updating prices before scan", go)

    def _run_all(self) -> None:
        if not self.all_btn.isEnabled():
            return
        uni = self.universe.currentData()

        def go():
            self._busy(True, "Running all scanners…")
            run_task(lambda p: services.run_all_scanners(uni, p), on_done=self._done_many,
                     on_error=self._fail,
                     on_progress=lambda c, t, n: self.msg.setText(f"Running {n}… ({c}/{t})"))
        self._fresh_then(uni, go)

    def _done(self, run: dict) -> None:
        if run["status"] in ("failed", "skipped") or run["errors"]:
            self._busy(False, f"{run['status'].title()}: " + "; ".join(run["errors"][:2]))
            if run["status"] == "failed":
                return
        else:
            self._busy(False, f"Done — {run['matched']} matches in {run['duration']:.1f}s")
        self.finished.emit(run)

    def _done_many(self, runs: list) -> None:
        self._busy(False, "Done — " + ", ".join(f"{r['scanner_name']}: {r['matched']}" for r in runs))
        self.finished_many.emit(runs)

    def _fail(self, err: str) -> None:
        self._busy(False, "Scan failed: " + err.splitlines()[0])
