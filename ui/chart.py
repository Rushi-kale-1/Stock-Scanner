"""Candlestick + volume chart (pyqtgraph) in the app's dark theme."""

from __future__ import annotations

from datetime import datetime

import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter, QPicture
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui import theme

pg.setConfigOptions(antialias=False, background=theme.BG_PANEL, foreground=theme.TEXT_DIM)


class _Candles(pg.GraphicsObject):
    def __init__(self, xs, o, h, l, c):
        super().__init__()
        self.pic = QPicture()
        p = QPainter(self.pic)
        w = 0.35
        for x, o_, h_, l_, c_ in zip(xs, o, h, l, c):
            if None in (o_, h_, l_, c_):
                continue
            col = pg.mkColor(theme.UP if c_ >= o_ else theme.DOWN)
            p.setPen(pg.mkPen(col))
            p.setBrush(pg.mkBrush(col))
            p.drawLine(QPointF(x, l_), QPointF(x, h_))
            p.drawRect(QRectF(x - w, o_, w * 2, c_ - o_))
        p.end()
        self._rect = QRectF(self.pic.boundingRect())

    def paint(self, p, *_):
        p.drawPicture(0, 0, self.pic)

    def boundingRect(self):
        return self._rect


def _sma(vals: list, n: int):
    out, run = [], 0.0
    for i, v in enumerate(vals):
        run += v or 0
        if i >= n:
            run -= vals[i - n] or 0
        out.append(run / n if i >= n - 1 else None)
    return out


class ChartPanel(QWidget):
    """Shows one symbol; call show_data(chart_dict) from services.load_chart."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Select a stock to see its chart")
        self.title.setObjectName("sectionTitle")
        self.sub = QLabel("")
        self.sub.setObjectName("dim")
        self.glw = pg.GraphicsLayoutWidget()
        lay.addWidget(self.title)
        lay.addWidget(self.sub)
        lay.addWidget(self.glw, 1)
        self.price = self.glw.addPlot(row=0, col=0)
        self.vol = self.glw.addPlot(row=1, col=0)
        self.glw.ci.layout.setRowStretchFactor(0, 4)
        self.glw.ci.layout.setRowStretchFactor(1, 1)
        self.vol.setXLink(self.price)
        for p in (self.price, self.vol):
            p.showGrid(x=False, y=True, alpha=0.15)
            p.setMenuEnabled(False)
        self._dates: list[str] = []
        self.price.getAxis("bottom").setStyle(showValues=False)

    def clear(self, msg: str = "No price data") -> None:
        self.price.clear()
        self.vol.clear()
        self.sub.setText(msg)

    def show_data(self, d: dict, name: str = "") -> None:
        self.price.clear()
        self.vol.clear()
        self._dates = d["dates"]
        self.title.setText(f"{theme.clean_symbol(d['symbol'])}  {name}".strip())
        if not self._dates:
            self.sub.setText("No price data for this symbol")
            return
        xs = list(range(len(self._dates)))
        self.price.addItem(_Candles(xs, d["open"], d["high"], d["low"], d["close"]))
        for n, col in ((50, "#F5A524"), (200, "#B388FF")):
            ys = _sma(d["close"], n)
            pts = [(x, y) for x, y in zip(xs, ys) if y is not None]
            if pts:
                self.price.plot([p[0] for p in pts], [p[1] for p in pts],
                                pen=pg.mkPen(col, width=1.2), name=f"SMA {n}")
        colors = [pg.mkBrush(theme.UP if (c or 0) >= (o or 0) else theme.DOWN)
                  for o, c in zip(d["open"], d["close"])]
        self.vol.addItem(pg.BarGraphItem(x=xs, height=d["volume"], width=0.7, brushes=colors, pen=None))
        last, prev = d["close"][-1], d["close"][-2] if len(d["close"]) > 1 else None
        chg = (last / prev - 1) * 100 if prev else 0
        self.sub.setText(f"{theme.fmt_price(last)}   {theme.fmt_pct(chg)}   ·  {self._dates[-1]}   ·  SMA 50 / 200")
        ax = self.vol.getAxis("bottom")
        step = max(1, len(xs) // 8)
        ax.setTicks([[(i, self._dates[i][2:7]) for i in xs[::step]]])
        self.price.setXRange(max(0, len(xs) - 130), len(xs) + 2)
        self.price.enableAutoRange(axis="y")
