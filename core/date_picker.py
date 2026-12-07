"""
core/date_picker.py
===================
Modern Dual-Pane Calendar Date and Date-Range Picker with native Tkinter GUI Popups
and graceful terminal text fallbacks.

Key Architecture:
- Dual-Pane Side-by-Side Interface for Date Ranges (Start Date | End Date)
- Simultaneous display of Year, Month, and Day sections within each pane
- Zero view-switching / zero ghost rendering artifacts on macOS Aqua
- Warm peach/orange selection accent (#FFB978) on dark graphite theme (#12151B)
- Real-time date validation, leap-year and month-boundary day clamping
- Full support for quick-range presets (15d, 30d, 3m, 6m, 1y, 2y, 3y, 5y, Current Month, Last Month, YTD)
"""

from __future__ import annotations

import os
# Suppress macOS Tkinter deprecation warning
os.environ["TK_SILENCE_DEPRECATION"] = "1"

import calendar
import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable

from dateutil.relativedelta import relativedelta
from rich.console import Console
from rich.prompt import Prompt

logger = logging.getLogger(__name__)
console = Console()

# ---------------------------------------------------------------------------
# Visual Theme (Dark Graphite with Warm Peach Accent matching reference UI)
# ---------------------------------------------------------------------------
BG_WINDOW = "#12151B"
BG_CARD = "#1A1E26"
BORDER_CARD = "#2C3240"
BG_BTN_UNSELECTED = "#222733"
BG_DAY = "#202632"
BG_DAY_DISABLED = "#1A1E26"
FG_BTN_UNSELECTED = "#E2E8F0"
BG_BTN_SELECTED = "#FFB978"
FG_BTN_SELECTED = "#12151B"
FG_MUTED = "#94A3B8"
FG_TEXT = "#F1F5F9"
FG_DATE = "#FFB978"
BG_CONFIRM = "#FFB978"
FG_CONFIRM = "#12151B"
BG_CANCEL = "#262B36"
FG_CANCEL = "#E2E8F0"


