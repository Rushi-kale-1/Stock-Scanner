"""
ui/chart.py
===========
TradingView-style candlestick charts (pyqtgraph) in the app's dark theme.

Interaction (per chart)
-----------------------
- Mouse wheel / trackpad scroll : zoom in and out around the cursor
- Click + drag                  : pan back and forth in time
- Double-click                  : reset to the default view
- Range buttons (1M … All)      : jump to a period, like TradingView's bottom bar
- Crosshair + OHLC legend       : follows the mouse
- ← / →                         : pan the charts by a few bars
- ↑ / ↓                         : previous / next stock in the results list

ChartPanel can show 1-3 charts of the same ticker on different timeframes
(Daily / Weekly / Monthly) and can live in its own window (ChartWindow).
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPicture, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSplitter,
    QVBoxLayout, QWidget,
)

from config import user_prefs
from ui import theme

pg.setConfigOptions(antialias=False, background=theme.BG_PANEL, foreground=theme.TEXT_DIM)

TIMEFRAMES = [("Daily", "D"), ("Weekly", "W"), ("Monthly", "M")]
LAYOUTS = [("1 chart", 1, Qt.Orientation.Horizontal),
           ("2 charts · side by side", 2, Qt.Orientation.Horizontal),
           ("2 charts · stacked", 2, Qt.Orientation.Vertical),
           ("3 charts", 3, Qt.Orientation.Horizontal)]
DEFAULT_TFS = ["D", "W", "M"]
RANGES = [("1M", 30), ("3M", 91), ("6M", 182), ("1Y", 365), ("3Y", 1095), ("All", None)]
DEFAULT_RANGE_DAYS = {"D": 365, "W": 1095, "M": None}


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def resample(d: dict, tf: str) -> pd.DataFrame:
    """Daily OHLCV dict -> DataFrame at the requested timeframe."""
    df = pd.DataFrame({k: d[k] for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(d["dates"]))
    df = df.apply(pd.to_numeric, errors="coerce").dropna(subset=["open", "high", "low", "close"])
    if tf == "D" or df.empty:
        return df
    key = df.index.to_period("W-FRI" if tf == "W" else "M")
    g = df.groupby(key)
    out = g.agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                close=("close", "last"), volume=("volume", "sum"))
    out.index = df.index.to_series().groupby(key).last().values   # last trading day of each bar
    return out


class _Candles(pg.GraphicsObject):
    def __init__(self, o, h, l, c):
        super().__init__()
        self.pic = QPicture()
        p = QPainter(self.pic)
        w = 0.34
        up, dn = pg.mkColor(theme.UP), pg.mkColor(theme.DOWN)
        for x in range(len(o)):
            col = up if c[x] >= o[x] else dn
            p.setPen(pg.mkPen(col))
            p.setBrush(pg.mkBrush(col))
            p.drawLine(QPointF(x, l[x]), QPointF(x, h[x]))
            p.drawRect(QRectF(x - w, o[x], w * 2, c[x] - o[x]))
        p.end()
        self._rect = QRectF(self.pic.boundingRect())

    def paint(self, p, *_):
        p.drawPicture(0, 0, self.pic)

    def boundingRect(self):
        return self._rect


class _DateAxis(pg.AxisItem):
    """Bottom axis that shows dates for bar indexes."""

    def __init__(self):
        super().__init__(orientation="bottom")
        self.dates: list = []
        self.tf = "D"

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            i = int(round(v))
            if 0 <= i < len(self.dates):
                d = self.dates[i]
                if self.tf == "M":
                    out.append(d.strftime("%b %Y") if spacing < 12 else d.strftime("%Y"))
                else:
                    out.append(d.strftime("%Y") if spacing >= 200 else
                               d.strftime("%b %Y") if (spacing >= 40 or self.tf == "W") else d.strftime("%d %b"))
            else:
                out.append("")
        return out


class _VolAxis(pg.AxisItem):
    """Right-hand volume axis: 2.5M / 40K instead of 2.5e+06."""

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            out.append(f"{v/1e7:g}Cr" if v >= 1e7 else f"{v/1e5:g}L" if v >= 1e5 else f"{v/1e3:g}K" if v >= 1e3 else f"{v:g}")
        return out


def _sma(vals: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(vals), np.nan)
    if len(vals) >= n:
        cs = np.cumsum(np.insert(vals, 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


# ---------------------------------------------------------------------------
# One chart
# ---------------------------------------------------------------------------

class ChartView(QWidget):
    def __init__(self, tf: str = "D"):
        super().__init__()
        self.tf = tf
        self._df: pd.DataFrame | None = None
        self._daily: dict | None = None
        self._items: list = []
        self._block = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.tf_combo = QComboBox()
        self.tf_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, key in TIMEFRAMES:
            self.tf_combo.addItem(label, key)
        self.tf_combo.setCurrentIndex(self.tf_combo.findData(tf))
        self.tf_combo.currentIndexChanged.connect(self._tf_changed)
        bar.addWidget(self.tf_combo)
        for label, days in RANGES:
            b = QPushButton(label)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFixedWidth(40)
            b.setStyleSheet("padding:4px 0;")
            b.clicked.connect(lambda _=False, d=days: self.show_range(d))
            bar.addWidget(b)
        reset = QPushButton("⟲")
        reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        reset.setToolTip("Reset view (or double-click the chart)")
        reset.setFixedWidth(34)
        reset.setStyleSheet("padding:4px 0;")
        reset.clicked.connect(self.reset_view)
        bar.addWidget(reset)
        bar.addStretch()
        lay.addLayout(bar)

        self.legend = QLabel("")
        self.legend.setFont(theme.mono_font(11))
        self.legend.setMinimumHeight(18)
        lay.addWidget(self.legend)

        self.glw = pg.GraphicsLayoutWidget()
        lay.addWidget(self.glw, 1)
        self.axis = _DateAxis()
        self.price = self.glw.addPlot(row=0, col=0)
        self.vol = self.glw.addPlot(row=1, col=0, axisItems={"bottom": self.axis, "right": _VolAxis(orientation="right")})
        self.glw.ci.layout.setRowStretchFactor(0, 5)
        self.glw.ci.layout.setRowStretchFactor(1, 1)
        self.glw.ci.layout.setSpacing(2)
        for p in (self.price, self.vol):
            p.setMenuEnabled(False)
            p.showGrid(x=False, y=True, alpha=0.15)
            p.hideAxis("left")
            p.showAxis("right")
            p.getAxis("right").setWidth(64)
            p.setMouseEnabled(x=True, y=False)   # wheel zooms time, drag pans time
            p.vb.disableAutoRange()
            p.hideButtons()
        self.price.getAxis("bottom").setStyle(showValues=False)
        self.vol.setXLink(self.price)
        self.price.vb.sigXRangeChanged.connect(self._fit_y)

        dash = pg.mkPen(theme.TEXT_DIM, width=1, style=Qt.PenStyle.DashLine)
        self.vline = pg.InfiniteLine(angle=90, movable=False, pen=dash)
        self.vline2 = pg.InfiniteLine(angle=90, movable=False, pen=dash)
        self.hline = pg.InfiniteLine(angle=0, movable=False, pen=dash)
        self.price.addItem(self.vline, ignoreBounds=True)
        self.price.addItem(self.hline, ignoreBounds=True)
        self.vol.addItem(self.vline2, ignoreBounds=True)
        for ln in (self.vline, self.vline2, self.hline):
            ln.hide()
        self._proxy = pg.SignalProxy(self.glw.scene().sigMouseMoved, rateLimit=60, slot=self._mouse_moved)
        self.glw.scene().sigMouseClicked.connect(self._clicked)

    # -- data ---------------------------------------------------------------
    def set_data(self, daily: dict) -> None:
        self._daily = daily
        self._load()

    def clear(self) -> None:
        self._daily, self._df = None, None
        self._clear_items()
        self.legend.setText("")

    def _clear_items(self) -> None:
        for it in self._items:
            for p in (self.price, self.vol):
                if it in p.items:
                    p.removeItem(it)
        self._items = []

    def _tf_changed(self) -> None:
        self.tf = self.tf_combo.currentData()
        self._load()

    def _load(self) -> None:
        self._clear_items()
        if not self._daily or not self._daily["dates"]:
            self._df = None
            self.legend.setText("No price data")
            return
        df = self._df = resample(self._daily, self.tf)
        if df.empty:
            return
        o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        v = df["volume"].to_numpy(float)
        self._o, self._h, self._l, self._c, self._v = o, h, l, c, v
        self.axis.dates = list(df.index.to_pydatetime())
        self.axis.tf = self.tf
        n = len(df)

        candles = _Candles(o, h, l, c)
        self.price.addItem(candles)
        self._items.append(candles)
        xs = np.arange(n)
        for per, col in ((50, "#F5A524"), (200, "#B388FF")):
            ys = _sma(c, per)
            if not np.all(np.isnan(ys)):
                line = pg.PlotDataItem(xs, ys, pen=pg.mkPen(col, width=1.2), connect="finite")
                self.price.addItem(line)
                self._items.append(line)
        brushes = [pg.mkBrush(theme.UP if c[i] >= o[i] else theme.DOWN) for i in range(n)]
        bars = pg.BarGraphItem(x=xs, height=v, width=0.7, brushes=brushes, pen=None)
        self.vol.addItem(bars)
        self._items.append(bars)

        self.price.vb.setLimits(xMin=-8, xMax=n + 20, minXRange=8, maxXRange=n + 30)
        self.vol.vb.setLimits(xMin=-8, xMax=n + 20)
        self.show_range(DEFAULT_RANGE_DAYS[self.tf])
        self._legend_at(n - 1)

    # -- view control ---------------------------------------------------------
    def show_range(self, days: int | None) -> None:
        if self._df is None or self._df.empty:
            return
        n = len(self._df)
        if days is None:
            start = 0
        else:
            cutoff = np.datetime64(self._df.index[-1] - timedelta(days=days))
            start = int(np.searchsorted(self._df.index.values, cutoff))
        self.price.setXRange(max(start - 1, -2), n + 2, padding=0)
        self._fit_y()

    def reset_view(self) -> None:
        self.show_range(DEFAULT_RANGE_DAYS[self.tf])

    def pan(self, bars: int) -> None:
        if self._df is None:
            return
        x0, x1 = self.price.viewRange()[0]
        self.price.setXRange(x0 + bars, x1 + bars, padding=0)

    def _fit_y(self, *_) -> None:
        """Keep the price/volume scales fitted to whatever is visible."""
        if self._df is None or self._block:
            return
        n = len(self._df)
        x0, x1 = self.price.viewRange()[0]
        lo, hi = max(0, int(x0)), min(n, int(x1) + 2)
        if hi <= lo:
            return
        ymin, ymax = float(self._l[lo:hi].min()), float(self._h[lo:hi].max())
        pad = (ymax - ymin) * 0.08 or ymax * 0.02 or 1
        self._block = True
        self.price.setYRange(ymin - pad, ymax + pad, padding=0)
        self.vol.setYRange(0, float(self._v[lo:hi].max()) * 1.15 or 1, padding=0)
        self._block = False

    # -- crosshair / legend -----------------------------------------------------
    def _mouse_moved(self, evt) -> None:
        if self._df is None:
            return
        pos = evt[0]
        in_price = self.price.sceneBoundingRect().contains(pos)
        in_vol = self.vol.sceneBoundingRect().contains(pos)
        if not (in_price or in_vol):
            for ln in (self.vline, self.vline2, self.hline):
                ln.hide()
            return
        vb = self.price.vb if in_price else self.vol.vb
        pt = vb.mapSceneToView(pos)
        i = int(round(pt.x()))
        if not 0 <= i < len(self._df):
            return
        self.vline.setPos(i)
        self.vline2.setPos(i)
        self.vline.show()
        self.vline2.show()
        if in_price:
            self.hline.setPos(pt.y())
            self.hline.show()
        else:
            self.hline.hide()
        self._legend_at(i)

    def _legend_at(self, i: int) -> None:
        if self._df is None or not 0 <= i < len(self._df):
            return
        o, h, l, c, v = self._o[i], self._h[i], self._l[i], self._c[i], self._v[i]
        prev = self._c[i - 1] if i > 0 else None
        chg = (c / prev - 1) * 100 if prev else 0.0
        col = theme.UP if c >= o else theme.DOWN
        d = self._df.index[i].strftime("%d %b %Y")
        vol = f"{v/1e5:,.2f}L" if v >= 1e5 else f"{v:,.0f}"
        self.legend.setText(
            f"<span style='color:{theme.TEXT_DIM}'>{d}</span> &nbsp; "
            f"O <span style='color:{col}'>{o:,.2f}</span> &nbsp;H <span style='color:{col}'>{h:,.2f}</span> &nbsp;"
            f"L <span style='color:{col}'>{l:,.2f}</span> &nbsp;C <span style='color:{col}'>{c:,.2f}</span> &nbsp;"
            f"<span style='color:{col}'>{theme.fmt_pct(chg)}</span> &nbsp;"
            f"<span style='color:{theme.TEXT_DIM}'>Vol {vol}</span>")

    def _clicked(self, ev) -> None:
        self.setFocus()
        if ev.double() and self.price.sceneBoundingRect().united(self.vol.sceneBoundingRect()).contains(ev.scenePos()):
            self.reset_view()


# ---------------------------------------------------------------------------
# Panel: title + layout switch + 1-3 charts
# ---------------------------------------------------------------------------

class ChartPanel(QWidget):
    step_requested = Signal(int)     # -1 = previous ticker, +1 = next
    pop_out_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._daily: dict | None = None
        self._views: list[ChartView] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel("Select a stock to see its chart")
        self.title.setObjectName("sectionTitle")
        self.sub = QLabel("")
        self.sub.setObjectName("dim")
        col.addWidget(self.title)
        col.addWidget(self.sub)
        head.addLayout(col, 1)
        self.layout_combo = QComboBox()
        self.layout_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, *_ in LAYOUTS:
            self.layout_combo.addItem(label)
        self.layout_combo.setToolTip("Chart layout: same ticker, different timeframes")
        head.addWidget(self.layout_combo)
        self.pop_btn = QPushButton("⧉  Pop out")
        self.pop_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pop_btn.setToolTip("Open the chart in its own window")
        self.pop_btn.clicked.connect(self.pop_out_requested.emit)
        head.addWidget(self.pop_btn)
        lay.addLayout(head)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        lay.addWidget(self.splitter, 1)
        self._pool = [ChartView(tf) for tf in DEFAULT_TFS]
        for v in self._pool:
            v.hide()
            self.splitter.addWidget(v)

        try:
            idx = int(user_prefs.get("chart_layout") or 0)
        except (TypeError, ValueError):
            idx = 0
        self.layout_combo.setCurrentIndex(min(max(idx, 0), len(LAYOUTS) - 1))
        self.layout_combo.currentIndexChanged.connect(self._layout_changed)
        self._build()

        # ↑ ↓ change ticker, ← → pan. Scoped to this widget so tables keep their own keys.
        for key, fn in (("Up", lambda: self.step_requested.emit(-1)),
                        ("Down", lambda: self.step_requested.emit(1)),
                        ("Left", lambda: self._pan(-10)), ("Right", lambda: self._pan(10)),
                        ("Shift+Left", lambda: self._pan(-50)), ("Shift+Right", lambda: self._pan(50))):
            QShortcut(QKeySequence(key), self, activated=fn,
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def _pan(self, bars: int) -> None:
        for v in self._views:
            v.pan(bars)

    def _build(self) -> None:
        """Show the first n pooled charts. Views are hidden, never deleted."""
        _, n, orient = LAYOUTS[self.layout_combo.currentIndex()]
        self.splitter.setOrientation(orient)
        for i, v in enumerate(self._pool):
            if i < n:
                newly = v.isHidden()
                v.show()
                if newly and self._daily:
                    v.set_data(self._daily)
                self.splitter.setStretchFactor(i, 1)
            else:
                v.hide()
        self._views = self._pool[:n]

    def _layout_changed(self, idx: int) -> None:
        user_prefs.set("chart_layout", idx)
        self._build()

    def set_popped(self, popped: bool) -> None:
        self.pop_btn.setVisible(not popped)

    def clear(self, msg: str = "No price data") -> None:
        self._daily = None
        for v in self._views:
            v.clear()
        self.sub.setText(msg)

    def show_data(self, d: dict, name: str = "") -> None:
        self._daily = d
        self.title.setText(f"{theme.clean_symbol(d['symbol'])}  {name}".strip())
        if not d["dates"]:
            self.clear("No price data for this symbol")
            return
        last = d["close"][-1]
        prev = d["close"][-2] if len(d["close"]) > 1 else None
        chg = (last / prev - 1) * 100 if prev else 0
        self.sub.setText(f"{theme.fmt_price(last)}   {theme.fmt_pct(chg)}   ·   {d['dates'][-1]}"
                         f"   ·   scroll = zoom · drag = pan · double-click = reset · ↑↓ = next stock")
        for v in self._views:
            v.set_data(d)


class ChartWindow(QMainWindow):
    """Detached chart window. Reused for every pop-out; hands the panel back on close."""
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Chart")
        self.setObjectName("chartWindow")
        self.setStyleSheet(f"QMainWindow#chartWindow {{ background: {theme.BG_APP}; }}")
        self.resize(1280, 760)
        self._panel: ChartPanel | None = None

    def adopt(self, panel: ChartPanel) -> None:
        self._panel = panel
        self.setCentralWidget(panel)
        panel.set_popped(True)
        panel.show()

    def release(self) -> ChartPanel:
        panel = self.takeCentralWidget()
        self._panel = None
        return panel

    def closeEvent(self, ev) -> None:
        self.closed.emit()
        super().closeEvent(ev)
