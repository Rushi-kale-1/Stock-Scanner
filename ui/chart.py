"""
ui/chart.py
===========
TradingView-style charts (pyqtgraph) in the app's dark theme.

Interaction (per chart)
-----------------------
- Mouse wheel / trackpad scroll : zoom in and out around the cursor
- Click + drag                  : pan back and forth in time
- Double-click                  : reset to the default view
- 1M … All buttons              : jump to a period
- Crosshair + OHLC / MA legend  : follows the mouse
- ← / →                         : pan by a few bars        ↑ / ↓ : previous / next stock

Chart types : candles, hollow candles, OHLC bars, Heikin Ashi, line, area
Indicators  : moving averages (SMA/EMA) per timeframe, plus a volume MA
Layouts     : 1-3 charts of the same ticker on Daily / Weekly / Monthly
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPicture, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

from config import user_prefs
from ui import theme, watchlist
from ui.chart_settings import MAX_MAS, settings
from ui.indicators import IndicatorsDialog

pg.setConfigOptions(antialias=False, background=theme.BG_PANEL, foreground=theme.TEXT_DIM)

TIMEFRAMES = [("Daily", "D"), ("Weekly", "W"), ("Monthly", "M")]
TF_LABEL = dict((k, l) for l, k in TIMEFRAMES)
CHART_TYPES = [("Candles", "candles"), ("Hollow candles", "hollow"), ("OHLC bars", "bars"),
               ("Heikin Ashi", "ha"), ("Line", "line"), ("Area", "area")]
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


def sma(vals: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(vals), np.nan)
    if 0 < n <= len(vals):
        cs = np.cumsum(np.insert(np.nan_to_num(vals), 0, 0.0))
        out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


def ema(vals: np.ndarray, n: int) -> np.ndarray:
    out = pd.Series(vals).ewm(span=n, adjust=False, min_periods=n).mean().to_numpy()
    return out


def moving_average(vals: np.ndarray, kind: str, n: int) -> np.ndarray:
    return ema(vals, n) if kind == "EMA" else sma(vals, n)


def heikin_ashi(o, h, l, c):
    hc = (o + h + l + c) / 4
    ho = np.empty_like(o)
    ho[0] = (o[0] + c[0]) / 2
    for i in range(1, len(o)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    return ho, np.maximum.reduce([h, ho, hc]), np.minimum.reduce([l, ho, hc]), hc


# ---------------------------------------------------------------------------
# Graphics items
# ---------------------------------------------------------------------------

class _Candles(pg.GraphicsObject):
    def __init__(self, o, h, l, c, hollow: bool = False):
        super().__init__()
        self.pic = QPicture()
        p = QPainter(self.pic)
        w = 0.34
        up, dn = pg.mkColor(theme.UP), pg.mkColor(theme.DOWN)
        for x in range(len(o)):
            is_up = c[x] >= o[x]
            col = up if is_up else dn
            p.setPen(pg.mkPen(col, width=1, cosmetic=True))
            p.setBrush(Qt.BrushStyle.NoBrush if (hollow and is_up) else pg.mkBrush(col))
            p.drawLine(QPointF(x, l[x]), QPointF(x, h[x]))
            p.drawRect(QRectF(x - w, o[x], w * 2, c[x] - o[x]))
        p.end()
        self._rect = QRectF(self.pic.boundingRect())

    def paint(self, p, *_):
        p.drawPicture(0, 0, self.pic)

    def boundingRect(self):
        return self._rect


class _OhlcBars(pg.GraphicsObject):
    def __init__(self, o, h, l, c):
        super().__init__()
        self.pic = QPicture()
        p = QPainter(self.pic)
        t = 0.4
        up, dn = pg.mkColor(theme.UP), pg.mkColor(theme.DOWN)
        for x in range(len(o)):
            p.setPen(pg.mkPen(up if c[x] >= o[x] else dn, width=1, cosmetic=True))
            p.drawLine(QPointF(x, l[x]), QPointF(x, h[x]))
            p.drawLine(QPointF(x - t, o[x]), QPointF(x, o[x]))      # open tick (left)
            p.drawLine(QPointF(x, c[x]), QPointF(x + t, c[x]))      # close tick (right)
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
    """Right-hand volume axis: 5L / 1Cr instead of 5e+06."""

    def tickStrings(self, values, scale, spacing):
        return [f"{v/1e7:g}Cr" if v >= 1e7 else f"{v/1e5:g}L" if v >= 1e5
                else f"{v/1e3:g}K" if v >= 1e3 else f"{v:g}" for v in values]


def _flex_label(lb: QLabel) -> QLabel:
    """Long text must be clipped, never allowed to widen the window."""
    lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    lb.setMinimumWidth(0)
    return lb


def _small_btn(text: str, width: int | None = None, tip: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setStyleSheet("padding:4px 8px;")
    if width:
        b.setFixedWidth(width)
    if tip:
        b.setToolTip(tip)
    return b


# ---------------------------------------------------------------------------
# One chart
# ---------------------------------------------------------------------------

class ChartView(QWidget):
    tf_changed = Signal()

    def __init__(self, tf: str = "D"):
        super().__init__()
        self.tf = tf
        self._df: pd.DataFrame | None = None
        self._daily: dict | None = None
        self._items: list = []
        self._ma_series: list[tuple[str, str, np.ndarray]] = []
        self._block = False
        self._dialog: IndicatorsDialog | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.tf_combo = QComboBox()
        self.type_combo = QComboBox()
        for c in (self.tf_combo, self.type_combo):
            c.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, key in TIMEFRAMES:
            self.tf_combo.addItem(label, key)
        for label, key in CHART_TYPES:
            self.type_combo.addItem(label, key)
        self.tf_combo.setCurrentIndex(self.tf_combo.findData(tf))
        self.type_combo.setToolTip("Chart type")
        self.tf_combo.setToolTip("Timeframe")
        self.tf_combo.currentIndexChanged.connect(self._tf_changed)
        self.type_combo.currentIndexChanged.connect(self._type_changed)
        self.fx = _small_btn("ƒx  Indicators", tip="Moving averages")
        self.fx.clicked.connect(self._open_indicators)
        reset = _small_btn("⟲", 34, "Reset view (or double-click the chart)")
        reset.clicked.connect(self.reset_view)
        for w in (self.tf_combo, self.type_combo, self.fx, reset):
            bar.addWidget(w)
        bar.addStretch()
        lay.addLayout(bar)

        self._chips: list[QPushButton] = []
        self._chip_cfg: list[tuple[str, int]] = []      # ("mas", index) | ("vol", 0) per visible chip
        chips_box = QWidget()
        chips_row = QHBoxLayout(chips_box)
        chips_row.setSpacing(2)
        chips_row.setContentsMargins(0, 0, 0, 0)
        for _ in range(MAX_MAS + 1):
            b = QPushButton()
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.hide()
            b.clicked.connect(lambda _=False, btn=b: self._toggle_chip(btn))
            chips_row.addWidget(b)
            self._chips.append(b)
        chips_row.addStretch()
        chips_scroll = QScrollArea()                    # keeps a long chip row from widening the window
        chips_scroll.setWidget(chips_box)
        chips_scroll.setWidgetResizable(True)
        chips_scroll.setFrameShape(QFrame.Shape.NoFrame)
        chips_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chips_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        chips_scroll.setFixedHeight(30)
        chips_scroll.setStyleSheet("QScrollArea{background:transparent;} QScrollBar:horizontal{height:6px;}")
        self.legend = QLabel("")
        self.legend.setFont(theme.mono_font(11))
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setMinimumHeight(18)
        _flex_label(self.legend)
        lay.addWidget(self.legend)
        lay.addWidget(chips_scroll)

        self.glw = pg.GraphicsLayoutWidget()
        lay.addWidget(self.glw, 1)
        self.axis = _DateAxis()
        self.price = self.glw.addPlot(row=0, col=0)
        self.vol = self.glw.addPlot(row=1, col=0, axisItems={"bottom": self.axis,
                                                              "right": _VolAxis(orientation="right")})
        self.glw.ci.layout.setRowStretchFactor(0, 4)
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

        rbar = QHBoxLayout()
        rbar.setSpacing(3)
        for label, days in RANGES:
            b = _small_btn(label, 38)
            b.clicked.connect(lambda _=False, d=days: self.show_range(d))
            rbar.addWidget(b)
        rbar.addStretch()
        lay.addLayout(rbar)

        dash = pg.mkPen(theme.TEXT_DIM, width=1, style=Qt.PenStyle.DashLine)
        self.vline = pg.InfiniteLine(angle=90, movable=False, pen=dash)
        self.vline2 = pg.InfiniteLine(angle=90, movable=False, pen=dash)
        self.hline = pg.InfiniteLine(angle=0, movable=False, pen=dash)
        self.price.addItem(self.vline, ignoreBounds=True)
        self.price.addItem(self.hline, ignoreBounds=True)
        self.vol.addItem(self.vline2, ignoreBounds=True)
        # Date tag: sits on the vertical line, at the bottom of the price pane (just above volume)
        self.date_tag = pg.TextItem(anchor=(0.5, 1.0), color=theme.TEXT, fill=pg.mkBrush(theme.ACCENT),
                                    border=pg.mkPen(theme.ACCENT))
        self.date_tag.setZValue(50)
        self.price.addItem(self.date_tag, ignoreBounds=True)
        for ln in (self.vline, self.vline2, self.hline, self.date_tag):
            ln.hide()
        self._proxy = pg.SignalProxy(self.glw.scene().sigMouseMoved, rateLimit=60, slot=self._mouse_moved)
        self.glw.scene().sigMouseClicked.connect(self._clicked)
        settings.changed.connect(self._on_settings)
        self._sync_controls()

    def minimumSizeHint(self) -> QSize:
        return QSize(280, 240)

    # -- controls ------------------------------------------------------------
    def _sync_controls(self) -> None:
        self.type_combo.blockSignals(True)
        self.type_combo.setCurrentIndex(max(self.type_combo.findData(settings.get(self.tf)["type"]), 0))
        self.type_combo.blockSignals(False)

    def _tf_changed(self) -> None:
        self.tf = self.tf_combo.currentData()
        self._sync_controls()
        self._load()
        self.tf_changed.emit()

    def _type_changed(self) -> None:
        settings.set_type(self.tf, self.type_combo.currentData())

    def _on_settings(self, tf: str) -> None:
        if tf == self.tf:
            self._sync_controls()
            self._render()

    def _toggle_chip(self, btn: QPushButton) -> None:
        idx = self._chips.index(btn)
        if idx >= len(self._chip_cfg):
            return
        kind, i = self._chip_cfg[idx]
        cfg = settings.get(self.tf)
        item = cfg["mas"][i] if kind == "mas" else cfg["vol_ma"]
        item["on"] = not item["on"]
        settings.set(self.tf, cfg)

    def _refresh_chips(self, i: int | None = None) -> None:
        """One chip per configured line: eye icon toggles it, text shows name + value at the cursor."""
        cfg = settings.get(self.tf)
        entries = [("mas", k, m) for k, m in enumerate(cfg["mas"])] + [("vol", 0, cfg["vol_ma"])]
        self._chip_cfg = [(k, j) for k, j, _ in entries]
        series = {id_: ys for id_, (_, _, ys) in enumerate(self._ma_series)}
        shown = 0
        for btn, (kind, j, m) in zip(self._chips, entries):
            name = f"{'Vol ' if kind == 'vol' else ''}{m['kind']} {m['period']}"
            val = ""
            if m["on"] and self._df is not None and i is not None:
                ys = moving_average(self._v if kind == "vol" else self._c, m["kind"], m["period"])
                if 0 <= i < len(ys) and not np.isnan(ys[i]):
                    v = ys[i]
                    val = f"  {v/1e5:,.2f}L" if (kind == "vol" and v >= 1e5) else f"  {v:,.2f}" if kind != "vol" else f"  {v:,.0f}"
            on = m["on"]
            btn.setText(f"{'👁' if on else '◌'}  {name}{val}")
            col = m["color"] if on else theme.TEXT_DIM
            btn.setStyleSheet(f"QPushButton{{color:{col};border:none;padding:1px 6px;"
                              f"background:transparent;font-size:11px;{'' if on else 'text-decoration:line-through;'}}}"
                              f"QPushButton:hover{{background:{theme.BG_HOVER};border-radius:4px;}}")
            btn.setToolTip(("Hide " if on else "Show ") + name)
            btn.show()
            shown += 1
        for btn in self._chips[shown:]:
            btn.hide()

    def _open_indicators(self) -> None:
        if self._dialog is None:             # created once, then reused
            self._dialog = IndicatorsDialog(self)
        self._dialog.open_for(self.tf, TF_LABEL[self.tf])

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

    def _load(self) -> None:
        """Resample to this chart's timeframe, then draw and frame it."""
        self._clear_items()
        if not self._daily or not self._daily["dates"]:
            self._df = None
            self.legend.setText("No price data")
            return
        df = self._df = resample(self._daily, self.tf)
        if df.empty:
            return
        self._o, self._h, self._l, self._c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self._v = df["volume"].to_numpy(float)
        self._lo, self._hi = self._l, self._h      # until _render picks the chart type
        self.axis.dates = list(df.index.to_pydatetime())
        self.axis.tf = self.tf
        n = len(df)
        self.price.vb.setLimits(xMin=-8, xMax=n + 20, minXRange=8, maxXRange=n + 30)
        self.vol.vb.setLimits(xMin=-8, xMax=n + 20)
        self._render()
        self.show_range(DEFAULT_RANGE_DAYS[self.tf])
        self._legend_at(n - 1)

    def _render(self) -> None:
        """(Re)draw chart type + indicators without touching the zoom/pan position."""
        if self._df is None or self._df.empty:
            return
        self._clear_items()
        cfg = settings.get(self.tf)
        o, h, l, c, v = self._o, self._h, self._l, self._c, self._v
        n = len(o)
        xs = np.arange(n)
        kind = cfg["type"]

        if kind in ("candles", "hollow", "ha"):
            do, dh, dl, dc = heikin_ashi(o, h, l, c) if kind == "ha" else (o, h, l, c)
            item = _Candles(do, dh, dl, dc, hollow=(kind == "hollow"))
            self._lo, self._hi = dl, dh
        elif kind == "bars":
            item = _OhlcBars(o, h, l, c)
            self._lo, self._hi = l, h
        else:
            area = kind == "area"
            item = pg.PlotDataItem(xs, c, pen=pg.mkPen(theme.ACCENT, width=1.8),
                                   fillLevel=0 if area else None,
                                   brush=pg.mkBrush(QColor(41, 98, 255, 55)) if area else None)
            self._lo = self._hi = c
        self.price.addItem(item)
        self._items.append(item)

        self._ma_series = []
        for ma in cfg["mas"]:
            if not ma["on"]:
                continue
            ys = moving_average(c, ma["kind"], ma["period"])
            self._ma_series.append((f"{ma['kind']} {ma['period']}", ma["color"], ys))
            if not np.all(np.isnan(ys)):
                line = pg.PlotDataItem(xs, ys, pen=pg.mkPen(ma["color"], width=1.3), connect="finite")
                self.price.addItem(line)
                self._items.append(line)

        brushes = [pg.mkBrush(theme.UP if c[i] >= o[i] else theme.DOWN) for i in range(n)]
        bars = pg.BarGraphItem(x=xs, height=v, width=0.7, brushes=brushes, pen=None)
        self.vol.addItem(bars)
        self._items.append(bars)
        vm = cfg["vol_ma"]
        if vm["on"]:
            ys = moving_average(v, vm["kind"], vm["period"])
            self._vol_ma = (f"Vol {vm['kind']} {vm['period']}", vm["color"], ys)
            if not np.all(np.isnan(ys)):
                line = pg.PlotDataItem(xs, ys, pen=pg.mkPen(vm["color"], width=1.3), connect="finite")
                self.vol.addItem(line)
                self._items.append(line)
        else:
            self._vol_ma = None
        self._fit_y()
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
        ymin, ymax = float(np.nanmin(self._lo[lo:hi])), float(np.nanmax(self._hi[lo:hi]))
        pad = (ymax - ymin) * 0.08 or ymax * 0.02 or 1
        self._block = True
        self.price.setYRange(ymin - pad, ymax + pad, padding=0)
        vis = self._v[lo:hi]
        vmax = float(np.nanmax(vis))
        typical = float(np.nanpercentile(vis, 95)) * 1.8      # one huge spike shouldn't flatten every other bar
        self.vol.setYRange(0, (min(vmax, typical) if typical > 0 else vmax) * 1.1 or 1, padding=0)
        self._block = False

    # -- crosshair / legend -----------------------------------------------------
    def _mouse_moved(self, evt) -> None:
        if self._df is None:
            return
        pos = evt[0]
        in_price = self.price.sceneBoundingRect().contains(pos)
        in_vol = self.vol.sceneBoundingRect().contains(pos)
        if not (in_price or in_vol):
            for ln in (self.vline, self.vline2, self.hline, self.date_tag):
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
        fmt = "%b %Y" if self.tf == "M" else "%a %d %b %Y"
        self.date_tag.setText(self._df.index[i].strftime(fmt))
        self.date_tag.setPos(i, self.price.viewRange()[1][0])     # bottom edge of the price pane
        self.date_tag.show()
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
        dim = theme.TEXT_DIM
        line1 = (f"<span style='color:{dim}'>{d}</span> &nbsp; "
                 f"O <span style='color:{col}'>{o:,.2f}</span> &nbsp;H <span style='color:{col}'>{h:,.2f}</span> &nbsp;"
                 f"L <span style='color:{col}'>{l:,.2f}</span> &nbsp;C <span style='color:{col}'>{c:,.2f}</span> &nbsp;"
                 f"<span style='color:{col}'>{theme.fmt_pct(chg)}</span> &nbsp;"
                 f"<span style='color:{dim}'>Vol {vol}</span>")
        self.legend.setText(line1)
        self._refresh_chips(i)

    def _clicked(self, ev) -> None:
        self.setFocus()
        if ev.double() and self.price.sceneBoundingRect().united(self.vol.sceneBoundingRect()).contains(ev.scenePos()):
            self.reset_view()


