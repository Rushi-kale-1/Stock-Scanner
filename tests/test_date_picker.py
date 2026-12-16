"""
tests/test_date_picker.py
=========================
Unit tests for core/date_picker.py covering:
1. Environment detection (is_gui_available)
2. CalendarPane unit tests (simultaneous Year/Month/Day, leap year / month clamping, min/max restrictions)
3. SingleCalendarDialog (all sections visible, date selection, summary, confirm & cancel)
4. DateRangeDialog dual-pane architecture (pane_start, pane_end, side-by-side, independent state)
5. DateRangeDialog quick presets (Current Month, Last Month, Last 30 Days, Last 90 Days, YTD, lookbacks)
6. DateRangeDialog validation and invalid range prevention (start > end blocks confirm)
7. prompt_single_date (GUI path, cancellation fallback, terminal prompt)
8. prompt_date_range (GUI path, cancellation fallback, terminal prompt, validation)
"""

import calendar
from datetime import date, timedelta
from unittest.mock import MagicMock, patch
import pytest

from core.date_picker import (
    BG_BTN_SELECTED,
    CalendarPane,
    DateRangeDialog,
    SingleCalendarDialog,
    is_gui_available,
    pick_date_gui,
    pick_date_range_gui,
    prompt_date_range,
    prompt_single_date,
)


def test_is_gui_available():
    """Verify is_gui_available returns a boolean."""
    avail = is_gui_available()
    assert isinstance(avail, bool)


def test_calendar_pane_simultaneous_sections_and_navigation():
    """Verify CalendarPane displays Year, Month, and Day simultaneously."""
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()

    changes = []
    pane = CalendarPane(
        parent=root,
        title="Start Date",
        initial_date=date(2026, 5, 14),
        on_change_callback=lambda d: changes.append(d),
    )

    # Check state
    assert pane.selected_year == 2026
    assert pane.selected_month == 5
    assert pane.selected_day == 14
    assert pane.get_date() == date(2026, 5, 14)

    # All three section grids exist and are populated
    assert len(pane.grid_year.winfo_children()) == 5  # 5-year window
    assert len(pane.grid_month.winfo_children()) == 12  # 12 months
    assert len(pane.grid_day.winfo_children()) > 0  # Calendar days

    # Test year window navigation
    orig_start = pane.year_window_start
    pane._next_years()
    assert pane.year_window_start == orig_start + 5
    pane._prev_years()
    assert pane.year_window_start == orig_start

    # Select another year
    pane._on_year_click(2027)
    assert pane.selected_year == 2027
    assert pane.get_date() == date(2027, 5, 14)
    assert changes[-1] == date(2027, 5, 14)

    # Select another month
    pane._on_month_click(8)
    assert pane.selected_month == 8
    assert pane.get_date() == date(2027, 8, 14)
    assert changes[-1] == date(2027, 8, 14)

    # Select another day
    pane._on_day_click(20)
    assert pane.selected_day == 20
    assert pane.get_date() == date(2027, 8, 20)
    assert changes[-1] == date(2027, 8, 20)

    root.destroy()


def test_calendar_pane_day_clamping():
    """Verify day clamping on month lengths and leap years."""
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()

    pane = CalendarPane(
        parent=root,
        title="Test Clamping",
        initial_date=date(2024, 3, 31),  # March 31
        on_change_callback=lambda d: None,
    )
    assert pane.get_date() == date(2024, 3, 31)

    # Switch to April (30 days) -> Day must clamp to 30
    pane._on_month_click(4)
    assert pane.selected_day == 30
    assert pane.get_date() == date(2024, 4, 30)

    # Switch to Feb in leap year (2024 has 29 days) -> Day must clamp to 29
    pane._on_month_click(2)
    assert pane.selected_day == 29
    assert pane.get_date() == date(2024, 2, 29)

    # Switch year to 2025 (non-leap year, Feb has 28 days) -> Day must clamp to 28
    pane._on_year_click(2025)
    assert pane.selected_day == 28
    assert pane.get_date() == date(2025, 2, 28)

    root.destroy()


