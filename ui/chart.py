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
RS          : Minervini RS rating (1-99, vs the Nifty 750 universe) in its own pane, latest value
              tagged right of the last candle, value at the cursor in the pane + legend  [RS button]

Drawing / measuring
-------------------
- Shift + drag (or Shift + click, move, click) : measure price change (value + %) and time
- Trend / horizontal / vertical line tools     : toolbar above the chart (click or drag)
- Magnet                                       : toolbar toggle, or hold Shift while drawing, snaps to O/H/L/C
- Click a drawing to select it, Delete removes it, Esc cancels

Multi-chart sync (TradingView style, "⇄ Sync" menu; only charts inside the same layout are linked,
the Results chart and the Watchlist chart never affect each other)
- Symbol    : a new stock loads into every chart (off: only into the active chart, click one to activate)
- Interval  : changing one chart's timeframe changes them all
- Crosshair : the cursor's date is marked on every chart
- Time      : panning / zooming one chart shows the same dates on the others

Detached charts: the ⧉ button on any single chart opens that chart (its stock, timeframe and view)
in a separate window of its own. It is independent: never synced, never changed by the list.
"""

from __future__ import annotations

from datetime import date as _date, timedelta

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPicture, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from config import user_prefs
from ui import drawings, theme, watchlist
from ui.chart_settings import MAX_MAS, RS_COLOR, settings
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
PAN_PAD_BARS = {"D": 252, "W": 52, "M": 12}     # how far past the data you can scroll (~1 year)
RANGES = [("1M", 30), ("3M", 91), ("6M", 182), ("1Y", 365), ("3Y", 1095), ("All", None)]
DEFAULT_RANGE_DAYS = {"D": 365, "W": 1095, "M": None}
SYNC_OPTIONS = [("symbol", "Symbol", "A new stock loads into every chart (off: only the active chart)"),
                ("interval", "Interval", "Changing one chart's timeframe changes all of them"),
                ("crosshair", "Crosshair", "Show the cursor's date on every chart"),
                ("time", "Time", "Pan / zoom one chart and the others show the same dates")]
SYNC_DEFAULTS = {"symbol": True, "interval": False, "crosshair": True, "time": False}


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


class _ChartBus(QObject):
    """App-wide chart signals (so the main window can react without knowing every chart)."""
    opened = Signal(str)          # a chart was opened for this symbol
    data_changed = Signal(object) # set of symbols updated, or None for a manual database update
    live_prices = Signal(object)  # validated provisional daily candles by ticker


bus = _ChartBus()


class _NearbyChartCache(QObject):
    """Bounded raw-data cache; at most one low-priority preload is in flight."""
    def __init__(self):
        super().__init__()
        self._data: dict[str, dict] = {}
        self._wanted: set[str] = set()
        self._queue: list[str] = []
        self._inflight = False
        self._generation = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._start_next)
        bus.data_changed.connect(self.invalidate)

    def set_nearby(self, current: str, neighbors: list[str]) -> None:
        self._wanted = set(neighbors) | {current}
        self._data = {s: d for s, d in self._data.items() if s in self._wanted}
        self._queue = list(dict.fromkeys(s for s in neighbors if s != current and s not in self._data))
        self._timer.start()

    def clear(self) -> None:
        self._generation += 1
        self._timer.stop()
        self._wanted.clear()
        self._queue.clear()
        self._data.clear()

    def invalidate(self, symbols) -> None:
        # In-flight reads may have started before the update; never cache them.
        self.clear()

    def get(self, symbol: str) -> dict | None:
        return self._data.get(symbol)

    def _start_next(self) -> None:
        if self._inflight or not self._queue:
            return
        from ui import services, workers
        symbol = self._queue.pop(0)
        generation = self._generation
        self._inflight = True
        workers.run_task(lambda _p: services.load_chart(symbol),
                         on_done=lambda data: self._finished(symbol, generation, data),
                         on_error=lambda _err: self._finished(symbol, generation, None))

    def _finished(self, symbol: str, generation: int, data: dict | None) -> None:
        self._inflight = False
        if generation == self._generation and symbol in self._wanted and data is not None:
            self._data[symbol] = data
        if self._queue:
            self._timer.start()


_nearby_cache: _NearbyChartCache | None = None


def nearby_chart_cache() -> _NearbyChartCache:
    global _nearby_cache
    if _nearby_cache is None:
        _nearby_cache = _NearbyChartCache()
    return _nearby_cache


class _PriceViewBox(pg.ViewBox):
    """Price pane view box: hands Shift-drag (measure) and drawing-tool gestures to the chart."""

    def __init__(self, owner: "ChartView"):
        super().__init__()
        self.owner = owner

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == Qt.MouseButton.LeftButton and self.owner.wants_drag(ev):
            ev.accept()
            self.owner.on_drag(ev)
            return
        super().mouseDragEvent(ev, axis)

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton and self.owner.open_context_menu(ev):
            return
        if ev.button() == Qt.MouseButton.LeftButton and self.owner.on_click(ev):
            ev.accept()
            return
        super().mouseClickEvent(ev)


class _FollowerViewBox(pg.ViewBox):
    """RS / volume panes never zoom or pan themselves: only the price chart does, and they follow it."""

    def __init__(self, owner: "ChartView"):
        super().__init__()
        self.owner = owner

    def wheelEvent(self, ev, axis=None):
        ev.accept()                                   # swallow: scrolling here does nothing

    def mouseDragEvent(self, ev, axis=None):
        ev.accept()                                   # swallow: dragging here does nothing

    def mouseClickEvent(self, ev):
        if ev.button() != Qt.MouseButton.RightButton or not self.owner.open_context_menu(ev):
            super().mouseClickEvent(ev)


class _MeasureBox(pg.GraphicsObject):
    """Translucent measure rectangle + diagonal between two (bar, price) points, in data coordinates."""

    def __init__(self):
        super().__init__()
        self.p0 = self.p1 = (0.0, 0.0)
        self.up = True

    def set_points(self, p0, p1) -> None:
        self.prepareGeometryChange()
        self.p0, self.p1 = p0, p1
        self.up = p1[1] >= p0[1]
        self.update()

    def _rect(self) -> QRectF:
        return QRectF(QPointF(*self.p0), QPointF(*self.p1)).normalized()

    def boundingRect(self):
        return self._rect().adjusted(-1, -1, 1, 1)

    def paint(self, p, *_):
        col = QColor(theme.ACCENT if self.up else theme.DOWN)
        fill = QColor(col)
        fill.setAlpha(38)
        p.setBrush(pg.mkBrush(fill))
        p.setPen(pg.mkPen(col, width=1, cosmetic=True))
        p.drawRect(self._rect())
        p.drawLine(QPointF(*self.p0), QPointF(*self.p1))


def _seg_dist(px, py, ax, ay, bx, by) -> float:
    """Distance from point P to segment AB (all in the same units)."""
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return float(np.hypot(px - (ax + t * dx), py - (ay + t * dy)))


def _fmt_vol(v: float) -> str:
    return f"{v/1e7:,.2f}Cr" if v >= 1e7 else f"{v/1e5:,.2f}L" if v >= 1e5 else f"{v/1e3:,.1f}K" if v >= 1e3 else f"{v:,.0f}"


class _AxisTag:
    """A coloured value box drawn ON an axis (TradingView style): price/volume/RS on the right axis,
    date on the time axis. Hidden automatically when the value is scrolled out of view."""

    def __init__(self, axis: pg.AxisItem, fill: str, text: str = theme.TEXT, vertical_axis: bool = True):
        self.axis, self.vertical = axis, vertical_axis
        self.item = pg.TextItem(anchor=(0, 0.5) if vertical_axis else (0.5, 0), color=text,
                                fill=pg.mkBrush(fill))
        self.item.setParentItem(axis)
        self.item.setZValue(1000)
        self.item.hide()

    def set_fill(self, fill: str) -> None:
        self.item.fill = pg.mkBrush(fill)
        self.item.update()

    def show_at(self, vb: pg.ViewBox, value: float, text: str) -> None:
        sp = vb.mapViewToScene(QPointF(value, value))
        lp = self.axis.mapFromScene(sp)
        r = self.axis.boundingRect()
        if self.vertical:
            ok = r.top() - 1 <= lp.y() <= r.bottom() + 1 and vb.sceneBoundingRect().top() - 1 <= sp.y() \
                <= vb.sceneBoundingRect().bottom() + 1
            self.item.setPos(1, lp.y())
        else:
            ok = vb.sceneBoundingRect().left() <= sp.x() <= vb.sceneBoundingRect().right()
            self.item.setPos(lp.x(), 1)
        self.item.setText(text)
        self.item.setVisible(ok)

    def hide(self) -> None:
        self.item.hide()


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
    symbol_picked = Signal(str, str)
    tf_changed = Signal()            # the user changed this chart's timeframe
    drawn = Signal()                 # a drawing was completed
    activated = Signal()             # the user clicked into this chart
    detach_requested = Signal()      # open this one chart in its own window
    cross_moved = Signal(object)     # cursor date (days since epoch, float) or None when it left
    range_changed = Signal(float, float)   # visible dates changed by the user (days since epoch)

    def __init__(self, tf: str = "D"):
        super().__init__()
        self.tf = tf
        self._df: pd.DataFrame | None = None
        self._daily: dict | None = None
        self._items: list = []
        self._ma_series: list[tuple[str, str, np.ndarray]] = []
        self._block = False
        self._dialog: IndicatorsDialog | None = None
        self._rs_vals: np.ndarray | None = None          # RS rating per bar (NaN = unrated)
        self._tool: str | None = None                    # None | "trend" | "hline" | "vline"
        self._magnet = False
        self._pending: tuple[float, float] | None = None  # first point of a two-click trend line
        self._measure: dict | None = None                # {"p0","p1","state": drag|pending|done}
        self._draw_items: list[tuple[str, list]] = []    # (drawing id, graphics items)
        self._selected: str | None = None
        self._marker_date: str | None = None
        self._marker_label = ""
        self._t: np.ndarray | None = None                # bar dates as float days since epoch
        self._quiet = False                              # True while the range is set programmatically
        self._cross_in = False
        self._inside = False                             # mouse is over this chart's plot area
        self._name = ""
        self._bar_days = 1.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.sym_label = QLabel("")                      # shown when charts in a layout hold different stocks
        self.sym_label.setStyleSheet("font-weight:600;padding:0 4px;")
        self.sym_label.hide()
        bar.addWidget(self.sym_label)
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
        self.detach_btn = _small_btn("⧉", 34, "Open this chart in a new window")
        self.detach_btn.clicked.connect(self.detach_requested.emit)
        reset = _small_btn("⟲", 34, "Reset view (or double-click the chart)")
        reset.clicked.connect(self.reset_view)
        self.rs_btn = _small_btn("RS", 36, "Relative Strength rating (Minervini, 1-99 vs Nifty 750)")
        self.rs_btn.setCheckable(True)
        self.rs_btn.clicked.connect(self._toggle_rs)
        for w in (self.tf_combo, self.type_combo, self.fx, self.rs_btn, reset, self.detach_btn):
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
        self.price = self.glw.addPlot(row=0, col=0, viewBox=_PriceViewBox(self))
        self.rs = self.glw.addPlot(row=1, col=0, viewBox=_FollowerViewBox(self))
        self.vol = self.glw.addPlot(row=2, col=0, viewBox=_FollowerViewBox(self), axisItems={"bottom": self.axis,
                                                              "right": _VolAxis(orientation="right")})
        self.glw.ci.layout.setRowStretchFactor(0, 4)
        self.glw.ci.layout.setRowStretchFactor(1, 0)       # RS pane: 0 until switched on
        self.glw.ci.layout.setRowStretchFactor(2, 1)
        self.glw.ci.layout.setSpacing(2)
        for p in (self.price, self.rs, self.vol):
            p.setMenuEnabled(False)
            p.showGrid(x=False, y=True, alpha=0.15)
            p.hideAxis("left")
            p.showAxis("right")
            p.getAxis("right").setWidth(64)
            p.setMouseEnabled(x=True, y=False)   # wheel zooms time, drag pans time
            p.vb.disableAutoRange()
            p.hideButtons()
        self.price.getAxis("bottom").setStyle(showValues=False)
        self.rs.getAxis("bottom").setStyle(showValues=False)
        self.rs.getAxis("right").setTicks([[(30, "30"), (70, "70"), (90, "90")]])
        self.rs.vb.setYRange(-3, 106, padding=0)          # a little headroom so 1 / 99 aren't on the edge
        self.rs.vb.setLimits(yMin=-3, yMax=106)
        self.rs.hide()
        self.rs.setXLink(self.price)
        self.rs_vb = self.rs.vb
        self.vol.setXLink(self.price)
        self.price.vb.sigXRangeChanged.connect(self._fit_y)
        self.price.vb.sigXRangeChanged.connect(self._x_changed)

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
        self.vline3 = pg.InfiniteLine(angle=90, movable=False, pen=dash)
        self.rs.addItem(self.vline3, ignoreBounds=True)
        self.hline_rs = pg.InfiniteLine(angle=0, movable=False, pen=dash)
        self.hline_vol = pg.InfiniteLine(angle=0, movable=False, pen=dash)
        self.rs.addItem(self.hline_rs, ignoreBounds=True)
        self.vol.addItem(self.hline_vol, ignoreBounds=True)
        self._hlines = (self.hline, self.hline_rs, self.hline_vol)
        # axis value boxes (TradingView style)
        cross_bg = "#4A5160"
        self._tag_price = _AxisTag(self.price.getAxis("right"), cross_bg)
        self._tag_rs = _AxisTag(self.rs.getAxis("right"), cross_bg)
        self._tag_vol = _AxisTag(self.vol.getAxis("right"), cross_bg)
        self._tag_last = _AxisTag(self.price.getAxis("right"), theme.UP, "#FFFFFF")
        self._tag_last.item.setZValue(900)                    # the cursor box draws over it
        self._last_line = pg.InfiniteLine(angle=0, movable=False,
                                          pen=pg.mkPen(theme.UP, width=1, style=Qt.PenStyle.DotLine))
        self._last_line.setZValue(4)
        self.price.addItem(self._last_line, ignoreBounds=True)
        self._last_line.hide()
        self.price.vb.sigResized.connect(self._place_last_price)
        self.rs.vb.sigResized.connect(self._fit_rs_last_tag)
        g = QColor(RS_COLOR)
        g.setAlphaF(0.35)
        self._rs_70 = pg.InfiniteLine(pos=70, angle=0, movable=False,      # Minervini: RS >= 70
                                      pen=pg.mkPen(g, width=1, style=Qt.PenStyle.DotLine))
        self._rs_line = pg.PlotDataItem(pen=pg.mkPen(RS_COLOR, width=1.4), connect="finite")
        self._rs_last_tag = pg.TextItem(anchor=(0.0, 0.5), color="#0F1115", fill=pg.mkBrush(RS_COLOR))
        self._rs_cur_dot = pg.ScatterPlotItem(size=6, brush=pg.mkBrush(RS_COLOR), pen=pg.mkPen(theme.TEXT, width=1))
        self._rs_cur_tag = pg.TextItem(anchor=(-0.15, 1.0), color=RS_COLOR)
        self._rs_items = (self._rs_70, self._rs_line, self._rs_last_tag, self._rs_cur_dot, self._rs_cur_tag)
        for it in self._rs_items:
            self.rs_vb.addItem(it, ignoreBounds=True)
            it.hide()

        # drawing / measuring helpers (created once, shown when needed)
        self._preview = pg.PlotCurveItem(pen=pg.mkPen(theme.ACCENT, width=1.2, style=Qt.PenStyle.DashLine))
        self._preview.setZValue(40)
        self._box = _MeasureBox()
        self._box.setZValue(45)
        self._measure_tag = pg.TextItem(anchor=(0.5, 1.0), color=theme.TEXT,
                                        fill=pg.mkBrush(theme.BG_RAISED), border=pg.mkPen(theme.BORDER))
        self._measure_tag.setZValue(60)
        self._snap_dot = pg.ScatterPlotItem(size=7, brush=pg.mkBrush(theme.ACCENT), pen=pg.mkPen(theme.TEXT, width=1))
        self._snap_dot.setZValue(55)
        for it in (self._preview, self._box, self._measure_tag, self._snap_dot):
            self.price.addItem(it, ignoreBounds=True)
            it.hide()

        # scan-date marker: faint dotted line "data used by the scan ends here"
        mcol = QColor(theme.TEXT_DIM)
        mcol.setAlphaF(0.55)
        mpen = pg.mkPen(mcol, width=1, style=Qt.PenStyle.DotLine)
        self._marker = [pg.InfiniteLine(angle=90, movable=False, pen=mpen) for _ in range(3)]
        for ln, plot in zip(self._marker, (self.price, self.rs, self.vol)):
            ln.setZValue(5)
            plot.addItem(ln, ignoreBounds=True)
            ln.hide()
        self._marker_tag = pg.TextItem(anchor=(1, 0), color=mcol)      # text sits left of the line
        self._marker_tag.setZValue(5)
        self.price.addItem(self._marker_tag, ignoreBounds=True)
        self._marker_tag.hide()
        # date box on the cursor line, at the bottom edge of the price chart (just above the RS pane)
        self._tag_date = pg.TextItem(anchor=(0.5, 1.0), color=theme.TEXT, fill=pg.mkBrush("#4A5160"))
        self._tag_date.setZValue(50)
        self.price.addItem(self._tag_date, ignoreBounds=True)
        self._tag_date.hide()
        for ln in (self.vline, self.vline2, self.vline3, *self._hlines):
            ln.hide()
        self._proxy = pg.SignalProxy(self.glw.scene().sigMouseMoved, rateLimit=60, slot=self._mouse_moved)
        self.glw.viewport().installEventFilter(self)       # notice the mouse leaving the chart
        self.glw.scene().sigMouseClicked.connect(self._clicked)
        settings.changed.connect(self._on_settings)
        drawings.store.changed.connect(self.on_drawings_changed)
        self._sync_controls()

    def minimumSizeHint(self) -> QSize:
        return QSize(280, 240)

    # -- controls ------------------------------------------------------------
    def _sync_controls(self) -> None:
        self.type_combo.blockSignals(True)
        self.type_combo.setCurrentIndex(max(self.type_combo.findData(settings.get(self.tf)["type"]), 0))
        self.type_combo.blockSignals(False)
        rs_on = bool(settings.get(self.tf).get("rs", {}).get("on"))
        self.rs_btn.setChecked(rs_on)
        self.rs_btn.setStyleSheet(f"padding:4px 8px;{f'color:{RS_COLOR};font-weight:600;' if rs_on else ''}")

    def _toggle_rs(self) -> None:
        cfg = settings.get(self.tf)
        rs = dict(cfg.get("rs") or {"color": RS_COLOR})
        rs["on"] = not rs.get("on", False)
        cfg["rs"] = rs
        settings.set(self.tf, cfg)

    def _tf_changed(self) -> None:
        self.tf = self.tf_combo.currentData()
        self._sync_controls()
        self._load()
        self.tf_changed.emit()

    def set_tf(self, tf: str) -> None:
        """Change timeframe without announcing it (used by interval sync)."""
        if tf == self.tf:
            return
        self.tf_combo.blockSignals(True)
        self.tf_combo.setCurrentIndex(self.tf_combo.findData(tf))
        self.tf_combo.blockSignals(False)
        self.tf = tf
        self._sync_controls()
        self._load()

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
        cache = self.__dict__.setdefault("_chip_ma", {})
        shown = 0
        for btn, (kind, j, m) in zip(self._chips, entries):
            name = f"{'Vol ' if kind == 'vol' else ''}{m['kind']} {m['period']}"
            val = ""
            if m["on"] and self._df is not None and i is not None:
                key = (kind, m["kind"], m["period"])
                ys = cache.get(key)
                if ys is None:
                    ys = cache[key] = moving_average(self._v if kind == "vol" else self._c, m["kind"], m["period"])
                if 0 <= i < len(ys) and not np.isnan(ys[i]):
                    v = ys[i]
                    val = f"  {v/1e5:,.2f}L" if (kind == "vol" and v >= 1e5) else f"  {v:,.2f}" if kind != "vol" else f"  {v:,.0f}"
            on = m["on"]
            btn.setText(f"{'👁' if on else '◌'}  {name}{val}")
            col = m["color"] if on else theme.TEXT_DIM
            css = (f"QPushButton{{color:{col};border:none;padding:1px 6px;"
                   f"background:transparent;font-size:11px;{'' if on else 'text-decoration:line-through;'}}}"
                   f"QPushButton:hover{{background:{theme.BG_HOVER};border-radius:4px;}}")
            if btn.styleSheet() != css:                      # restyling is costly; only on change
                btn.setStyleSheet(css)
            btn.setToolTip(("Hide " if on else "Show ") + name)
            if btn.isHidden():
                btn.show()
            shown += 1
        for btn in self._chips[shown:]:
            btn.hide()

    def _open_indicators(self) -> None:
        if self._dialog is None:             # created once, then reused
            self._dialog = IndicatorsDialog(self)
        self._dialog.open_for(self.tf, TF_LABEL[self.tf])

    def keyPressEvent(self, ev) -> None:
        chars = ev.text()
        command = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.AltModifier
        if chars and (chars[0].isalnum() or chars[0] == "^") and not ev.modifiers() & command:
            self._open_symbol_search(chars)
            ev.accept()
            return
        super().keyPressEvent(ev)

    def _open_symbol_search(self, text: str) -> None:
        from ui import services

        popup = QDialog(self, Qt.WindowType.Popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        lay = QVBoxLayout(popup)
        results = QListWidget()

        class SymbolSearch(QLineEdit):
            def event(self, event):
                if (event.type() == QEvent.Type.ShortcutOverride
                        and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down)):
                    event.accept()
                    return True
                return super().event(event)

            def keyPressEvent(self, event):
                if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    offset = -1 if event.key() == Qt.Key.Key_Up else 1
                    if results.count():
                        results.setCurrentRow(min(max(0, results.currentRow() + offset), results.count() - 1))
                    event.accept()
                    return
                super().keyPressEvent(event)

        search = SymbolSearch()
        search.setPlaceholderText("Search ticker or company")
        lay.addWidget(search)
        lay.addWidget(results)
        catalog = [(symbol, name, theme.clean_symbol(symbol)) for symbol, name in services.symbol_catalog()]

        def suggest(query: str) -> None:
            query = query.strip().upper()
            results.clear()
            matches = [(symbol, name, ticker) for symbol, name, ticker in catalog
                       if query in symbol.upper() or query in ticker.upper() or query in name.upper()]
            matches.sort(key=lambda entry: (query not in (entry[0].upper(), entry[2].upper()),
                                            not entry[2].upper().startswith(query), entry[2]))
            for symbol, name, ticker in matches[:12]:
                item = QListWidgetItem(f"{ticker}  ·  {name}" if name else ticker)
                item.setData(Qt.ItemDataRole.UserRole, (symbol, name))
                results.addItem(item)
            results.setCurrentRow(0)

        def choose(item) -> None:
            if item and popup.isVisible():
                symbol, name = item.data(Qt.ItemDataRole.UserRole)
                popup.close()
                self.setFocus()
                self.symbol_picked.emit(symbol, name)

        search.textChanged.connect(suggest)
        search.returnPressed.connect(lambda: choose(results.currentItem()))
        results.itemClicked.connect(choose)
        results.itemActivated.connect(choose)
        popup.resize(max(260, min(self.width(), 470)), 300)
        popup.move(self.glw.mapToGlobal(self.glw.rect().topLeft()))
        search.setText(text)
        popup.show()
        search.setFocus()

    def open_context_menu(self, ev) -> bool:
        symbol = self._symbol()
        if not symbol:
            return False
        ev.accept()
        self.setFocus()
        self.activated.emit()
        menu = QMenu(self)
        add = menu.addMenu("Add to watchlist")
        for name in watchlist.names():
            action = add.addAction(name)
            action.setEnabled(not watchlist.store.contains(symbol, name))
            action.triggered.connect(lambda _=False, name=name: watchlist.store.add(symbol, name))
        menu.addAction("Open in new chart window", lambda: open_detached(self))
        menu.exec(ev.screenPos().toPoint())
        return True

    # -- data ---------------------------------------------------------------
    def set_data(self, daily: dict, name: str = "") -> None:
        if daily == self._daily and name == self._name:
            return
        keep_view = self._symbol() == daily["symbol"] and self._df is not None
        if not keep_view:
            self.clear()
        self._daily, self._name = daily, name
        self.sym_label.setText(theme.display_symbol(daily["symbol"]))
        self._load(keep_view=keep_view)

    def clear(self) -> None:
        self._daily, self._df, self._rs_vals, self._t = None, None, None, None
        self.sym_label.setText("")
        self.axis.dates = []
        self._selected = None
        self._cross_in = False
        self._clear_items()
        self._hide_cross()
        self._place_last_price()
        self._cancel_gesture()
        self._render_drawings()
        self._apply_rs_visibility()
        self._place_marker()
        self.legend.setText("")

    def _clear_items(self) -> None:
        for it in self._items:
            for p in (self.price, self.vol):
                if it in p.items:
                    p.removeItem(it)
        self._items = []

    def _load(self, keep_view: bool = False) -> None:
        """Resample and draw without broadcasting a user pan."""
        self._quiet = True
        try:
            self._load_inner(keep_view)
        finally:
            self._quiet = False

    def _load_inner(self, keep_view: bool) -> None:
        self._clear_items()
        if not self._daily or not self._daily["dates"]:
            self._df, self._rs_vals, self._t = None, None, None
            self.axis.dates = []
            self._hide_cross()
            self._place_last_price()
            self._render_drawings()
            self._place_marker()
            self._apply_rs_visibility()
            self.legend.setText("No price data")
            return
        previous_range = self.time_range() if keep_view else None
        previous_start = self._df.index[0] if keep_view else None
        previous_x = self.price.viewRange()[0] if keep_view else None
        df = self._df = resample(self._daily, self.tf)
        if df.empty:
            return
        self._o, self._h, self._l, self._c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self._v = df["volume"].to_numpy(float)
        self._lo, self._hi = self._l, self._h      # until _render picks the chart type
        self.axis.dates = list(df.index.to_pydatetime())
        self.axis.tf = self.tf
        self._rs_vals = self._rs_for(df.index)
        self._t = (df.index.values.astype("datetime64[D]").astype(np.int64)).astype(float)
        self._bar_days = float(np.median(np.diff(self._t))) if len(df) > 1 else {"D": 1, "W": 7, "M": 30}[self.tf]
        if not keep_view:
            self._cancel_gesture()
        n = len(df)
        pad = PAN_PAD_BARS[self.tf]            # same ~1 year of slack either side on every timeframe,
        self.price.vb.setLimits(xMin=-pad, xMax=n + pad, minXRange=8, maxXRange=n + 2 * pad)  # so linked
        self.vol.vb.setLimits(xMin=-pad, xMax=n + pad)                                       # charts never clamp
        self._render()
        if previous_range and previous_start == df.index[0]:
            self.price.setXRange(*previous_x, padding=0)
        elif previous_range:
            self.apply_time_range(*previous_range)
        else:
            self.show_range(DEFAULT_RANGE_DAYS[self.tf])
        self._render_drawings()
        self._place_marker()
        self._legend_at(n - 1)

    def _rs_for(self, index: pd.DatetimeIndex) -> np.ndarray | None:
        """The stock's daily RS rating lined up on this chart's bars."""
        rs = (self._daily or {}).get("rs")
        if not rs or not rs.get("dates"):
            return None
        ser = pd.Series(np.asarray(rs["rating"], dtype=float), index=pd.to_datetime(rs["dates"]))
        return ser.reindex(index, method="ffill").to_numpy(float)

    def _rs_px_room(self, rv: float) -> tuple[float, float]:
        """Pixels free above / below an RS value inside the RS pane."""
        h = self.rs.vb.height() or 1.0
        lo, hi = self.rs.vb.viewRange()[1]
        frac = (rv - lo) / ((hi - lo) or 1.0)
        return (1 - frac) * h, frac * h

    def _fit_rs_last_tag(self, *_) -> None:
        """Keep the latest-RS tag fully inside the pane: centred, or pushed down/up at the edges."""
        ok = np.flatnonzero(np.isfinite(self._rs_vals)) if self._rs_vals is not None else []
        if not len(ok):
            return
        above, below = self._rs_px_room(float(self._rs_vals[int(ok[-1])]))
        ay = 0.0 if above < 10 else 1.0 if below < 10 else 0.5
        self._rs_last_tag.setAnchor((0.0, ay))

    def _rs_on(self) -> bool:
        return bool(settings.get(self.tf).get("rs", {}).get("on")) and self._rs_vals is not None \
            and not np.all(np.isnan(self._rs_vals))

    def _apply_rs_visibility(self) -> None:
        on = self._rs_on()
        self.rs.setVisible(on)
        self.glw.ci.layout.setRowStretchFactor(1, 1 if on else 0)
        for it in (self._rs_70, self._rs_line, self._rs_last_tag):
            it.setVisible(on)
        if not on:
            self._rs_cur_dot.hide()
            self._rs_cur_tag.hide()
        self.rs_btn.setToolTip("Relative Strength rating (Minervini, 1-99 vs Nifty 750)"
                               + ("" if self._rs_vals is not None or not self._daily else
                                  " — not available for this symbol"))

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
        self._chip_ma = {}                                   # cursor-value cache, valid for this render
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
        self._apply_rs_visibility()
        if self._rs_vals is not None:
            col = settings.get(self.tf).get("rs", {}).get("color", RS_COLOR)
            self._rs_line.setData(xs, self._rs_vals, pen=pg.mkPen(col, width=1.4), connect="finite")
            ok = np.flatnonzero(np.isfinite(self._rs_vals))
            if len(ok):
                j = int(ok[-1])                                # latest rated candle
                self._rs_last_tag.setText(f"RS {self._rs_vals[j]:.0f}")
                self._rs_last_tag.setPos(j + 0.6, self._rs_vals[j])   # right of the last candle, centred on its RS
                self._fit_rs_last_tag()
            else:
                self._rs_last_tag.hide()
        else:
            self._rs_line.setData([], [])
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
        right = max(3, round((n - start) * 0.06))       # room right of the last candle for the RS tag
        self.price.setXRange(max(start - 1, -2), n + right, padding=0)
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
        if self._marker_tag.isVisible():
            self._marker_tag.setPos(self._marker[0].value(), ymax + pad)
        self._place_last_price()

    def _place_last_price(self, *_) -> None:
        """Dotted line + right-axis box at the latest close, green/red vs the previous close."""
        if self._df is None or not len(self._df):
            self._last_line.hide()
            self._tag_last.hide()
            return
        last = float(self._c[-1])
        prev = float(self._c[-2]) if len(self._c) > 1 else last
        col = theme.UP if last >= prev else theme.DOWN
        self._last_line.setPen(pg.mkPen(col, width=1, style=Qt.PenStyle.DotLine))
        self._last_line.setPos(last)
        self._last_line.show()
        self._tag_last.set_fill(col)
        self._tag_last.show_at(self.price.vb, last, f"{last:,.2f}")

    # -- crosshair / legend -----------------------------------------------------
    def _hide_cross(self) -> None:
        for ln in (self.vline, self.vline2, self.vline3, *self._hlines, self._rs_cur_dot, self._rs_cur_tag):
            ln.hide()
        for t in (self._tag_price, self._tag_rs, self._tag_vol, self._tag_date):
            t.hide()

    def _draw_cross(self, x: float, pane: str | None = None, y: float | None = None) -> None:
        """Snap to an existing bar, or follow the cursor through empty plot space."""
        i = round(x)
        has_bar = self._df is not None and 0 <= i < len(self._df)
        x = i if has_bar else x
        for ln in (self.vline, self.vline2, self.vline3):
            ln.setPos(x)
        self.vline.show()
        self.vline2.show()
        self.vline3.setVisible(self.rs.isVisible())
        for name, ln, tag, plot, fmt in (
                ("price", self.hline, self._tag_price, self.price, lambda v: f"{v:,.2f}"),
                ("rs", self.hline_rs, self._tag_rs, self.rs, lambda v: f"{v:.0f}"),
                ("vol", self.hline_vol, self._tag_vol, self.vol, lambda v: _fmt_vol(max(v, 0)))):
            if pane == name and y is not None:
                ln.setPos(y)
                ln.show()
                tag.show_at(plot.vb, y, fmt(y))
            else:
                ln.hide()
                tag.hide()
        fmt = "%b %Y" if self.tf == "M" else "%a %d %b '%y"
        if self._t is not None:
            cursor_date = _date(1970, 1, 1) + timedelta(days=round(self.x_to_t(x)))
            self._tag_date.setText(cursor_date.strftime(fmt))
            self._tag_date.setPos(x, self.price.viewRange()[1][0])
            self._tag_date.show()
        rv = self._rs_vals[i] if has_bar and self._rs_on() else np.nan
        if np.isfinite(rv):                              # RS value where the cursor line crosses it
            self._rs_cur_dot.setData([i], [rv])
            self._rs_cur_tag.setText(f"{rv:.0f}")
            self._rs_cur_tag.setPos(i, rv)
            room = self._rs_px_room(rv)
            # above the line when there is room for the text, otherwise just below it
            self._rs_cur_tag.setAnchor((-0.15, 1.0) if room[0] >= 18 else (-0.15, 0.0))
            self._rs_cur_dot.show()
            self._rs_cur_tag.show()
        else:
            self._rs_cur_dot.hide()
            self._rs_cur_tag.hide()
        if has_bar:
            self._legend_at(i)
        elif self._df is not None:
            self.legend.clear()
            self._refresh_chips()

    def eventFilter(self, obj, ev) -> bool:
        if obj is self.glw.viewport():
            if ev.type() == QEvent.Type.Enter:
                self._inside = True
            elif ev.type() == QEvent.Type.Leave:
                self._inside = False
                self._mouse_left()
        return False

    def _mouse_left(self) -> None:
        """Cursor left this chart: clear its crosshair and tell linked charts."""
        self._hide_cross()
        self._snap_dot.hide()
        if self._df is not None:
            self._legend_at(len(self._df) - 1)
        if self._cross_in:
            self._cross_in = False
            self.cross_moved.emit(None)

    def _mouse_moved(self, evt) -> None:
        if not self._inside:                                # stale, rate-limited move after leaving
            return
        pos = evt[0]
        in_price = self.price.vb.sceneBoundingRect().contains(pos)
        in_rs = self.rs.isVisible() and self.rs.vb.sceneBoundingRect().contains(pos)
        in_vol = self.vol.vb.sceneBoundingRect().contains(pos)
        if not (in_price or in_vol or in_rs):
            self._mouse_left()                        # off the panes: back to the latest candle
            return
        pane = "price" if in_price else "rs" if in_rs else "vol"
        vb = {"price": self.price.vb, "rs": self.rs.vb, "vol": self.vol.vb}[pane]
        pt = vb.mapSceneToView(pos)
        self._draw_cross(pt.x(), pane, pt.y())
        if self._t is not None:
            self._cross_in = True
            self.cross_moved.emit(self.x_to_t(self.vline.value()))
        if in_price and self._df is not None:
            self._gesture_hover(pos)
        else:
            self._snap_dot.hide()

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
        if self._rs_on() and not np.isnan(self._rs_vals[i]):
            line1 += f" &nbsp;<span style='color:{RS_COLOR}'>RS {self._rs_vals[i]:.0f}</span>"
        self.legend.setText(line1)
        self._refresh_chips(i)

    def _clicked(self, ev) -> None:
        self.setFocus()
        self.activated.emit()
        if ev.button() == Qt.MouseButton.LeftButton and ev.double() and self._tool is None and self.price.sceneBoundingRect().united(self.vol.sceneBoundingRect()).contains(ev.scenePos()):
            self.reset_view()


    # -- sync helpers (time <-> bar position) ------------------------------------------
    def _step(self) -> float:
        return self._bar_days

    def x_to_t(self, x: float) -> float:
        t, n = self._t, len(self._t)
        if x <= 0:
            return t[0] + x * self._step()
        if x >= n - 1:
            return t[-1] + (x - (n - 1)) * self._step()
        return float(np.interp(x, np.arange(n), t))

    def t_to_x(self, tv: float) -> float:
        t, n = self._t, len(self._t)
        if tv <= t[0]:
            return (tv - t[0]) / self._step()
        if tv >= t[-1]:
            return (n - 1) + (tv - t[-1]) / self._step()
        return float(np.interp(tv, t, np.arange(n)))

    def time_range(self) -> tuple[float, float] | None:
        if self._t is None or not len(self._t):
            return None
        x0, x1 = self.price.viewRange()[0]
        return self.x_to_t(x0), self.x_to_t(x1)

    def _x_changed(self, *_) -> None:
        if self._quiet or self._t is None or not len(self._t):
            return
        r = self.time_range()
        if r:
            self.range_changed.emit(*r)

    def apply_time_range(self, t0: float, t1: float) -> None:
        """Show the given dates (from a linked chart) without re-broadcasting."""
        if self._t is None or not len(self._t):
            return
        x0, x1 = self.t_to_x(t0), self.t_to_x(t1)
        if x1 - x0 < 2:                       # e.g. a monthly chart asked for a few days
            mid = (x0 + x1) / 2
            x0, x1 = mid - 4, mid + 4
        cx0, cx1 = self.price.viewRange()[0]
        if abs(cx0 - x0) < 1e-3 and abs(cx1 - x1) < 1e-3:
            return
        self._quiet = True
        try:
            self.price.setXRange(x0, x1, padding=0)
        finally:
            self._quiet = False

    def show_cross(self, tv: float | None) -> None:
        """Crosshair driven by a linked chart: vertical line at the bar holding that date."""
        if self._df is None or self._t is None or self._cross_in:
            return
        if tv is None:
            self._hide_cross()
            self._legend_at(len(self._df) - 1)
            return
        x = int(np.searchsorted(self._t, tv)) if self._t[0] <= tv <= self._t[-1] else self.t_to_x(tv)
        self._draw_cross(x)

    def set_active_frame(self, on: bool) -> None:
        self.glw.setStyleSheet(f"border:1px solid {theme.ACCENT if on else 'transparent'};")

    # -- scan-date marker -------------------------------------------------------------
    def set_scan_marker(self, iso_date: str | None, label: str = "") -> None:
        """Faint vertical line at the last day of data a (historical) scan could see."""
        self._marker_date, self._marker_label = iso_date, label
        self._place_marker()

    def _place_marker(self) -> None:
        pos = None
        if self._marker_date and self._df is not None and len(self._df) > 1:
            try:
                cutoff = np.datetime64(self._marker_date)
            except ValueError:
                cutoff = None
            idx = self._df.index.values
            if cutoff is not None and idx[0] <= cutoff < idx[-1]:       # at/after the last bar: nothing to mark
                pos = int(np.searchsorted(idx, cutoff, side="right") - 1) if self.tf == "D" \
                    else int(np.searchsorted(idx, cutoff, side="left"))
        for ln in self._marker:
            ln.setVisible(pos is not None)
            if pos is not None:
                ln.setPos(pos)
        self._marker_tag.setVisible(pos is not None)
        if pos is not None:
            d = pd.Timestamp(self._marker_date).strftime("%d %b %Y")
            self._marker_tag.setText(f"{self._marker_label or 'scan data up to'} {d}  ")
            self._marker_tag.setPos(pos, self.price.viewRange()[1][1])

    # -- tools: state ------------------------------------------------------------------
    def set_tool(self, tool: str | None) -> None:
        self._cancel_gesture()
        self._tool = tool
        self.glw.setCursor(Qt.CursorShape.CrossCursor if tool else Qt.CursorShape.ArrowCursor)

    def set_magnet(self, on: bool) -> None:
        self._magnet = on

    def _cancel_gesture(self) -> None:
        self._pending = None
        self._measure = None
        for it in (self._preview, self._box, self._measure_tag, self._snap_dot):
            it.hide()

    def cancel(self) -> None:
        """Esc: abandon a half-drawn line / the measurement, and deselect."""
        self._cancel_gesture()
        if self._selected:
            self._selected = None
            self._render_drawings()

    @staticmethod
    def _shift() -> bool:
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    # -- tools: coordinates ------------------------------------------------------------
    def _point(self, scene_pos, snap: bool) -> tuple[int, float] | None:
        """(bar index, price) under a scene position; with snap, the nearest open/high/low/close of that bar."""
        if self._df is None or not len(self._df):
            return None
        pt = self.price.vb.mapSceneToView(scene_pos)
        i = min(max(int(round(pt.x())), 0), len(self._df) - 1)
        y = float(pt.y())
        if snap:
            levels = (self._o[i], self._h[i], self._l[i], self._c[i])
            y = float(min(levels, key=lambda v: abs(v - y)))
        return i, y

    def _date_of(self, i: int) -> str:
        return self._df.index[i].strftime("%Y-%m-%d")

    def _idx_of(self, iso: str) -> int:
        idx = self._df.index.values
        return int(min(np.searchsorted(idx, np.datetime64(iso), side="left"), len(idx) - 1))

    # -- tools: mouse gestures ---------------------------------------------------------
    def wants_drag(self, ev) -> bool:
        if self._df is None:
            return False
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        return self._tool == "trend" or (self._tool is None and shift)

    def on_drag(self, ev) -> None:
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self._tool == "trend":
            snap = self._magnet or shift
            if ev.isStart():
                self._pending = self._point(ev.buttonDownScenePos(), snap)
            cur = self._point(ev.scenePos(), snap)
            if self._pending and cur:
                self._show_preview(self._pending, cur)
                self._show_snap(cur, snap)
            if ev.isFinish():
                p0, self._pending = self._pending, None
                self._preview.hide()
                self._snap_dot.hide()
                if p0 and cur and (p0[0] != cur[0] or p0[1] != cur[1]):
                    self._commit("trend", [p0, cur])
            return
        # Shift + drag: measure
        snap = self._magnet
        if ev.isStart():
            p0 = self._point(ev.buttonDownScenePos(), snap)
            if p0 is None:
                return
            self._measure = {"p0": p0, "p1": p0, "state": "drag"}
        if not self._measure or self._measure["state"] == "done" and not ev.isStart():
            return
        cur = self._point(ev.scenePos(), snap)
        if cur:
            self._measure["p1"] = cur
            self._show_measure()
        if ev.isFinish():
            self._measure["state"] = "done"

    def on_click(self, ev) -> bool:
        if self._df is None:
            return False
        shift = bool(ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self._tool in ("hline", "vline", "trend"):
            snap = self._magnet or shift
            p = self._point(ev.scenePos(), snap)
            if p is None:
                return True
            if self._tool == "trend":
                if self._pending is None:
                    self._pending = p
                else:
                    p0, self._pending = self._pending, None
                    self._preview.hide()
                    if p0 != p:
                        self._commit("trend", [p0, p])
            else:
                self._commit(self._tool, [p])
            return True
        if shift:                                             # Shift + click: measure from here to the next click
            p = self._point(ev.scenePos(), self._magnet)
            if p is None:
                return True
            if self._measure and self._measure["state"] == "pending":
                self._measure["p1"] = p
                self._measure["state"] = "done"
            else:
                self._measure = {"p0": p, "p1": p, "state": "pending"}
            self._show_measure()
            return True
        if self._measure:                                     # a plain click dismisses the measurement
            self._cancel_gesture()
        hit = self._hit_test(ev.scenePos())
        if hit != self._selected:
            self._selected = hit
            self._render_drawings()
        return False

    def _gesture_hover(self, scene_pos) -> None:
        """Live feedback while the mouse moves: rubber-band line, pending measurement, snap marker."""
        shift = self._shift()
        if self._tool:
            snap = self._magnet or shift
            cur = self._point(scene_pos, snap)
            if cur and self._pending:
                self._show_preview(self._pending, cur)
            self._show_snap(cur, snap) if cur else self._snap_dot.hide()
        elif self._measure and self._measure["state"] == "pending":
            cur = self._point(scene_pos, self._magnet)
            if cur:
                self._measure["p1"] = cur
                self._show_measure()
        else:
            self._snap_dot.hide()

    def _show_snap(self, p, snap: bool) -> None:
        if snap:
            self._snap_dot.setData([p[0]], [p[1]])
            self._snap_dot.show()
        else:
            self._snap_dot.hide()

    def _show_preview(self, a, b) -> None:
        self._preview.setData([a[0], b[0]], [a[1], b[1]])
        self._preview.show()

    def _show_measure(self) -> None:
        m = self._measure
        if not m:
            return
        (i0, y0), (i1, y1) = m["p0"], m["p1"]
        self._box.set_points((i0, y0), (i1, y1))
        self._box.show()
        diff = y1 - y0
        pct = diff / y0 * 100 if y0 else 0.0
        bars = abs(i1 - i0)
        days = abs((self._df.index[i1] - self._df.index[i0]).days)
        unit = {"D": "bars", "W": "weeks", "M": "months"}[self.tf]
        col = theme.UP if diff >= 0 else theme.DOWN
        self._measure_tag.setHtml(
            f"<div style='text-align:center;font-size:12px'>"
            f"<b style='color:{col}'>{diff:+,.2f} ({pct:+.2f}%)</b><br>"
            f"<span style='color:{theme.TEXT_DIM}'>{bars} {unit} · {days} days</span></div>")
        ax = 1.0 if i1 >= i0 else 0.0                    # label leans back over the box, never off-screen
        self._measure_tag.setAnchor((ax, 1.0) if diff >= 0 else (ax, 0.0))
        self._measure_tag.setPos(i1, y1)
        self._measure_tag.show()

    # -- drawings ---------------------------------------------------------------------
    def _symbol(self) -> str | None:
        return (self._daily or {}).get("symbol")

    def _commit(self, kind: str, pts: list[tuple[int, float]]) -> None:
        sym = self._symbol()
        if not sym:
            return
        self._selected = drawings.store.add(sym, kind, [(self._date_of(i), y) for i, y in pts])
        self.drawn.emit()            # the panel returns to the cursor tool

    def on_drawings_changed(self, symbol: str) -> None:
        if symbol == self._symbol():
            if self._selected and self._selected not in {d["id"] for d in drawings.store.get(symbol)}:
                self._selected = None
            self._render_drawings()

    def _render_drawings(self) -> None:
        for _id, its in self._draw_items:
            for it in its:
                self.price.removeItem(it)
        self._draw_items = []
        sym = self._symbol()
        if not sym or self._df is None or not len(self._df):
            return
        for d in drawings.store.get(sym):
            sel = d["id"] == self._selected
            pen = pg.mkPen("#FFD54F" if sel else "#B0BEC5", width=2.4 if sel else 1.4)
            pts = [(self._idx_of(day), price) for day, price in d["points"]]
            if d["kind"] == "trend" and len(pts) == 2:
                it = pg.PlotCurveItem([pts[0][0], pts[1][0]], [pts[0][1], pts[1][1]], pen=pen)
            elif d["kind"] == "hline":
                it = pg.InfiniteLine(pos=pts[0][1], angle=0, movable=False, pen=pen)
            elif d["kind"] == "vline":
                it = pg.InfiniteLine(pos=pts[0][0], angle=90, movable=False, pen=pen)
            else:
                continue
            it.setZValue(30)
            self.price.addItem(it, ignoreBounds=True)
            self._draw_items.append((d["id"], [it]))

    def _hit_test(self, scene_pos) -> str | None:
        """Id of the drawing within a few pixels of the mouse, if any."""
        sym = self._symbol()
        if not sym or self._df is None:
            return None
        vb, best, best_d = self.price.vb, None, 7.0
        px, py = scene_pos.x(), scene_pos.y()
        for d in drawings.store.get(sym):
            pts = [vb.mapViewToScene(QPointF(self._idx_of(day), price)) for day, price in d["points"]]
            if d["kind"] == "trend" and len(pts) == 2:
                dist = _seg_dist(px, py, pts[0].x(), pts[0].y(), pts[1].x(), pts[1].y())
            elif d["kind"] == "hline":
                dist = abs(py - pts[0].y())
            elif d["kind"] == "vline":
                dist = abs(px - pts[0].x())
            else:
                continue
            if dist < best_d:
                best, best_d = d["id"], dist
        return best

    def delete_selected(self) -> bool:
        sym = self._symbol()
        if sym and self._selected:
            sel, self._selected = self._selected, None
            drawings.store.remove(sym, sel)
            return True
        return False

    def clear_drawings(self) -> None:
        if self._symbol():
            self._selected = None
            drawings.store.clear(self._symbol())


# ---------------------------------------------------------------------------
# Panel: title + watchlist button + layout switch + 1-3 charts
# ---------------------------------------------------------------------------

class ChartPanel(QWidget):
    step_requested = Signal(int)     # -1 = previous ticker, +1 = next
    pop_out_requested = Signal()
    dock_requested = Signal()
    title_changed = Signal(str)

    def __init__(self, standalone_tf: str | None = None):
        """standalone_tf: build a one-chart panel for a detached window (nothing saved to prefs)."""
        super().__init__()
        self._standalone = standalone_tf is not None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._symbol: str | None = None
        self._views: list[ChartView] = []
        self._wanted: dict[ChartView, tuple[str, str]] = {}
        self._dirty: set[ChartView] = set()
        self._opening: set[ChartView] = set()
        self._loads: dict[str, object] = {}
        self._live_bars: dict[str, dict] = {}
        nearby_chart_cache()  # connect cache invalidation before panel reloads
        bus.data_changed.connect(self._reload_prices)
        bus.live_prices.connect(self._update_live_prices)
        self._active = 0                              # index (in the pool) of the active chart
        saved_sync = user_prefs.get("chart_sync")
        self._sync = dict(SYNC_DEFAULTS, **(saved_sync if isinstance(saved_sync, dict) else {}))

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
        self.layout_combo.setToolTip("Chart layout: 1-3 charts side by side or stacked")
        self.sync_btn = _small_btn("⇄  Sync", tip="Link the charts in this layout (like TradingView)")
        self.sync_menu = QMenu(self)
        self._sync_acts = {}
        for key, label, tip in SYNC_OPTIONS:
            act = self.sync_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self._sync[key])
            act.setToolTip(tip)
            act.toggled.connect(lambda on, k=key: self._set_sync(k, on))
            self._sync_acts[key] = act
        self.sync_menu.setToolTipsVisible(True)
        self.sync_btn.clicked.connect(
            lambda: self.sync_menu.exec(self.sync_btn.mapToGlobal(self.sync_btn.rect().bottomLeft())))
        head.addWidget(self.sync_btn)
        head.addWidget(self.layout_combo)
        self.pop_btn = _small_btn("⧉  Pop out", tip="Open the chart in its own window")
        self.pop_btn.clicked.connect(self.pop_out_requested.emit)
        head.addWidget(self.pop_btn)
        self.dock_btn = _small_btn("⧉  Pop in", tip="Return the chart to the main window")
        self.dock_btn.clicked.connect(self.dock_requested.emit)
        self.dock_btn.hide()
        head.addWidget(self.dock_btn)
        lay.addLayout(head)

        # drawing toolbar (shared by every chart in the layout)
        tools = QHBoxLayout()
        tools.setSpacing(3)
        self._tool_btns: dict[str | None, QPushButton] = {}
        for key, text, tip in ((None, "↖", "Cursor (Esc)"),
                               ("trend", "╱  Trend", "Trend line: click two points, or drag"),
                               ("hline", "─  Horizontal", "Horizontal line: click a price"),
                               ("vline", "│  Vertical", "Vertical line: click a bar")):
            b = _small_btn(text, tip=tip)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            tools.addWidget(b)
            self._tool_btns[key] = b
        self.magnet_btn = _small_btn("🧲  Magnet", tip="Snap drawings and measurements to open/high/low/close "
                                                       "(hold Shift while drawing to snap once)")
        self.magnet_btn.setCheckable(True)
        self.magnet_btn.setChecked(bool(user_prefs.get("chart_magnet")))
        self.magnet_btn.toggled.connect(self._magnet_toggled)
        tools.addWidget(self.magnet_btn)
        clear_btn = _small_btn("🗑", 34, "Remove every drawing on this stock")
        clear_btn.clicked.connect(self._clear_drawings)
        tools.addWidget(clear_btn)
        hint = _flex_label(QLabel("Shift + drag = measure · Del = remove selected · Esc = cancel"))
        hint.setObjectName("dim")
        hint.setStyleSheet("font-size:11px;")
        tools.addWidget(hint, 1)
        lay.addLayout(tools)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        lay.addWidget(self.splitter, 1)
        saved = user_prefs.get("chart_tfs")
        tfs = saved if isinstance(saved, list) and len(saved) == 3 and all(t in TF_LABEL for t in saved) else DEFAULT_TFS
        if self._standalone:
            tfs = [standalone_tf] + [t for t in DEFAULT_TFS if t != standalone_tf][:2]
        self._pool = [ChartView(tf) for tf in tfs]
        for v in self._pool:
            v.tf_changed.connect(lambda v=v: self._on_tf(v))
            v.activated.connect(lambda v=v: self._activate(v))
            v.symbol_picked.connect(lambda symbol, name, v=v: self.request_symbol(symbol, name, v))
            v.cross_moved.connect(lambda t, v=v: self._on_cross(v, t))
            v.range_changed.connect(lambda a, b, v=v: self._on_range(v, a, b))
            v.drawn.connect(lambda: self.set_tool(None))
            v.detach_requested.connect(lambda v=v: open_detached(v))
            v.set_magnet(self.magnet_btn.isChecked())
        self._update_tool_btns(None)
        for v in self._pool:
            v.hide()
            self.splitter.addWidget(v)

        try:
            idx = 0 if self._standalone else int(user_prefs.get("chart_layout") or 0)
        except (TypeError, ValueError):
            idx = 0
        self.layout_combo.setCurrentIndex(min(max(idx, 0), len(LAYOUTS) - 1))
        self.layout_combo.currentIndexChanged.connect(self._layout_changed)
        self._build()
        watchlist.store.changed.connect(self._update_watch_btn)
        if self._standalone:
            self.pop_btn.hide()
            self.dock_btn.hide()

        # ↑ ↓ change ticker, ← → pan. Scoped to this widget so tables keep their own keys.
        for key, fn in (("Up", lambda: self.step_requested.emit(-1)),
                        ("Down", lambda: self.step_requested.emit(1)),
                        ("Left", lambda: self._pan(-10)), ("Right", lambda: self._pan(10)),
                        ("Shift+Left", lambda: self._pan(-50)), ("Shift+Right", lambda: self._pan(50)),
                        ("Escape", self._escape), ("Delete", self._delete_selected),
                        ("Backspace", self._delete_selected)):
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

    # -- drawing tools ----------------------------------------------------------
    def set_tool(self, tool: str | None) -> None:
        for v in self._pool:
            v.set_tool(tool)
        self._update_tool_btns(tool)
        if tool:
            self.setFocus()

    def _update_tool_btns(self, tool: str | None) -> None:
        for k, b in self._tool_btns.items():
            b.setChecked(k == tool)
            b.setStyleSheet(f"padding:4px 8px;{f'background:{theme.ACCENT};' if k == tool and k else ''}")

    def _magnet_toggled(self, on: bool) -> None:
        user_prefs.set("chart_magnet", on)
        self.magnet_btn.setStyleSheet(f"padding:4px 8px;{f'color:{theme.WARN};' if on else ''}")
        for v in self._pool:
            v.set_magnet(on)

    def _escape(self) -> None:
        for v in self._pool:
            v.cancel()
        self.set_tool(None)

    def _delete_selected(self) -> None:
        for v in self._views:
            if v.delete_selected():
                return

    def _clear_drawings(self) -> None:
        if self._symbol and self._views:
            self.active_view().clear_drawings()

    def set_scan_marker(self, iso_date: str | None, label: str = "") -> None:
        for v in self._pool:
            v.set_scan_marker(iso_date, label)

    # -- sync (only between the charts of THIS panel) ---------------------------
    def active_view(self) -> ChartView:
        return self._pool[self._active]

    def _others(self, v: ChartView) -> list[ChartView]:
        return [o for o in self._views if o is not v]

    def _set_sync(self, key: str, on: bool) -> None:
        self._sync[key] = on
        user_prefs.set("chart_sync", self._sync)
        self._update_sync_ui()
        a = self.active_view()
        if not on:
            if key == "crosshair":
                for o in self._others(a):
                    o.show_cross(None)
            return
        if key == "symbol" and a in self._wanted:
            self.request_symbol(*self._wanted[a], target=a)
        elif key == "interval":
            for o in self._others(a):
                o.set_tf(a.tf)
            self._save_tfs()
        if self._sync["time"] and key in ("time", "symbol", "interval"):
            self._push_time(a)

    def _update_sync_ui(self) -> None:
        on = [label for key, label, _ in SYNC_OPTIONS if self._sync[key]]
        multi = len(self._views) > 1
        self.sync_btn.setVisible(multi)
        self.sync_btn.setText("⇄  Sync" + (f" · {len(on)}" if on else ""))
        self.sync_btn.setToolTip("Linked: " + (", ".join(on) if on else "nothing") +
                                 "\nOnly charts in this layout are linked.")
        for v in self._pool:
            v.sym_label.setVisible(multi and not self._sync["symbol"])
            v.set_active_frame(multi and v is self.active_view())

    def _activate(self, v: ChartView) -> None:
        if v not in self._views or v is self.active_view():
            return
        self._active = self._pool.index(v)
        self._update_sync_ui()
        self._update_header()

    def _on_tf(self, v: ChartView) -> None:
        if self._sync["interval"]:
            for o in self._others(v):
                o.set_tf(v.tf)
        self._save_tfs()
        if self._sync["time"]:
            self._push_time(v)

    def _on_cross(self, v: ChartView, t) -> None:
        if self._sync["crosshair"]:
            for o in self._others(v):
                o.show_cross(t)

    def _on_range(self, v: ChartView, t0: float, t1: float) -> None:
        if self._sync["time"]:
            for o in self._others(v):
                o.apply_time_range(t0, t1)

    def _push_time(self, v: ChartView) -> None:
        r = v.time_range()
        if r:
            self._on_range(v, *r)

    # -- layout ---------------------------------------------------------------
    def _save_tfs(self) -> None:
        if not self._standalone:
            user_prefs.set("chart_tfs", [v.tf for v in self._pool])

    def _pan(self, bars: int) -> None:
        for v in self._views:
            v.pan(bars)

    def _build(self) -> None:
        """Show the first n pooled charts. Views are hidden, never deleted."""
        _, n, orient = LAYOUTS[self.layout_combo.currentIndex()]
        self.splitter.setOrientation(orient)
        if self._active >= n:
            self._active = 0
        active = self.active_view()
        for i, v in enumerate(self._pool):
            if i < n:
                newly = v.isHidden()
                v.show()
                if newly and self._sync["interval"] and i != self._active:
                    v.set_tf(self.active_view().tf)
                if newly and v not in self._wanted and active in self._wanted:
                    self._wanted[v] = self._wanted[active]
                    self._dirty.add(v)
                self.splitter.setStretchFactor(i, 1)
            else:
                v.hide()
        self._views = self._pool[:n]
        self._update_sync_ui()
        self._update_header()
        self._load_visible()

    def _layout_changed(self, idx: int) -> None:
        if not self._standalone:
            user_prefs.set("chart_layout", idx)
        self._build()

    def set_popped(self, popped: bool) -> None:
        if self._standalone:
            return
        self.pop_btn.setVisible(not popped)
        self.dock_btn.setVisible(popped)

    # -- data -----------------------------------------------------------------
    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._load_visible()

    def session_state(self) -> dict:
        return {"layout": self.layout_combo.currentIndex(), "sync": dict(self._sync),
                "active": self._active, "timeframes": [v.tf for v in self._pool],
                "symbols": [list(self._wanted[v]) if v in self._wanted else None for v in self._pool]}

    def restore_session(self, state: dict) -> None:
        if not isinstance(state, dict):
            return
        layout = state.get("layout", 0)
        if isinstance(layout, int) and 0 <= layout < len(LAYOUTS):
            self.layout_combo.setCurrentIndex(layout)
        sync = state.get("sync", {})
        if isinstance(sync, dict):
            for key, action in self._sync_acts.items():
                if isinstance(sync.get(key), bool):
                    action.setChecked(sync[key])
        for view, tf in zip(self._pool, state.get("timeframes", [])):
            if tf in TF_LABEL:
                view.set_tf(tf)
        symbols = state.get("symbols", [])
        # Populate each pane independently, even if symbol sync is enabled.
        sync_symbol = self._sync["symbol"]
        self._sync["symbol"] = False
        for view, item in zip(self._pool, symbols):
            if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) and isinstance(item[1], str):
                self.request_symbol(item[0], item[1], view)
        self._sync["symbol"] = sync_symbol
        active = state.get("active", 0)
        if isinstance(active, int) and 0 <= active < len(self._views):
            self._activate(self._pool[active])
        self._update_sync_ui()
        self._update_header()

    def visible_symbols(self) -> set[str]:
        if not self.isVisible() or self.window().isMinimized():
            return set()
        return {self._wanted[v][0] for v in self._views if v in self._wanted}

    def request_symbol(self, symbol: str, name: str = "", target: ChartView | None = None) -> None:
        target = target or self.active_view()
        for view in self._pool if self._sync["symbol"] else [target]:
            if self._wanted.get(view) != (symbol, name):
                self._wanted[view] = (symbol, name)
                if view._symbol() != symbol:
                    view.clear()
                    view.sym_label.setText(theme.display_symbol(symbol))
                self._dirty.add(view)
                if view in self._views:
                    self._opening.add(view)
        wanted = {symbol for symbol, _ in self._wanted.values()}
        self._live_bars = {s: bar for s, bar in self._live_bars.items() if s in wanted}
        self._update_header()
        self._load_visible()

    def _load_visible(self) -> None:
        from ui import services, workers

        symbols = self.visible_symbols()
        if not symbols:
            return
        for view in self._views:
            if view not in self._dirty:
                continue
            symbol, _ = self._wanted[view]
            if symbol in self._loads:
                continue
            token = self._loads[symbol] = object()
            opening = {v for v in self._views if self._wanted.get(v, (None,))[0] == symbol}
            if opening & self._opening:
                self._opening.difference_update(opening)
                bus.opened.emit(symbol)
            cached = nearby_chart_cache().get(symbol)
            if cached is not None:
                self._finish_load(symbol, token, cached)
                continue
            workers.run_task(
                lambda _p, symbol=symbol: services.load_chart(symbol),
                on_done=lambda daily, symbol=symbol, token=token: self._finish_load(symbol, token, daily),
                on_error=lambda _e, symbol=symbol, token=token: self._finish_load(symbol, token, None),
            )

    def _finish_load(self, symbol: str, token: object, daily: dict | None) -> None:
        if not isValid(self) or self._loads.get(symbol) is not token:
            return
        del self._loads[symbol]
        if symbol not in self.visible_symbols():
            return
        if daily is None:
            if self._symbol == symbol:
                self.sub.setText("Could not load prices")
            return
        live = self._live_bars.get(symbol)
        if live and daily["dates"] and daily["dates"][-1] >= live["trading_date"]:
            from ui import services
            if live["trading_date"] <= services.market_history_end().isoformat():
                self._live_bars.pop(symbol, None)
        for view in self._views:
            if view in self._dirty and self._wanted[view][0] == symbol:
                self._dirty.discard(view)
                self._opening.discard(view)
                view.set_data(self._with_live(daily), self._wanted[view][1])
        self._update_header()
        if self._sync["time"]:
            self._push_time(self.active_view())

    def _reload_prices(self, symbols: set[str] | None) -> None:
        for view, (symbol, _) in self._wanted.items():
            if symbols is None or symbol in symbols:
                self._dirty.add(view)
                self._loads.pop(symbol, None)
        self._load_visible()

    def _with_live(self, daily: dict) -> dict:
        record = self._live_bars.get(daily["symbol"])
        dates = daily["dates"]
        if not record or (dates and dates[-1] > record["trading_date"]):
            return daily
        append = not dates or dates[-1] != record["trading_date"]
        out = dict(daily)
        out["dates"] = [*dates, record["trading_date"]] if append else dates
        for key in ("open", "high", "low", "close", "volume"):
            out[key] = [*(daily[key] if append else daily[key][:-1]), record[key] or 0]
        return out

    def _update_live_prices(self, prices: dict[str, dict]) -> None:
        changed = {s: prices[s] for s in self.visible_symbols() & prices.keys()
                   if self._live_bars.get(s) != prices[s]}
        if not changed:
            return
        self._live_bars.update(changed)
        for view in self._views:
            if view._symbol() in changed and view._symbol() == self._wanted.get(view, (None,))[0]:
                view.set_data(self._with_live(view._daily), view._name)
        self._update_header()

    def clear(self, msg: str = "No price data") -> None:
        self._wanted.clear()
        self._dirty.clear()
        self._opening.clear()
        self._loads.clear()
        self._live_bars.clear()
        for v in self._pool:
            v.clear()
        self._update_header()
        self.sub.setText(msg)

    def _update_header(self) -> None:
        view = self.active_view()
        symbol, name = self._wanted.get(view, (None, ""))
        self._symbol = symbol
        self._update_watch_btn()
        if not symbol:
            self.title.setText("Select a stock to see its chart")
            self.sub.clear()
            return
        display = theme.display_symbol(symbol)
        title = f"{display}  {name}" if name and name != display else display
        if title != self.title.text():
            self.title.setText(title)
            self.title_changed.emit(title)
        if view._symbol() != symbol:
            self.sub.setText("Loading prices…")
            return
        d = view._daily
        if not d["dates"]:
            self.sub.setText("No price data for this symbol yet.")
            return
        last = d["close"][-1]
        prev = d["close"][-2] if len(d["close"]) > 1 else None
        chg = (last / prev - 1) * 100 if prev else 0
        self.sub.setText(f"{theme.fmt_price(last)}   {theme.fmt_pct(chg)}   ·   {d['dates'][-1]}"
                         f"   ·   scroll = zoom · drag = pan · double-click = reset"
                         + ("" if self._standalone else " · ↑↓ = next stock"))

    def show_data(self, d: dict, name: str = "") -> None:
        """Seed the panel with already loaded data, for example when detaching a chart."""
        targets = self._views if self._sync["symbol"] else [self.active_view()]
        for view in targets:
            self._wanted[view] = (d["symbol"], name)
            self._dirty.discard(view)
            view.set_data(d, name)
        self._update_header()
        if self._sync["time"]:
            self._push_time(self.active_view())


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


class DetachedChartWindow(QMainWindow):
    """One chart copied into its own window. Independent of the panel it came from (no sync, the
    list's ↑/↓ don't change it); closed windows are deleted."""
    _open: list["DetachedChartWindow"] = []      # keeps windows alive while open

    def __init__(self, src: ChartView | None = None):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("chartWindow")
        self.setStyleSheet(f"QMainWindow#chartWindow {{ background: {theme.BG_APP}; }}")
        self.resize(1100, 720)
        self.panel = ChartPanel(standalone_tf=src.tf if src else "D")
        self.setCentralWidget(self.panel)
        if src:
            self.panel.set_scan_marker(src._marker_date, src._marker_label)
            self.panel.show_data(src._daily, src._name)
            view = self.panel.active_view()
            r = src.time_range()
            if r:
                view.apply_time_range(*r)
        self.setWindowTitle(self.panel.title.text())
        self.panel.title_changed.connect(self.setWindowTitle)
        DetachedChartWindow._open.append(self)

    def closeEvent(self, ev) -> None:
        if self in DetachedChartWindow._open:
            DetachedChartWindow._open.remove(self)
        super().closeEvent(ev)


def open_symbol_window(symbol: str, name: str = "") -> DetachedChartWindow:
    win = DetachedChartWindow()
    win.panel.request_symbol(symbol, name)
    win.show()
    win.raise_()
    return win


def open_detached(src: ChartView) -> DetachedChartWindow | None:
    if not src._daily or not src._daily.get("dates"):
        return None
    win = DetachedChartWindow(src)
    win.show()
    win.raise_()
    bus.opened.emit(src._symbol())
    return win


# ---------------------------------------------------------------------------
# Host: a ChartPanel that can pop out into a window, and loads data itself
# ---------------------------------------------------------------------------

class ChartHost(QWidget):
    """Drop-in chart area: show_symbol(), pop-out/dock, ↑/↓ forwarded as step_requested."""
    step_requested = Signal(int)

    def __init__(self):
        super().__init__()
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
        self._pending: tuple[str, str, ChartView] | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(60)       # holding ↑/↓ shouldn't fire a load per row
        self._debounce.timeout.connect(self._load)

    def set_scan_marker(self, iso_date: str | None, label: str = "") -> None:
        self.panel.set_scan_marker(iso_date, label)

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 300)

    def show_symbol(self, symbol: str, name: str = "") -> None:
        self._pending = (symbol, name, self.panel.active_view())
        self._debounce.start()

    def clear(self, msg: str = "") -> None:
        self._pending = None
        self._debounce.stop()
        self.panel.clear(msg)

    def _load(self) -> None:
        if self._pending:
            pending, self._pending = self._pending, None
            self.panel.request_symbol(*pending)

    def pop_out(self) -> None:
        if self._win_open:
            self._win.raise_()
            return
        if self._win is None:                # created once, then reused (never deleted)
            self._win = ChartWindow()
            self._win.closed.connect(self.dock)
            self.panel.title_changed.connect(self._win.setWindowTitle)
        self._win.setWindowTitle(self.panel.title.text())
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