# ---------------------------------------------------------------------------
# Panel: title + watchlist button + layout switch + 1-3 charts
# ---------------------------------------------------------------------------

class ChartPanel(QWidget):
    step_requested = Signal(int)     # -1 = previous ticker, +1 = next
    pop_out_requested = Signal()
    dock_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._daily: dict | None = None
        self._symbol: str | None = None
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
        _flex_label(self.title)
        _flex_label(self.sub)
        col.addWidget(self.title)
        col.addWidget(self.sub)
        head.addLayout(col, 1)

        self.watch_btn = _small_btn("+  Watchlist", tip="Add this stock to your watchlist")
        self.watch_btn.setEnabled(False)
        self.watch_btn.clicked.connect(self._toggle_watch)
        self.watch_more = _small_btn("▾", 28, "Choose a watchlist")
        self.watch_more.setStyleSheet("padding:4px 0;")
        self.watch_more.setEnabled(False)
        self.watch_more.clicked.connect(self._watch_menu)
        head.addWidget(self.watch_btn)
        head.addWidget(self.watch_more)

        self.layout_combo = QComboBox()
        self.layout_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, *_ in LAYOUTS:
            self.layout_combo.addItem(label)
        self.layout_combo.setToolTip("Chart layout: same ticker, different timeframes")
        head.addWidget(self.layout_combo)
        self.pop_btn = _small_btn("⧉  Pop out", tip="Open the chart in its own window")
        self.pop_btn.clicked.connect(self.pop_out_requested.emit)
        head.addWidget(self.pop_btn)
        self.dock_btn = _small_btn("⧉  Pop in", tip="Return the chart to the main window")
        self.dock_btn.clicked.connect(self.dock_requested.emit)
        self.dock_btn.hide()
        head.addWidget(self.dock_btn)
        lay.addLayout(head)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        lay.addWidget(self.splitter, 1)
        saved = user_prefs.get("chart_tfs")
        tfs = saved if isinstance(saved, list) and len(saved) == 3 and all(t in TF_LABEL for t in saved) else DEFAULT_TFS
        self._pool = [ChartView(tf) for tf in tfs]
        for v in self._pool:
            v.tf_changed.connect(self._save_tfs)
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
        watchlist.store.changed.connect(self._update_watch_btn)

        # ↑ ↓ change ticker, ← → pan. Scoped to this widget so tables keep their own keys.
        for key, fn in (("Up", lambda: self.step_requested.emit(-1)),
                        ("Down", lambda: self.step_requested.emit(1)),
                        ("Left", lambda: self._pan(-10)), ("Right", lambda: self._pan(10)),
                        ("Shift+Left", lambda: self._pan(-50)), ("Shift+Right", lambda: self._pan(50))):
            QShortcut(QKeySequence(key), self, activated=fn,
                      context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 300)

    # -- watchlist button -------------------------------------------------------
    def _update_watch_btn(self) -> None:
        sym = self._symbol
        self.watch_btn.setEnabled(bool(sym))
        self.watch_more.setEnabled(bool(sym))
        if sym and watchlist.store.in_any(sym):
            name = watchlist.store.active()
            here = watchlist.store.contains(sym)
            self.watch_btn.setText("★  In watchlist" if here else "★  In another list")
            self.watch_btn.setStyleSheet(f"padding:4px 8px; color:{theme.WARN};")
            self.watch_btn.setToolTip(f"Click to {'remove from' if here else 'add to'} “{name}”")
        else:
            self.watch_btn.setText("+  Watchlist")
            self.watch_btn.setStyleSheet("padding:4px 8px;")
            self.watch_btn.setToolTip(f"Add to “{watchlist.store.active()}”")

    def _toggle_watch(self) -> None:
        if self._symbol:
            watchlist.store.toggle(self._symbol)

    def _watch_menu(self) -> None:
        if not self._symbol:
            return
        menu = QMenu(self)
        for name in watchlist.names():
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(watchlist.store.contains(self._symbol, name))
            act.triggered.connect(lambda _=False, n=name: watchlist.store.toggle(self._symbol, n))
        menu.exec(self.watch_more.mapToGlobal(self.watch_more.rect().bottomLeft()))

    # -- layout ---------------------------------------------------------------
    def _save_tfs(self) -> None:
        user_prefs.set("chart_tfs", [v.tf for v in self._pool])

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
        self.dock_btn.setVisible(popped)

    # -- data -----------------------------------------------------------------
    def clear(self, msg: str = "No price data") -> None:
        self._daily, self._symbol = None, None
        for v in self._views:
            v.clear()
        self.sub.setText(msg)
        self._update_watch_btn()

    def show_data(self, d: dict, name: str = "") -> None:
        self._daily = d
        self._symbol = d["symbol"]
        self.title.setText(f"{theme.display_symbol(d['symbol'])}  {'' if name == theme.display_symbol(d['symbol']) else name}".strip())
        self._update_watch_btn()
        if not d["dates"]:
            for v in self._views:
                v.clear()
            self._daily = None
            self.sub.setText("No price data for this symbol yet. Run a Data update.")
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

    def adopt(self, panel: ChartPanel) -> None:
        self.setCentralWidget(panel)
        panel.set_popped(True)
        panel.show()

    def release(self) -> ChartPanel:
        return self.takeCentralWidget()

    def closeEvent(self, ev) -> None:
        self.closed.emit()
        super().closeEvent(ev)