def test_single_calendar_dialog_selection_and_confirm():
    """Test SingleCalendarDialog simultaneous views, date selection, and confirm."""
    dlg = SingleCalendarDialog(
        title="Test Calendar",
        initial_date=date(2026, 5, 1),
    )
    dlg.root.withdraw()

    # Verify pane exists with all 3 sections
    assert hasattr(dlg, "pane")
    assert dlg.selected_year == 2026
    assert dlg.selected_month == 5
    assert dlg.selected_day == 1

    # Update date via compatibility / user methods
    dlg._on_year_chosen(2025)
    assert dlg.selected_year == 2025
    dlg._on_month_chosen(10)
    assert dlg.selected_month == 10
    dlg._on_day_chosen(24)
    assert dlg.selected_day == 24
    assert dlg.pane.get_date() == date(2025, 10, 24)

    # Verify summary card updated
    assert "Oct 24, 2025" in dlg.lbl_sum.cget("text")

    # Confirm
    dlg._on_confirm()
    assert dlg.result == date(2025, 10, 24)


def test_single_calendar_dialog_cancel():
    """Test cancellation in SingleCalendarDialog."""
    dlg = SingleCalendarDialog(title="Cancel Test", initial_date=date(2025, 5, 1))
    dlg.root.withdraw()
    dlg._on_cancel()
    assert dlg.result is None


def test_date_range_dialog_dual_pane_structure():
    """Verify DateRangeDialog has dual side-by-side panes visible simultaneously."""
    dlg = DateRangeDialog(
        title="Dual Pane Structure Test",
        initial_start=date(2026, 5, 1),
        initial_end=date(2026, 5, 31),
    )
    dlg.root.withdraw()

    # Both panes exist
    assert hasattr(dlg, "pane_start")
    assert hasattr(dlg, "pane_end")

    # Both panes have Year, Month, Day sections visible simultaneously
    for pane in (dlg.pane_start, dlg.pane_end):
        assert len(pane.grid_year.winfo_children()) == 5
        assert len(pane.grid_month.winfo_children()) == 12
        assert len(pane.grid_day.winfo_children()) > 0

    assert dlg.start_date == date(2026, 5, 1)
    assert dlg.end_date == date(2026, 5, 31)

    dlg.root.destroy()


def test_date_range_dialog_independent_panes():
    """Verify that updating start date pane does NOT mutate end date pane, and vice versa."""
    dlg = DateRangeDialog(
        title="Independent Panes Test",
        initial_start=date(2026, 5, 1),
        initial_end=date(2026, 5, 31),
    )
    dlg.root.withdraw()

    # Mutate Start Pane only
    dlg.start_year = 2025
    dlg.start_month = 4
    dlg.start_day = 15

    assert dlg.start_date == date(2025, 4, 15)
    # End Pane must remain completely unchanged
    assert dlg.end_date == date(2026, 5, 31)
    assert dlg.end_year == 2026
    assert dlg.end_month == 5
    assert dlg.end_day == 31

    # Mutate End Pane only
    dlg.end_year = 2025
    dlg.end_month = 6
    dlg.end_day = 20

    assert dlg.end_date == date(2025, 6, 20)
    # Start Pane must remain untouched
    assert dlg.start_date == date(2025, 4, 15)
    assert dlg.start_year == 2025
    assert dlg.start_month == 4
    assert dlg.start_day == 15

    # Check summary labels
    assert "Apr 15, 2025" in dlg.lbl_sum_start.cget("text")
    assert "Jun 20, 2025" in dlg.lbl_sum_end.cget("text")

    dlg.root.destroy()


def test_date_range_dialog_shows_each_selected_date_in_its_own_pane():
    """The selected day and selected-date label remain visible in both panes."""
    dlg = DateRangeDialog(
        title="Selected Dates Test",
        initial_start=date(2026, 5, 14),
        initial_end=date(2026, 5, 28),
    )
    dlg.root.withdraw()

    for pane, expected in ((dlg.pane_start, "May 14, 2026"), (dlg.pane_end, "May 28, 2026")):
        selected_cell = next(
            cell for cell in pane._day_btns
            if cell.cget("text") == expected[4:6].lstrip("0")
        )
        assert selected_cell.cget("bg") == BG_BTN_SELECTED
        assert expected in pane.lbl_date.cget("text")

    dlg.root.destroy()


def test_calendar_pane_day_cell_click_updates_the_date():
    """Date cells use real buttons so a click changes the selected date."""
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    pane = CalendarPane(root, "Click Test", date(2026, 5, 14), lambda _date: None)

    target_cell = next(cell for cell in pane._day_btns if cell.cget("text") == "20")
    assert str(target_cell.cget("state")) == "normal"
    pane._on_day_click(20)

    assert pane.get_date() == date(2026, 5, 20)
    root.destroy()


