"""
ui/theme.py
===========
Dark theme, colours, fonts and number formatting shared by all screens.

Conventions follow common market-data apps (TradingView style):
green = up, red = down, tabular monospaced digits for prices and tickers.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------
BG_APP     = "#0F1115"
BG_PANEL   = "#171A21"
BG_RAISED  = "#1F232C"
BG_HOVER   = "#262B36"
BORDER     = "#2A2F3A"

TEXT       = "#E6E8EC"
TEXT_DIM   = "#8B93A1"

UP         = "#26A69A"   # gains
DOWN       = "#EF5350"   # losses
ACCENT     = "#2962FF"   # buttons / selection
WARN       = "#F5A524"

UP_COLOR   = QColor(UP)
DOWN_COLOR = QColor(DOWN)


def mono_font(size: int = 12) -> QFont:
    """Monospaced font so digits line up in columns."""
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setFamilies(["SF Mono", "Menlo", "Monaco"])
    f.setPointSize(size)
    return f


STYLESHEET = f"""
* {{ color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG_APP}; }}
QWidget {{ background: transparent; font-size: 13px; }}
QLabel {{ background: transparent; }}

/* Sidebar */
QListWidget#sidebar {{
    background: {BG_PANEL}; border: none; border-right: 1px solid {BORDER};
    padding: 10px 8px; outline: 0;
}}
QListWidget#sidebar::item {{
    padding: 9px 12px; border-radius: 6px; margin: 1px 0; color: {TEXT_DIM};
}}
QListWidget#sidebar::item:hover {{ background: {BG_HOVER}; color: {TEXT}; }}
QListWidget#sidebar::item:selected {{ background: {BG_RAISED}; color: {TEXT}; }}

/* Dialogs */
QDialog, QMessageBox, QInputDialog, QColorDialog {{ background: {BG_PANEL}; }}
QSpinBox {{
    background: {BG_RAISED}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 5px 8px; min-height: 20px;
}}
QSpinBox:disabled {{ color: {TEXT_DIM}; }}
QCheckBox {{ spacing: 8px; }}
QMenu {{ background: {BG_RAISED}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACCENT}; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 10px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {TEXT_DIM}; }}

/* Tabs */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_DIM}; padding: 7px 14px; margin-right: 2px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}

/* Cards */
QFrame#card {{
    background: {BG_PANEL}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QLabel#cardTitle {{ color: {TEXT_DIM}; font-size: 11px; }}
QLabel#cardValue {{ font-size: 22px; font-weight: 600; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: 600; }}
QLabel#sectionTitle {{ font-size: 14px; font-weight: 600; }}
QLabel#dim {{ color: {TEXT_DIM}; }}

/* Buttons */
QPushButton {{
    background: {BG_RAISED}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 7px 14px;
}}
QPushButton:hover {{ background: {BG_HOVER}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; }}
QPushButton#primary {{ background: {ACCENT}; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #3A72FF; }}

/* Inputs */
QComboBox, QLineEdit, QDateEdit {{
    background: {BG_RAISED}; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 6px 10px; min-height: 20px;
}}
QComboBox QAbstractItemView {{
    background: {BG_RAISED}; selection-background-color: {ACCENT}; border: 1px solid {BORDER};
}}

/* Tables */
QTableView, QTableWidget {{
    background: {BG_PANEL}; alternate-background-color: #1A1E26;
    border: 1px solid {BORDER}; border-radius: 8px; gridline-color: transparent;
    selection-background-color: {ACCENT};
}}
QHeaderView::section {{
    background: {BG_RAISED}; color: {TEXT_DIM}; border: none;
    border-bottom: 1px solid {BORDER}; padding: 7px 10px; font-weight: 600;
}}
QTableView::item {{ padding: 4px 8px; }}

/* Scrollbars */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-width: 30px; }}

/* Calendar popup (QDateEdit). Its grid is a QTableView, so undo the table padding above. */
QCalendarWidget {{ background: {BG_PANEL}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: {BG_RAISED}; border-bottom: 1px solid {BORDER}; min-height: 34px;
}}
QCalendarWidget QToolButton {{
    color: {TEXT}; background: transparent; border: none; border-radius: 4px;
    padding: 4px 8px; font-weight: 600; font-size: 13px;
}}
QCalendarWidget QToolButton:hover {{ background: {BG_HOVER}; }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
QCalendarWidget QToolButton#qt_calendar_prevmonth, QCalendarWidget QToolButton#qt_calendar_nextmonth {{
    min-width: 24px; font-size: 15px;
}}
QCalendarWidget QSpinBox {{
    background: {BG_PANEL}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 4px;
    padding: 2px 4px; selection-background-color: {ACCENT}; min-width: 60px;
}}
QCalendarWidget QMenu {{ background: {BG_RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}
QCalendarWidget QMenu::item:selected {{ background: {ACCENT}; }}
QCalendarWidget QTableView {{
    background: {BG_PANEL}; border: none; border-radius: 0; outline: 0;
    selection-background-color: {ACCENT}; selection-color: #FFFFFF; alternate-background-color: {BG_PANEL};
}}
QCalendarWidget QTableView::item {{ padding: 0px; }}
QCalendarWidget QAbstractItemView:disabled {{ color: #4A5160; }}

QStatusBar {{ background: {BG_PANEL}; border-top: 1px solid {BORDER}; color: {TEXT_DIM}; }}
QToolTip {{ background: {BG_RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}
"""

# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def clean_symbol(symbol: str) -> str:
    """'RELIANCE.NS' -> 'RELIANCE'."""
    return symbol.removesuffix(".NS").removesuffix(".BO")


def display_symbol(symbol: str) -> str:
    """Ticker for stocks, plain name for indices ('^NSEBANK' -> 'Nifty Bank')."""
    from config.indices import INDEX_NAMES
    return INDEX_NAMES.get(symbol) or clean_symbol(symbol)


def fmt_indian(value: float, decimals: int = 2) -> str:
    """Indian digit grouping: 1234567.5 -> '12,34,567.50'."""
    neg = value < 0
    s = f"{abs(value):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    out = whole + (f".{frac}" if decimals else "")
    return f"-{out}" if neg else out


def fmt_price(value: float) -> str:
    return f"₹{fmt_indian(value)}"


def fmt_pct(value: float) -> str:
    """Always signed, with a direction arrow: '▲ +1.20%'."""
    arrow = "▲" if value > 0 else "▼" if value < 0 else "•"
    return f"{arrow} {value:+.2f}%"


def change_color(value: float) -> QColor:
    return UP_COLOR if value > 0 else DOWN_COLOR if value < 0 else QColor(TEXT_DIM)