# ---------------------------------------------------------------------------
# Host: a ChartPanel that can pop out into a window, and loads data itself
# ---------------------------------------------------------------------------

class ChartHost(QWidget):
    """Drop-in chart area: show_symbol(), pop-out/dock, ↑/↓ forwarded as step_requested."""
    step_requested = Signal(int)

    def __init__(self):
        super().__init__()
        from ui import services              # local import: keeps chart.py importable on its own
        from ui.workers import run_task
        self._services, self._run_task = services, run_task
        self.panel = ChartPanel()
        self.panel.step_requested.connect(self.step_requested.emit)
        self.panel.pop_out_requested.connect(self.pop_out)
        self.panel.dock_requested.connect(lambda: self._win_open and self._win.close())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.panel)
        self.placeholder = QWidget()
        pl = QVBoxLayout(self.placeholder)
        pl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg = QLabel("The chart is open in its own window.\nUse ↑ / ↓ there to move through the list.")
        msg.setObjectName("dim")
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        back = QPushButton("Bring chart back")
        back.clicked.connect(lambda: self._win_open and self._win.close())
        pl.addWidget(msg)
        pl.addWidget(back, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.placeholder)
        self.placeholder.hide()
        self._win: ChartWindow | None = None
        self._win_open = False
        self._req = 0
        self._pending: tuple[str, str] | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(60)       # holding ↑/↓ shouldn't fire a load per row
        self._debounce.timeout.connect(self._load)

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 300)

    def show_symbol(self, symbol: str, name: str = "") -> None:
        self._pending = (symbol, name)
        self._debounce.start()

    def clear(self, msg: str = "") -> None:
        self._pending = None
        self._req += 1
        self.panel.clear(msg)

    def _load(self) -> None:
        if not self._pending:
            return
        symbol, name = self._pending
        self._req += 1
        req = self._req
        if self._win_open:
            self._win.setWindowTitle(f"{theme.display_symbol(symbol)}  {name}")
        self._run_task(lambda _p: self._services.load_chart(symbol),
                       on_done=lambda d, n=name, q=req: q == self._req and self.panel.show_data(d, n))

    def pop_out(self) -> None:
        if self._win_open:
            self._win.raise_()
            return
        if self._win is None:                # created once, then reused (never deleted)
            self._win = ChartWindow()
            self._win.closed.connect(self.dock)
        self.layout().removeWidget(self.panel)
        self._win.adopt(self.panel)
        self._win_open = True
        self.placeholder.show()
        if self._pending:
            self._load()
        self._win.show()
        self._win.raise_()
        self.panel.setFocus()

    def dock(self) -> None:
        if not self._win_open:
            return
        self._win_open = False
        panel = self._win.release()
        panel.set_popped(False)
        self.layout().insertWidget(0, panel)
        panel.show()
        self.placeholder.hide()