def test_date_range_dialog_presets():
    """Test all supported DateRangeDialog presets and range calculations."""
    dlg = DateRangeDialog(
        title="Presets Test",
        label="Range Test",
        initial_start=date(2025, 1, 1),
        initial_end=date(2025, 1, 31),
    )
    dlg.root.withdraw()

    today = date.today()

    # 1. Current Month Preset
    dlg._preset_current_month()
    assert dlg.start_date.year == today.year
    assert dlg.start_date.month == today.month
    assert dlg.start_date.day == 1
    assert dlg.end_date >= dlg.start_date

    # 2. Last Month Preset
    dlg._preset_last_month()
    assert dlg.start_date <= dlg.end_date

    # 3. Last 30 Days
    dlg._preset_last_30_days()
    assert (dlg.end_date - dlg.start_date).days == 30

    # 4. Last 90 Days
    dlg._preset_last_90_days()
    assert (dlg.end_date - dlg.start_date).days == 90

    # 5. YTD
    dlg._preset_ytd()
    assert dlg.start_date == date(today.year, 1, 1)
    assert dlg.end_date == today

    # 6. 15 Days
    dlg._preset_15_days()
    assert (dlg.end_date - dlg.start_date).days == 15

    # 7. 3 Months
    dlg._preset_3_months()
    assert dlg.start_date <= dlg.end_date

    # 8. 6 Months
    dlg._preset_6_months()
    assert dlg.start_date <= dlg.end_date

    # 9. 1 Year
    dlg._preset_1_year()
    assert dlg.start_date <= dlg.end_date

    # 10. 2 Years
    dlg._preset_2_years()
    assert dlg.start_date <= dlg.end_date

    # 11. 3 Years
    dlg._preset_3_years()
    assert dlg.start_date <= dlg.end_date

    # 12. 5 Years
    dlg._preset_5_years()
    assert dlg.start_date <= dlg.end_date

    dlg._on_cancel()
    assert dlg.result is None


def test_date_range_dialog_invalid_range_prevention():
    """Verify that start > end shows warning, disables confirm, and prevents confirmation."""
    dlg = DateRangeDialog(
        title="Invalid Range Test",
        initial_start=date(2025, 7, 20),
        initial_end=date(2025, 7, 10),
    )
    dlg.root.withdraw()

    # Validation message check
    assert "Start Date cannot be later than End Date" in dlg.lbl_status.cget("text")
    assert str(dlg.btn_confirm.cget("state")) == "disabled"

    # Attempt to confirm invalid range
    dlg._on_confirm()
    assert dlg.result is None

    # Fix range to valid
    dlg.end_date = date(2025, 7, 25)
    assert "Selected: 2025-07-20 to 2025-07-25" in dlg.lbl_status.cget("text")
    assert str(dlg.btn_confirm.cget("state")) == "normal"

    dlg._on_confirm()
    assert dlg.result == (date(2025, 7, 20), date(2025, 7, 25))


def test_prompt_single_date_gui_success():
    """Test prompt_single_date when GUI succeeds."""
    expected = date(2025, 10, 15)
    with patch("core.date_picker.is_gui_available", return_value=True):
        with patch("core.date_picker.pick_date_gui", return_value=expected):
            res = prompt_single_date("Pick a date", allow_gui=True)
            assert res == expected


def test_prompt_single_date_terminal_fallback():
    """Test prompt_single_date fallback when GUI is cancelled or unavailable."""
    with patch("core.date_picker.is_gui_available", return_value=True):
        with patch("core.date_picker.pick_date_gui", return_value=None):
            with patch("core.date_picker.Prompt.ask", side_effect=["invalid", "2025-12-01"]):
                res = prompt_single_date("Pick a date", allow_gui=True)
                assert res == date(2025, 12, 1)


def test_prompt_date_range_gui_success():
    """Test prompt_date_range when GUI returns a valid date range."""
    expected = (date(2025, 1, 1), date(2025, 1, 31))
    with patch("core.date_picker.is_gui_available", return_value=True):
        with patch("core.date_picker.pick_date_range_gui", return_value=expected):
            res = prompt_date_range("Range A", allow_gui=True)
            assert res == expected


def test_prompt_date_range_terminal_fallback():
    """Test prompt_date_range fallback to terminal when GUI returns None."""
    with patch("core.date_picker.is_gui_available", return_value=False):
        with patch(
            "core.date_picker.Prompt.ask",
            side_effect=[
                "not-a-date",   # invalid start
                "2025-05-15",   # valid start
                "invalid-end",  # invalid end
                "2025-05-01",   # start > end
                "2025-05-31",   # valid end
            ],
        ):
            res = prompt_date_range("Range B")
            assert res == (date(2025, 5, 15), date(2025, 5, 31))
