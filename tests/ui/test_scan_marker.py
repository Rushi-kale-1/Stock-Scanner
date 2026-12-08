"""Scan cutoff date used for the chart's scan marker."""

import pytest

pytest.importorskip("PySide6")

from ui.screens.results import scan_cutoff


def test_cutoff_is_newest_signal_date():
    run = {"rows": [{"signal_date": "2026-11-02"}, {"signal_date": "2026-11-05"}, {"signal_date": "n/a"}],
           "timestamp": "2026-12-01T10:00:00"}
    assert scan_cutoff(run) == "2026-11-05"


def test_cutoff_falls_back_to_run_day():
    assert scan_cutoff({"rows": [], "timestamp": "2026-12-01T10:00:00"}) == "2026-12-01"
    assert scan_cutoff({"rows": [], "timestamp": ""}) is None
