"""
ui/chart_settings.py
====================
Per-timeframe chart settings (chart type + moving averages), saved in user_prefs.

Defaults
--------
Daily   : SMA 50 / 150 / 200 on price, SMA 50 on volume
Weekly  : SMA 30 on price
Monthly : none
RS      : Minervini RS rating pane (Daily on, Weekly/Monthly off)
"""

from __future__ import annotations

import copy
import logging

from PySide6.QtCore import QObject, Signal

from config import user_prefs

logger = logging.getLogger(__name__)

MA_COLORS = ["#F5A524", "#29B6F6", "#B388FF", "#66BB6A", "#EC407A", "#FFEE58"]
MAX_MAS = 6


RS_COLOR = "#26C6DA"


def _rs(on: bool) -> dict:
    return {"on": on, "color": RS_COLOR}


def _ma(kind: str, period: int, color: str, on: bool = True) -> dict:
    return {"on": on, "kind": kind, "period": period, "color": color}


DEFAULTS: dict[str, dict] = {
    "D": {"type": "candles",
          "mas": [_ma("SMA", 50, MA_COLORS[0]), _ma("SMA", 150, MA_COLORS[1]), _ma("SMA", 200, MA_COLORS[2])],
          "vol_ma": _ma("SMA", 50, MA_COLORS[0]), "rs": _rs(True)},
    "W": {"type": "candles", "mas": [_ma("SMA", 30, MA_COLORS[0])],
          "vol_ma": _ma("SMA", 10, MA_COLORS[0], on=False), "rs": _rs(False)},
    "M": {"type": "candles", "mas": [], "vol_ma": _ma("SMA", 6, MA_COLORS[0], on=False),
          "rs": _rs(False)},
}


class ChartSettings(QObject):
    changed = Signal(str)          # timeframe key whose settings changed

    def __init__(self):
        super().__init__()
        self._cfg = copy.deepcopy(DEFAULTS)
        try:
            saved = user_prefs.get("chart_settings") or {}
            for tf in self._cfg:
                if isinstance(saved.get(tf), dict):
                    self._cfg[tf].update(saved[tf])
        except Exception:  # a corrupt prefs file must never stop the app
            logger.warning("Could not read chart settings; using defaults", exc_info=True)

    def get(self, tf: str) -> dict:
        return self._cfg[tf]

    def set(self, tf: str, cfg: dict) -> None:
        self._cfg[tf] = cfg
        self._save()
        self.changed.emit(tf)

    def set_type(self, tf: str, chart_type: str) -> None:
        self._cfg[tf]["type"] = chart_type
        self._save()
        self.changed.emit(tf)

    def reset(self, tf: str) -> None:
        self._cfg[tf] = copy.deepcopy(DEFAULTS[tf])
        self._save()
        self.changed.emit(tf)

    def _save(self) -> None:
        user_prefs.set("chart_settings", self._cfg)


settings = ChartSettings()
