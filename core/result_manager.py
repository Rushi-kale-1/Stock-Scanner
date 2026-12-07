"""
core/result_manager.py
======================
Generic result export layer for the Indian Stock Screener.

Responsibilities
----------------
- Export scanner results to CSV files.
- Export scanner results to Excel files.
- Write structured execution logs.
- Use timestamped filenames — never overwrite previous exports.
- Accept any list of result dicts without hardcoded column names.
- Support multiple scanner results in a single Excel workbook (one sheet per scanner).

NOT responsible for
-------------------
- Database writes (handled by execution_manager.py / storage.py).
- Rendering results to the terminal (handled by terminal_ui.py).
- Running or evaluating scanners.
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import CSV_DIR, EXCEL_DIR, LOG_DIR, EXCEL_ENGINE

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def export_csv(
    results:        list[dict[str, Any]],
    scanner_id:     str,
    universe_name:  str = "",
) -> Path | None:
    """
    Export scanner results to a timestamped CSV file.

    Parameters
    ----------
    results      : List of result dicts. Each dict must have at least
                   "symbol" and "signal_date". Additional keys become columns.
    scanner_id   : Used as part of the filename.
    universe_name: Optional label appended to the filename.

    Returns
    -------
    Path of the written CSV file, or None if export failed or results empty.
    """
    if not results:
        logger.info("[%s] No results to export (CSV skipped).", scanner_id)
        return None

    path = _make_path(CSV_DIR, scanner_id, universe_name, "csv")
    flat = [_flatten_result(r) for r in results]

    try:
        CSV_DIR.mkdir(parents=True, exist_ok=True)
        fieldnames = _merged_fieldnames(flat)
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(flat)
        logger.info("[%s] CSV exported: %s", scanner_id, path)
        return path
    except Exception as exc:
        logger.error("[%s] CSV export failed: %s", scanner_id, exc)
        return None


def export_excel(
    results_by_scanner: dict[str, list[dict[str, Any]]],
    universe_name:      str = "",
    workbook_label:     str = "scanner_results",
) -> Path | None:
    """
    Export results for one or more scanners into a single Excel workbook.
    Each scanner gets its own worksheet.

    Parameters
    ----------
    results_by_scanner : dict mapping scanner_id -> list of result dicts.
    universe_name      : Optional label for the filename.
    workbook_label     : Prefix used in the filename.

    Returns
    -------
    Path of the written Excel file, or None if export failed.
    """
    non_empty = {sid: res for sid, res in results_by_scanner.items() if res}
    if not non_empty:
        logger.info("No results to export (Excel skipped).")
        return None

    path = _make_path(EXCEL_DIR, workbook_label, universe_name, "xlsx")

    try:
        EXCEL_DIR.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(path, engine=EXCEL_ENGINE) as writer:
            for scanner_id, results in non_empty.items():
                flat = [_flatten_result(r) for r in results]
                df = pd.DataFrame(flat, columns=_merged_fieldnames(flat))
                # Sheet names are limited to 31 characters in Excel.
                sheet_name = scanner_id[:31]
                df.to_excel(writer, sheet_name=sheet_name, index=False)
                _autofit_columns(writer, sheet_name, df)
        logger.info("Excel exported: %s", path)
        return path
    except Exception as exc:
        logger.error("Excel export failed: %s", exc)
        return None


def write_execution_log(
    report_dicts: list[dict[str, Any]],
    universe_name: str = "",
) -> Path | None:
    """
    Write a JSON-format execution log containing full execution details.

    Parameters
    ----------
    report_dicts  : List of ExecutionReport.to_history_record() dicts.
    universe_name : Label used in the filename.

    Returns
    -------
    Path of the written log file, or None on failure.
    """
    if not report_dicts:
        return None

    path = _make_path(LOG_DIR, "execution_log", universe_name, "json")

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(report_dicts, indent=2, default=str),
            encoding="utf-8",
        )
        logger.info("Execution log written: %s", path)
        return path
    except Exception as exc:
        logger.error("Execution log write failed: %s", exc)
        return None


def export_all(
    execution_reports: list[Any],   # list[ExecutionReport]
    universe_name: str = "",
) -> dict[str, Path | None | list[Path]]:
    """
    Convenience function: export CSV per scanner, one combined Excel workbook,
    and a JSON execution log — all from a list of ExecutionReport objects.

    Parameters
    ----------
    execution_reports : list of ExecutionReport (from scanner_runner.py).
    universe_name     : Label for filenames.

    Returns
    -------
    dict with keys: "csv_files" (list), "excel", "log"
    """
    csv_paths: list[Path] = []
    results_by_scanner: dict[str, list[dict]] = {}
    history_records: list[dict] = []

    for report in execution_reports:
        res = getattr(report, "results", None)
        if res is None and isinstance(report, dict):
            res = report.get("results", [])

        sid = getattr(report, "scanner_id", None)
        if sid is None and isinstance(report, dict):
            sid = report.get("scanner_id", "scanner")

        if res:
            csv_path = export_csv(res, sid, universe_name)
            if csv_path:
                csv_paths.append(csv_path)
            results_by_scanner[sid] = res

        if hasattr(report, "to_history_record"):
            history_records.append(report.to_history_record(universe=universe_name))
        elif isinstance(report, dict):
            history_records.append(report)

    excel_path = export_excel(results_by_scanner, universe_name=universe_name)
    log_path   = write_execution_log(history_records, universe_name=universe_name)

    return {
        "csv_files": csv_paths,
        "excel":     excel_path,
        "log":       log_path,
    }


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _make_path(directory: Path, prefix: str, label: str, extension: str) -> Path:
    """
    Build a timestamped file path.

    Guarantees no overwrite of an existing file by appending microseconds
    or an incrementing counter if a file with the same timestamp already exists.
    """
    ts    = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    label = label.replace(" ", "_").replace("/", "-") if label else ""
    name  = f"{prefix}_{label}_{ts}.{extension}" if label else f"{prefix}_{ts}.{extension}"
    target = directory / name

    if target.exists():
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        name = f"{prefix}_{label}_{ts}.{extension}" if label else f"{prefix}_{ts}.{extension}"
        target = directory / name
        counter = 1
        while target.exists():
            stem = f"{prefix}_{label}_{ts}_{counter}" if label else f"{prefix}_{ts}_{counter}"
            target = directory / f"{stem}.{extension}"
            counter += 1

    return target


def _flatten_result(result: dict[str, Any] | Any) -> dict[str, Any]:
    """
    Flatten a scanner result dict for tabular export.

    The "metrics" sub-dict is flattened into the top level with
    "metric_" prefix to avoid column name collisions.
    """
    if hasattr(result, "to_dict"):
        result = result.to_dict()
    elif not isinstance(result, dict):
        result = dict(result)

    flat: dict[str, Any] = {}

    # Priority columns first
    for key in ("symbol", "signal_date", "notes"):
        if key in result:
            flat[key] = result[key]

    # Flatten metrics
    metrics = result.get("metrics", {}) or {}
    if isinstance(metrics, str):
        # Already JSON-serialized (from DB retrieval)
        try:
            metrics = json.loads(metrics)
        except (json.JSONDecodeError, TypeError):
            metrics = {}

    if not isinstance(metrics, dict):
        metrics = {}

    for k, v in metrics.items():
        flat[f"metric_{k}"] = v

    # Any remaining keys
    for key, val in result.items():
        if key not in ("symbol", "signal_date", "notes", "metrics") and key not in flat:
            flat[key] = val

    return flat


def _merged_fieldnames(flat_records: list[dict[str, Any]]) -> list[str]:
    """Return a stable ordered list of all column names across all records."""
    seen: dict[str, int] = {}
    for rec in flat_records:
        for k in rec.keys():
            if k not in seen:
                seen[k] = len(seen)
    return sorted(seen.keys(), key=lambda k: seen[k])


def _autofit_columns(writer: pd.ExcelWriter, sheet_name: str, df: pd.DataFrame) -> None:
    """Approximate column width auto-fit for openpyxl."""
    try:
        ws = writer.sheets[sheet_name]
        for col_idx, col_name in enumerate(df.columns, 1):
            max_len = max(
                len(str(col_name)),
                int(df[col_name].astype(str).str.len().max()) if not df.empty else 0,
            )
            ws.column_dimensions[
                ws.cell(row=1, column=col_idx).column_letter
            ].width = min(max_len + 2, 50)
    except Exception:
        pass   # Auto-fit is cosmetic; never fail an export over it.