def is_gui_available() -> bool:
    """Return True if Tkinter GUI display is supported in current environment."""
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.destroy()
        return True
    except Exception as exc:
        logger.debug("Tkinter GUI not available: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Modular Reusable Calendar Pane
# ---------------------------------------------------------------------------
class CalendarPane:
    """
    Reusable calendar pane displaying Year, Month, and Day simultaneously.
    All buttons are created ONCE in _build_ui and NEVER destroyed.
    Selection changes are reflected by updating button text/colors only.
    This is the only approach that reliably avoids macOS Aqua ghost artifacts.
    """

    def __init__(
        self,
        parent,
        title: str,
        initial_date,
        on_change_callback,
        min_date=None,
        max_date=None,
    ):
        import tkinter as tk
        self.tk = tk
        self.parent = parent
        self.title = title
        self.on_change_callback = on_change_callback
        self.min_date = min_date
        self.max_date = max_date

        self.selected_year = initial_date.year
        self.selected_month = initial_date.month
        self.selected_day = initial_date.day
        self.year_window_start = self.selected_year - 2

        self.frame = tk.Frame(
            parent,
            bg=BG_CARD,
            bd=1,
            relief="solid",
            highlightbackground=BORDER_CARD,
            highlightcolor=BORDER_CARD,
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        self._build_ui()
        # Tk on macOS can map canvas widgets before their initial drawing is
        # committed. Redraw after the pane becomes visible so day numbers and
        # the selected-date tile are always painted in both range panes.
        self.frame.bind("<Map>", self._redraw_when_visible, add="+")

    def _redraw_when_visible(self, _event=None):
        """Repaint dynamic calendar cells after Tk maps this pane."""
        self.frame.after_idle(self.render_all)

    def _build_ui(self):
        tk = self.tk

        # Header
        header = tk.Frame(self.frame, bg=BG_CARD)
        header.pack(fill="x", pady=(0, 8))
        tk.Label(header, text=f"\U0001f4c5 {self.title}",
                 font=("Helvetica", 11, "bold"), fg=FG_TEXT, bg=BG_CARD).pack(side="left")
        self.lbl_date = tk.Label(header, text="",
                                  font=("Helvetica", 9, "bold"), fg=FG_DATE, bg=BG_CARD)
        self.lbl_date.pack(side="right")

        # Section 1: Year
        sec_year = tk.Frame(self.frame, bg=BG_CARD)
        sec_year.pack(fill="x", pady=(2, 6))

        hdr_y = tk.Frame(sec_year, bg=BG_CARD)
        hdr_y.pack(fill="x", pady=(0, 4))
        tk.Label(hdr_y, text="1. Select Year",
                 font=("Helvetica", 9, "bold"), fg=FG_MUTED, bg=BG_CARD).pack(side="left")
        nav_y = tk.Frame(hdr_y, bg=BG_CARD)
        nav_y.pack(side="right")
        tk.Button(nav_y, text="\u2039", font=("Helvetica", 10, "bold"),
                  bg=BG_BTN_UNSELECTED, fg=FG_BTN_UNSELECTED,
                  activebackground="#2C3342", activeforeground="#FFFFFF",
                  relief="flat", bd=0, cursor="hand2", padx=6, pady=2,
                  command=self._prev_years).pack(side="left", padx=(0, 2))
        tk.Button(nav_y, text="\u203a", font=("Helvetica", 10, "bold"),
                  bg=BG_BTN_UNSELECTED, fg=FG_BTN_UNSELECTED,
                  activebackground="#2C3342", activeforeground="#FFFFFF",
                  relief="flat", bd=0, cursor="hand2", padx=6, pady=2,
                  command=self._next_years).pack(side="left")

        # 5 year buttons - created once
        self.grid_year = tk.Frame(sec_year, bg=BG_CARD)
        self.grid_year.pack(fill="x")
        self._year_btns = []
        for idx in range(5):
            self.grid_year.grid_columnconfigure(idx, weight=1)
            btn = self._make_picker_cell(self.grid_year, font=("Helvetica", 10, "normal"), pady=4)
            btn.grid(row=0, column=idx, padx=3, pady=2, sticky="ew")
            self._year_btns.append(btn)

        tk.Frame(self.frame, bg=BORDER_CARD, height=1).pack(fill="x", pady=(0, 4))

        # Section 2: Month
        sec_month = tk.Frame(self.frame, bg=BG_CARD)
        sec_month.pack(fill="x", pady=(0, 4))
        tk.Label(sec_month, text="2. Select Month",
                 font=("Helvetica", 9, "bold"), fg=FG_MUTED, bg=BG_CARD).pack(anchor="w", pady=(0, 4))

        # 12 month buttons - created once
        self.grid_month = tk.Frame(sec_month, bg=BG_CARD)
        self.grid_month.pack(fill="x")
        self._month_btns = []
        _mnames = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
        for c in range(6):
            self.grid_month.grid_columnconfigure(c, weight=1)
        for idx, m_name in enumerate(_mnames, start=1):
            r = 0 if idx <= 6 else 1
            c = (idx - 1) % 6
            btn = self._make_picker_cell(
                self.grid_month,
                text=m_name,
                font=("Helvetica", 9, "normal"),
                pady=4,
            )
            btn.grid(row=r, column=c, padx=2, pady=2, sticky="ew")
            self._month_btns.append(btn)

        tk.Frame(self.frame, bg=BORDER_CARD, height=1).pack(fill="x", pady=(0, 4))

        # Section 3: Day
        sec_day = tk.Frame(self.frame, bg=BG_CARD)
        sec_day.pack(fill="x", pady=(0, 2))
        tk.Label(sec_day, text="3. Select Day",
                 font=("Helvetica", 9, "bold"), fg=FG_MUTED, bg=BG_CARD).pack(anchor="w", pady=(0, 4))

        # Fixed weekday header
        d_hdr = tk.Frame(sec_day, bg=BG_CARD)
        d_hdr.pack(fill="x", pady=(0, 2))
        for ci, dn in enumerate(["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]):
            d_hdr.grid_columnconfigure(ci, weight=1)
            color = "#F87171" if dn == "Sun" else ("#94A3B8" if dn == "Sat" else FG_MUTED)
            tk.Label(d_hdr, text=dn, font=("Helvetica", 8, "bold"),
                     fg=color, bg=BG_CARD, width=3).grid(row=0, column=ci, padx=1, pady=1)

        # 42 day slots. Native buttons are used here because Tk Canvas day
        # cells can fail to paint on macOS even after the window is mapped.
        self.grid_day = tk.Frame(sec_day, bg=BG_CARD)
        self.grid_day.pack(fill="x")
        self._day_btns = []
        for c in range(7):
            self.grid_day.grid_columnconfigure(c, weight=1)
        for r in range(6):
            for c in range(7):
                btn = self._make_picker_cell(
                    self.grid_day,
                    text="",
                    font=("Helvetica", 9),
                    pady=4,
                )
                btn.grid(row=r, column=c, padx=1, pady=1, sticky="ew")
                self._day_btns.append(btn)

        self.render_all()

    # --- render methods: update only, never create/destroy ---

    def render_all(self):
        self.render_header()
        self.render_years()
        self.render_months()
        self.render_days()

    def render_header(self):
        self.lbl_date.config(text=f"Selected: {self.get_date().strftime('%b %d, %Y')}")

    def _make_picker_cell(self, parent, **kwargs):
        """Create a native button so every date cell receives click events reliably."""
        return self.tk.Button(
            parent,
            bg=BG_BTN_UNSELECTED,
            fg=FG_BTN_UNSELECTED,
            bd=0,
            relief="flat",
            padx=4,
            highlightthickness=0,
            activebackground="#2C3342",
            activeforeground="#FFFFFF",
            cursor="hand2",
            **kwargs,
        )

    @staticmethod
    def _configure_picker_cell(widget, *, text, font, bg, fg, selected, disabled, command):
        """Update the visual state and click binding of one picker cell."""
        widget.config(
            text=text,
            font=font,
            bg=bg,
            fg=fg,
            activebackground=BG_BTN_SELECTED if selected else "#2C3342",
            activeforeground=FG_BTN_SELECTED if selected else "#FFFFFF",
            cursor="arrow" if disabled else "hand2",
            state="disabled" if disabled else "normal",
            command=command,
            relief="solid" if selected else "flat",
            bd=1 if selected else 0,
            highlightthickness=1 if selected else 0,
            highlightbackground=BG_BTN_SELECTED if selected else bg,
            highlightcolor=BG_BTN_SELECTED if selected else bg,
        )

    def render_years(self):
        for idx, btn in enumerate(self._year_btns):
            yr = self.year_window_start + idx
            is_sel = (yr == self.selected_year)
            disabled = bool(
                (self.min_date and yr < self.min_date.year) or
                (self.max_date and yr > self.max_date.year)
            )
            bg = BG_BTN_SELECTED if is_sel else ("#1A1E26" if disabled else BG_BTN_UNSELECTED)
            fg = FG_BTN_SELECTED if is_sel else ("#475569" if disabled else FG_BTN_UNSELECTED)
            self._configure_picker_cell(
                btn,
                text=str(yr),
                font=("Helvetica", 10, "bold" if is_sel else "normal"),
                bg=bg,
                fg=fg,
                selected=is_sel,
                disabled=disabled,
                command=lambda y=yr: self._on_year_click(y),
            )

    def render_months(self):
        for idx, btn in enumerate(self._month_btns, start=1):
            is_sel = (idx == self.selected_month)
            disabled = bool(
                (self.min_date and (self.selected_year, idx) < (self.min_date.year, self.min_date.month)) or
                (self.max_date and (self.selected_year, idx) > (self.max_date.year, self.max_date.month))
            )
            bg = BG_BTN_SELECTED if is_sel else ("#1A1E26" if disabled else BG_BTN_UNSELECTED)
            fg = FG_BTN_SELECTED if is_sel else ("#475569" if disabled else FG_BTN_UNSELECTED)
            self._configure_picker_cell(
                btn,
                text=btn.cget("text"),
                font=("Helvetica", 9, "bold" if is_sel else "normal"),
                bg=bg,
                fg=fg,
                selected=is_sel,
                disabled=disabled,
                command=lambda m=idx: self._on_month_click(m),
            )

    def render_days(self):
        import calendar as _cal
        slots = []
        for week in _cal.monthcalendar(self.selected_year, self.selected_month):
            slots.extend(week)
        while len(slots) < 42:
            slots.append(0)

        for slot_idx, btn in enumerate(self._day_btns):
            day_num = slots[slot_idx]
            col = slot_idx % 7
            if day_num == 0:
                self._render_day_cell(btn, "", BG_CARD, BG_CARD, False, True, lambda: None)
                continue

            from datetime import date as _date
            is_sel = (day_num == self.selected_day)
            cur_dt = _date(self.selected_year, self.selected_month, day_num)
            disabled = bool(
                (self.min_date and cur_dt < self.min_date) or
                (self.max_date and cur_dt > self.max_date)
            )
            bg = BG_BTN_SELECTED if is_sel else (BG_DAY_DISABLED if disabled else BG_DAY)
            if is_sel:
                fg = FG_BTN_SELECTED
            elif disabled:
                fg = "#475569"
            elif col == 6:
                fg = "#F87171"
            elif col == 5:
                fg = "#94A3B8"
            else:
                fg = FG_BTN_UNSELECTED
            self._render_day_cell(
                btn,
                str(day_num),
                bg,
                fg,
                is_sel,
                disabled,
                lambda d=day_num: self._on_day_click(d),
            )

    def _render_day_cell(self, widget, text, bg, fg, selected, disabled, command):
        """Paint a reliable, clickable native day tile."""
        self._configure_picker_cell(
            widget,
            text=text,
            font=("Helvetica", 9, "bold" if selected else "normal"),
            bg=bg,
            fg=fg,
            selected=selected,
            disabled=disabled,
            command=command,
        )

    def _clamp_day(self):
        import calendar as _cal
        _, max_days = _cal.monthrange(self.selected_year, self.selected_month)
        if self.selected_day > max_days:
            self.selected_day = max_days
        from datetime import date as _date
        cur_dt = _date(self.selected_year, self.selected_month, self.selected_day)
        if self.min_date and cur_dt < self.min_date:
            self.selected_day = self.min_date.day
        if self.max_date and cur_dt > self.max_date:
            self.selected_day = self.max_date.day

    def _prev_years(self):
        self.year_window_start -= 5
        self.render_years()

    def _next_years(self):
        self.year_window_start += 5
        self.render_years()

    def _on_year_click(self, yr: int):
        self.selected_year = yr
        self._clamp_day()
        self.render_header()
        self.render_years()
        self.render_days()
        self.on_change_callback(self.get_date())

    def _on_month_click(self, mo: int):
        self.selected_month = mo
        self._clamp_day()
        self.render_header()
        self.render_months()
        self.render_days()
        self.on_change_callback(self.get_date())

    def _on_day_click(self, dy: int):
        self.selected_day = dy
        self.render_header()
        self.render_days()
        self.on_change_callback(self.get_date())

    def get_date(self):
        from datetime import date as _date
        return _date(self.selected_year, self.selected_month, self.selected_day)

    def set_date(self, dt):
        self.selected_year = dt.year
        self.selected_month = dt.month
        self.selected_day = dt.day
        if dt.year < self.year_window_start or dt.year >= self.year_window_start + 5:
            self.year_window_start = dt.year - 2
        self.render_all()



# ---------------------------------------------------------------------------
# Single Date Calendar Dialog
# ---------------------------------------------------------------------------
class SingleCalendarDialog:
    """
    Modal dialog displaying a modern single calendar pane where Year, Month,
    and Day sections are all visible simultaneously.
    """

    def __init__(
        self,
        title: str = "Select Date",
        subtitle: str = "Select Date",
        initial_date: date | None = None,
        min_date: date | None = None,
        max_date: date | None = None,
    ):
        import tkinter as tk
        self.tk = tk
        self.result: date | None = None
        self.title_text = title
        self.subtitle_text = subtitle
        self.min_date = min_date
        self.max_date = max_date

        today = date.today()
        base = initial_date or today

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(title)
        self.root.resizable(False, False)
        self.root.configure(bg=BG_WINDOW)

        # Main wrapper container
        container = tk.Frame(self.root, bg=BG_WINDOW, padx=16, pady=12)
        container.pack(fill="both", expand=True)

        # 1. Summary Card
        self.summary_card = tk.Frame(
            container,
            bg=BG_CARD,
            bd=1,
            relief="solid",
            highlightbackground=BORDER_CARD,
            highlightcolor=BORDER_CARD,
            highlightthickness=1,
            padx=16,
            pady=8,
        )
        self.summary_card.pack(fill="x", pady=(0, 10))

        self.lbl_sum = tk.Label(
            self.summary_card,
            text="",
            font=("Helvetica", 10, "bold"),
            fg=FG_TEXT,
            bg=BG_CARD,
        )
        self.lbl_sum.pack(anchor="center")

        # 2. Single Calendar Pane
        self.pane = CalendarPane(
            container,
            title="Date",
            initial_date=base,
            on_change_callback=self._on_date_changed,
            min_date=self.min_date,
            max_date=self.max_date,
        )
        self.pane.frame.pack(fill="both", expand=True, pady=(0, 10))

        # 3. Footer
        footer = tk.Frame(container, bg=BG_WINDOW)
        footer.pack(fill="x")

        tk.Button(
            footer,
            text="Confirm Date",
            command=self._on_confirm,
            bg=BG_CONFIRM,
            fg=FG_CONFIRM,
            font=("Helvetica", 10, "bold"),
            activebackground="#FFA756",
            activeforeground="#000000",
            relief="flat",
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
        ).pack(side="right", padx=(6, 0))

        tk.Button(
            footer,
            text="Cancel",
            command=self._on_cancel,
            bg=BG_CANCEL,
            fg=FG_CANCEL,
            font=("Helvetica", 10),
            activebackground="#333A4A",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
        ).pack(side="right")

        self.root.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.root.bind("<Escape>", lambda e: self._on_cancel())

        self._update_summary()

    @property
    def selected_year(self) -> int:
        return self.pane.selected_year

    @selected_year.setter
    def selected_year(self, val: int):
        self.pane.selected_year = val
        self.pane._clamp_day()
        self.pane.render_all()
        self._update_summary()

    @property
    def selected_month(self) -> int:
        return self.pane.selected_month

    @selected_month.setter
    def selected_month(self, val: int):
        self.pane.selected_month = val
        self.pane._clamp_day()
        self.pane.render_all()
        self._update_summary()

    @property
    def selected_day(self) -> int:
        return self.pane.selected_day

    @selected_day.setter
    def selected_day(self, val: int):
        self.pane.selected_day = val
        self.pane.render_all()
        self._update_summary()

    @property
    def current_year(self) -> int:
        return self.pane.selected_year

    @property
    def current_month(self) -> int:
        return self.pane.selected_month

    @property
    def current_day(self) -> int:
        return self.pane.selected_day

    @property
    def decade_start(self) -> int:
        return self.pane.year_window_start

    @decade_start.setter
    def decade_start(self, val: int):
        self.pane.year_window_start = val
        self.pane.render_years()

    @property
    def current_step(self) -> str:
        return "day"

    def _on_date_changed(self, dt: date):
        self._update_summary()

    def _update_summary(self):
        dt = self.pane.get_date()
        self.lbl_sum.config(text=f"📅 Selected Date: {dt.strftime('%b %d, %Y')} ✏️")

    # Compatibility methods
    def _prev_decade(self):
        self.pane.year_window_start -= 12
        self.pane.render_years()

    def _next_decade(self):
        self.pane.year_window_start += 12
        self.pane.render_years()

    def _on_year_chosen(self, year: int):
        self.pane._on_year_click(year)
        self._update_summary()

    def _on_month_chosen(self, month: int):
        self.pane._on_month_click(month)
        self._update_summary()

    def _on_day_chosen(self, day: int):
        self.pane._on_day_click(day)
        self.result = self.pane.get_date()
        self._update_summary()

    def show_year_view(self):
        pass

    def show_month_view(self):
        pass

    def show_day_view(self):
        pass

    def _on_confirm(self):
        self.result = self.pane.get_date()
        self.root.quit()
        self.root.destroy()

    def _on_cancel(self):
        self.result = None
        self.root.quit()
        self.root.destroy()

    def show(self) -> date | None:
        """Center window, focus, and wait for user selection."""
        self.root.update_idletasks()
        w = max(420, self.root.winfo_reqwidth())
        h = max(460, self.root.winfo_reqheight())
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after_idle(self.root.attributes, "-topmost", False)
        self.root.focus_force()
        self.root.mainloop()
        return self.result


# ---------------------------------------------------------------------------
# Dual-Pane Date Range Calendar Dialog
# ---------------------------------------------------------------------------
class DateRangeDialog:
    """
    Modal dialog displaying a side-by-side dual-pane date range picker.
    - Left pane: Start Date
    - Right pane: End Date
    Both panes remain visible simultaneously and update independently.
    All three sections (Year, Month, Day) are always visible in each pane.
    """

    def __init__(
        self,
        title: str = "Select Date Range",
        label: str = "Date Range",
        initial_start: date | None = None,
        initial_end: date | None = None,
        min_date: date | None = None,
        max_date: date | None = None,
    ):
        import tkinter as tk
        self.tk = tk
        self.result: tuple[date, date] | None = None
        self.label_name = label
        self.min_date = min_date
        self.max_date = max_date
        self.active_target: str = "start"

        today = date.today()
        if initial_start:
            s_init = initial_start
        else:
            s_init = today.replace(day=1)

        if initial_end:
            e_init = initial_end
        else:
            _, last_day = calendar.monthrange(today.year, today.month)
            e_init = today.replace(day=last_day)

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(title)
        self.root.resizable(False, False)
        self.root.configure(bg=BG_WINDOW)

        # Main wrapper container
        container = tk.Frame(self.root, bg=BG_WINDOW, padx=14, pady=10)
        container.pack(fill="both", expand=True)

        # 1. Quick Presets Bar
        self.presets_frame = tk.Frame(container, bg=BG_WINDOW)
        self.presets_frame.pack(fill="x", pady=(0, 8))

        # Row 1: Common period presets matching mockup
        row1 = tk.Frame(self.presets_frame, bg=BG_WINDOW)
        row1.pack(pady=(0, 3))
        presets_row1 = [
            ("Current Month", self._preset_current_month),
            ("Last Month", self._preset_last_month),
            ("Last 30 Days", self._preset_last_30_days),
            ("Last 90 Days", self._preset_last_90_days),
            ("YTD", self._preset_ytd),
        ]
        for name, cmd in presets_row1:
            btn = tk.Button(
                row1,
                text=name,
                command=cmd,
                font=("Helvetica", 9),
                bg=BG_BTN_UNSELECTED,
                fg=FG_BTN_UNSELECTED,
                activebackground="#2D3342",
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                padx=8,
                pady=2,
                cursor="hand2",
            )
            btn.pack(side="left", padx=3)

        # Row 2: Standard lookback period presets
        row2 = tk.Frame(self.presets_frame, bg=BG_WINDOW)
        row2.pack(pady=(0, 2))
        presets_row2 = [
            ("15 Days", self._preset_15_days),
            ("3 Months", self._preset_3_months),
            ("6 Months", self._preset_6_months),
            ("1 Year", self._preset_1_year),
            ("2 Years", self._preset_2_years),
            ("3 Years", self._preset_3_years),
            ("5 Years", self._preset_5_years),
        ]
        for name, cmd in presets_row2:
            btn = tk.Button(
                row2,
                text=name,
                command=cmd,
                font=("Helvetica", 9),
                bg=BG_BTN_UNSELECTED,
                fg=FG_BTN_UNSELECTED,
                activebackground="#2D3342",
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                padx=6,
                pady=1,
                cursor="hand2",
            )
            btn.pack(side="left", padx=2)

        # 2. Date Summary Bar
        self.summary_card = tk.Frame(
            container,
            bg=BG_CARD,
            bd=1,
            relief="solid",
            highlightbackground=BORDER_CARD,
            highlightcolor=BORDER_CARD,
            highlightthickness=1,
            padx=14,
            pady=6,
        )
        self.summary_card.pack(fill="x", pady=(0, 10))

        sum_inner = tk.Frame(self.summary_card, bg=BG_CARD)
        sum_inner.pack(anchor="center")

        self.lbl_sum_start = tk.Label(
            sum_inner,
            text="",
            font=("Helvetica", 10, "bold"),
            fg=FG_TEXT,
            bg=BG_CARD,
        )
        self.lbl_sum_start.pack(side="left", padx=6)

        tk.Label(
            sum_inner,
            text="|",
            font=("Helvetica", 11),
            fg="#475569",
            bg=BG_CARD,
        ).pack(side="left", padx=10)

        self.lbl_sum_end = tk.Label(
            sum_inner,
            text="",
            font=("Helvetica", 10, "bold"),
            fg=FG_TEXT,
            bg=BG_CARD,
        )
        self.lbl_sum_end.pack(side="left", padx=6)

        # 3. Dual Panes Container (Side-by-Side)
        panes_box = tk.Frame(container, bg=BG_WINDOW)
        panes_box.pack(fill="both", expand=True)

        self.pane_start = CalendarPane(
            panes_box,
            title="Start Date",
            initial_date=s_init,
            on_change_callback=self._on_start_changed,
            min_date=self.min_date,
            max_date=self.max_date,
        )
        self.pane_start.frame.pack(side="left", fill="both", expand=True, padx=(0, 5))

        self.pane_end = CalendarPane(
            panes_box,
            title="End Date",
            initial_date=e_init,
            on_change_callback=self._on_end_changed,
            min_date=self.min_date,
            max_date=self.max_date,
        )
        self.pane_end.frame.pack(side="right", fill="both", expand=True, padx=(5, 0))

        # 4. Action Footer
        footer = tk.Frame(container, bg=BG_WINDOW, pady=8)
        footer.pack(fill="x")

        self.lbl_status = tk.Label(
            footer,
            text="",
            font=("Helvetica", 10, "bold"),
            bg=BG_WINDOW,
            fg="#4ADE80",
        )
        self.lbl_status.pack(side="left")

        self.btn_confirm = tk.Button(
            footer,
            text="Confirm Range",
            command=self._on_confirm,
            bg=BG_CONFIRM,
            fg=FG_CONFIRM,
            font=("Helvetica", 10, "bold"),
            activebackground="#FFA756",
            activeforeground="#000000",
            relief="flat",
            bd=0,
            padx=14,
            pady=5,
            cursor="hand2",
        )
        self.btn_confirm.pack(side="right", padx=(6, 0))

        self.btn_cancel = tk.Button(
            footer,
            text="Cancel",
            command=self._on_cancel,
            bg=BG_CANCEL,
            fg=FG_CANCEL,
            font=("Helvetica", 10),
            activebackground="#333A4A",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
        )
        self.btn_cancel.pack(side="right")

        self.root.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.root.bind("<Escape>", lambda e: self._on_cancel())

        self._update_summary_and_validation()

    # State properties
    @property
    def start_year(self) -> int:
        return self.pane_start.selected_year

    @start_year.setter
    def start_year(self, val: int):
        self.pane_start.selected_year = val
        self.pane_start._clamp_day()
        self.pane_start.render_all()
        self._update_summary_and_validation()

    @property
    def start_month(self) -> int:
        return self.pane_start.selected_month

    @start_month.setter
    def start_month(self, val: int):
        self.pane_start.selected_month = val
        self.pane_start._clamp_day()
        self.pane_start.render_all()
        self._update_summary_and_validation()

    @property
    def start_day(self) -> int:
        return self.pane_start.selected_day

    @start_day.setter
    def start_day(self, val: int):
        self.pane_start.selected_day = val
        self.pane_start.render_all()
        self._update_summary_and_validation()

    @property
    def end_year(self) -> int:
        return self.pane_end.selected_year

    @end_year.setter
    def end_year(self, val: int):
        self.pane_end.selected_year = val
        self.pane_end._clamp_day()
        self.pane_end.render_all()
        self._update_summary_and_validation()

    @property
    def end_month(self) -> int:
        return self.pane_end.selected_month

    @end_month.setter
    def end_month(self, val: int):
        self.pane_end.selected_month = val
        self.pane_end._clamp_day()
        self.pane_end.render_all()
        self._update_summary_and_validation()

    @property
    def end_day(self) -> int:
        return self.pane_end.selected_day

    @end_day.setter
    def end_day(self, val: int):
        self.pane_end.selected_day = val
        self.pane_end.render_all()
        self._update_summary_and_validation()

    @property
    def start_date(self) -> date:
        return self.pane_start.get_date()

    @start_date.setter
    def start_date(self, dt: date):
        self.pane_start.set_date(dt)
        self._update_summary_and_validation()

    @property
    def end_date(self) -> date:
        return self.pane_end.get_date()

    @end_date.setter
    def end_date(self, dt: date):
        self.pane_end.set_date(dt)
        self._update_summary_and_validation()

    @property
    def current_year(self) -> int:
        return self.start_year if self.active_target == "start" else self.end_year

    @property
    def current_month(self) -> int:
        return self.start_month if self.active_target == "start" else self.end_month

    @property
    def current_day(self) -> int:
        return self.start_day if self.active_target == "start" else self.end_day

    @property
    def current_step(self) -> str:
        return "day"

    @property
    def decade_start(self) -> int:
        return self.pane_start.year_window_start

    def _on_start_changed(self, dt: date):
        self._update_summary_and_validation()

    def _on_end_changed(self, dt: date):
        self._update_summary_and_validation()

    def _update_summary_and_validation(self):
        """Update top summary cards and bottom validation feedback."""
        s_dt = self.start_date
        e_dt = self.end_date

        s_str = s_dt.strftime("%b %d, %Y")
        e_str = e_dt.strftime("%b %d, %Y")

        self.lbl_sum_start.config(text=f"📅 Start Date: {s_str} ✏️")
        self.lbl_sum_end.config(text=f"📅 End Date: {e_str} ✏️")

        if s_dt > e_dt:
            self.lbl_status.config(
                text="⚠️ Start Date cannot be later than End Date!",
                fg="#F87171",
            )
            self.btn_confirm.config(state="disabled", bg="#3A3F4D", fg="#64748B")
        else:
            diff = (e_dt - s_dt).days + 1
            self.lbl_status.config(
                text=f"Selected: {s_dt.strftime('%Y-%m-%d')} to {e_dt.strftime('%Y-%m-%d')} ({diff} days)",
                fg="#4ADE80",
            )
            self.btn_confirm.config(state="normal", bg=BG_CONFIRM, fg=FG_CONFIRM)

    # Backward compatibility helpers
    def _switch_target(self, target: str):
        self.active_target = target

    def _next_decade(self):
        self.pane_start._next_years()
        self.pane_end._next_years()

    def _prev_decade(self):
        self.pane_start._prev_years()
        self.pane_end._prev_years()

    def _on_year_chosen(self, year: int, target: str | None = None):
        tgt = target or self.active_target
        if tgt == "start":
            self.pane_start._on_year_click(year)
        else:
            self.pane_end._on_year_click(year)
        self._update_summary_and_validation()

    def _on_month_chosen(self, month: int, target: str | None = None):
        tgt = target or self.active_target
        if tgt == "start":
            self.pane_start._on_month_click(month)
        else:
            self.pane_end._on_month_click(month)
        self._update_summary_and_validation()

    def _on_day_chosen(self, chosen: int | date, target: str | None = None):
        tgt = target or self.active_target
        if isinstance(chosen, int):
            if tgt == "start":
                self.pane_start._on_day_click(chosen)
                self.active_target = "end"
            else:
                self.pane_end._on_day_click(chosen)
        else:
            if tgt == "start":
                self.pane_start.set_date(chosen)
                self.active_target = "end"
            else:
                self.pane_end.set_date(chosen)
        self._update_summary_and_validation()

    def show_year_view(self):
        pass

    def show_month_view(self):
        pass

    def show_day_view(self):
        pass

    # Presets
    def _preset_current_month(self):
        today = date.today()
        _, last_day = calendar.monthrange(today.year, today.month)
        self.start_date = today.replace(day=1)
        self.end_date = today.replace(day=last_day)

    def _preset_last_month(self):
        today = date.today()
        first_of_this = today.replace(day=1)
        last_of_prev = first_of_this - timedelta(days=1)
        first_of_prev = last_of_prev.replace(day=1)
        self.start_date = first_of_prev
        self.end_date = last_of_prev

    def _preset_last_30_days(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - timedelta(days=30)

    def _preset_last_90_days(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - timedelta(days=90)

    def _preset_ytd(self):
        today = date.today()
        self.start_date = date(today.year, 1, 1)
        self.end_date = today

    def _preset_15_days(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - timedelta(days=15)

    def _preset_3_months(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(months=3)

    def _preset_6_months(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(months=6)

    def _preset_1_year(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(years=1)

    def _preset_2_years(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(years=2)

    def _preset_3_years(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(years=3)

    def _preset_5_years(self):
        today = date.today()
        self.end_date = today
        self.start_date = today - relativedelta(years=5)

    def _on_confirm(self):
        if self.start_date > self.end_date:
            return
        self.result = (self.start_date, self.end_date)
        self.root.quit()
        self.root.destroy()

    def _on_cancel(self):
        self.result = None
        self.root.quit()
        self.root.destroy()

    def show(self) -> tuple[date, date] | None:
        """Center window, focus, and wait for user selection."""
        self.root.update_idletasks()
        w = max(740, self.root.winfo_reqwidth())
        h = max(540, self.root.winfo_reqheight())
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after_idle(self.root.attributes, "-topmost", False)
        self.root.focus_force()
        self.root.mainloop()
        return self.result


# ---------------------------------------------------------------------------
# Public Functions
# ---------------------------------------------------------------------------
def pick_date_gui(
    title: str = "Select Date",
    initial_date: date | None = None,
    min_date: date | None = None,
    max_date: date | None = None,
) -> date | None:
    """Open a floating GUI calendar popup to pick a single date."""
    if not is_gui_available():
        return None
    try:
        dlg = SingleCalendarDialog(title=title, subtitle=title, initial_date=initial_date, min_date=min_date, max_date=max_date)
        return dlg.show()
    except Exception as exc:
        logger.debug("Failed to open SingleCalendarDialog: %s", exc)
        return None


def pick_date_range_gui(
    title: str = "Select Date Range",
    label: str = "Date Range",
    initial_start: date | None = None,
    initial_end: date | None = None,
    min_date: date | None = None,
    max_date: date | None = None,
) -> tuple[date, date] | None:
    """Open a floating dual-pane GUI calendar popup to pick start and end dates."""
    if not is_gui_available():
        return None
    try:
        dlg = DateRangeDialog(
            title=title,
            label=label,
            initial_start=initial_start,
            initial_end=initial_end,
            min_date=min_date,
            max_date=max_date,
        )
        return dlg.show()
    except Exception as exc:
        logger.debug("Failed to open DateRangeDialog: %s", exc)
        return None


def prompt_single_date(
    prompt_text: str = "Enter Date (YYYY-MM-DD)",
    default: date | str | None = None,
    allow_gui: bool = False,
) -> date:
    """
    Prompt for a single date in the terminal by default. Set allow_gui=True
    to opt in to the calendar popup.
    """
    initial_dt: date | None = None
    if isinstance(default, date):
        initial_dt = default
    elif isinstance(default, str):
        try:
            initial_dt = datetime.strptime(default.strip(), "%Y-%m-%d").date()
        except ValueError:
            pass

    if allow_gui and is_gui_available():
        try:
            console.print(f"[cyan]📅 Opening calendar popup...[/cyan] [dim](close window to enter manually in terminal)[/dim]")
            res = pick_date_gui(title=prompt_text, initial_date=initial_dt)
            if res is not None:
                console.print(f"  [green]✓ Selected Date:[/green] [bold]{res.strftime('%Y-%m-%d')}[/bold]")
                return res
            console.print("  [dim]Calendar closed without selection. Enter date manually below:[/dim]")
        except Exception as exc:
            logger.debug("GUI date picker error: %s", exc)

    # Terminal prompt fallback
    while True:
        def_str = initial_dt.strftime("%Y-%m-%d") if initial_dt else ""
        raw = Prompt.ask(prompt_text, default=def_str) if def_str else Prompt.ask(prompt_text)
        if raw.strip() == "0":
            continue
        try:
            return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
        except ValueError:
            console.print("[red]Invalid date format. Please use YYYY-MM-DD.[/red]")


def prompt_date_range(
    label: str = "Date Range",
    default_start: date | str | None = None,
    default_end: date | str | None = None,
    allow_gui: bool = False,
) -> tuple[date, date]:
    """
    Prompt user for a valid start and end date range.
    Prompts for dates in the terminal by default. Set allow_gui=True to opt
    in to the dual-pane calendar popup.
    """
    s_dt: date | None = None
    if isinstance(default_start, date):
        s_dt = default_start
    elif isinstance(default_start, str):
        try:
            s_dt = datetime.strptime(default_start.strip(), "%Y-%m-%d").date()
        except ValueError:
            pass

    e_dt: date | None = None
    if isinstance(default_end, date):
        e_dt = default_end
    elif isinstance(default_end, str):
        try:
            e_dt = datetime.strptime(default_end.strip(), "%Y-%m-%d").date()
        except ValueError:
            pass

    if allow_gui and is_gui_available():
        try:
            console.print(f"[cyan]📅 Opening calendar window for {label}...[/cyan] [dim](close window to enter manually)[/dim]")
            res = pick_date_range_gui(
                title=f"Select {label}",
                label=label,
                initial_start=s_dt,
                initial_end=e_dt,
            )
            if res is not None:
                start_res, end_res = res
                console.print(
                    f"  [green]✓ {label}:[/green] [bold]{start_res.strftime('%Y-%m-%d')}[/bold] "
                    f"to [bold]{end_res.strftime('%Y-%m-%d')}[/bold]"
                )
                return start_res, end_res
            console.print(f"  [dim]Calendar closed without selection. Enter {label} manually below:[/dim]")
        except Exception as exc:
            logger.debug("GUI date range picker error: %s", exc)

    # Terminal prompt fallback
    while True:
        def_s = s_dt.strftime("%Y-%m-%d") if s_dt else ""
        s_str = Prompt.ask(f"  Enter {label} Start Date (YYYY-MM-DD; 0 to re-enter)", default=def_s) if def_s else Prompt.ask(f"  Enter {label} Start Date (YYYY-MM-DD; 0 to re-enter)")
        if s_str.strip() == "0":
            continue
        try:
            res_start = datetime.strptime(s_str.strip(), "%Y-%m-%d").date()
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")
            continue

        while True:
            def_e = e_dt.strftime("%Y-%m-%d") if e_dt else ""
            e_str = Prompt.ask(f"  Enter {label} End Date   (YYYY-MM-DD; 0 to re-enter start)", default=def_e) if def_e else Prompt.ask(f"  Enter {label} End Date   (YYYY-MM-DD; 0 to re-enter start)")
            if e_str.strip() == "0":
                break
            try:
                res_end = datetime.strptime(e_str.strip(), "%Y-%m-%d").date()
            except ValueError:
                console.print("[red]Invalid date format. Use YYYY-MM-DD.[/red]")
                continue

            if res_start > res_end:
                console.print("[red]Start date cannot be after end date. Try again.[/red]")
                continue

            return res_start, res_end
