"""
core/exporters/export_manager.py
================================
Unified coordinator for sector-wise Excel and CSV exports.

Features:
- Seamlessly accepts ExecutionReport objects, lists of ScannerResult dataclasses,
  or standard result dictionaries.
- Supports independent or simultaneous Excel and CSV exports.
- Inspects and detects suitable numerical chart metrics.
- Enforces strict filename convention and ensures no accidental overwriting.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from config.settings import CSV_DIR, EXCEL_DIR, LOG_DIR
from core.exporters.csv_exporter import CsvExporter, FyersCsvExporter
from core.exporters.excel_exporter import ExcelExporter

logger = logging.getLogger(__name__)


class ExportManager:
    """Orchestrates scanner result exports to Excel and CSV."""

    def __init__(
        self,
        excel_dir: Path | None = None,
        csv_dir: Path | None = None,
        log_dir: Path | None = None,
    ):
        self.excel_dir = excel_dir or EXCEL_DIR
        self.csv_dir = csv_dir or CSV_DIR
        self.log_dir = log_dir or LOG_DIR
        self.excel_exporter = ExcelExporter(output_dir=self.excel_dir)
        self.csv_exporter = CsvExporter(output_dir=self.csv_dir)
        self.fyers_csv_exporter = FyersCsvExporter(output_dir=self.csv_dir)

    def delete_all_exports(self) -> dict[str, int]:
        """Delete generated CSV, Excel, and log files, leaving database data untouched."""
        deleted = {"csv": 0, "excel": 0, "log": 0}
        targets = (
            (self.csv_dir, ("*.csv",), "csv"),
            (self.excel_dir, ("*.xlsx", "*.xls"), "excel"),
            (self.log_dir, ("*",), "log"),
        )

        for directory, patterns, export_type in targets:
            if not directory.exists():
                continue
            for pattern in patterns:
                for path in directory.glob(pattern):
                    if not path.is_file():
                        continue
                    try:
                        path.unlink()
                        deleted[export_type] += 1
                    except OSError as exc:
                        logger.error("Could not delete export %s: %s", path, exc)

        return deleted

    def _unwrap_report(self, results_or_report: Any, scanner_name: str | None = None) -> tuple[list[dict[str, Any]], str]:
        """Extract results list and scanner name from report or raw result list."""
        # ExecutionReport or similar object
        if hasattr(results_or_report, "results"):
            res = getattr(results_or_report, "results", []) or []
            name = getattr(results_or_report, "scanner_name", None) or getattr(results_or_report, "scanner_id", "SCANNER")
            return res, scanner_name or name

        if isinstance(results_or_report, dict) and "results" in results_or_report:
            res = results_or_report.get("results", []) or []
            name = results_or_report.get("scanner_name") or results_or_report.get("scanner_id", "SCANNER")
            return res, scanner_name or name

        if isinstance(results_or_report, list):
            return results_or_report, scanner_name or "SCANNER"

        return [], scanner_name or "SCANNER"

    def export_excel(
        self,
        results_or_report: Any,
        scanner_name: str | None = None,
        chart_metric: str | None = None,
        export_time: datetime | None = None,
    ) -> Path | None:
        """
        Export results to Excel workbook with embedded sector charts.
        """
        results, name = self._unwrap_report(results_or_report, scanner_name)
        return self.excel_exporter.export(
            results=results,
            scanner_name=name,
            chart_metric=chart_metric,
            export_time=export_time,
        )

    def export_csv(
        self,
        results_or_report: Any,
        scanner_name: str | None = None,
        export_time: datetime | None = None,
    ) -> Path | None:
        """
        Export results to structured CSV.
        """
        results, name = self._unwrap_report(results_or_report, scanner_name)
        return self.csv_exporter.export(
            results=results,
            scanner_name=name,
            export_time=export_time,
        )

    def export_fyers_csv(
        self,
        results_or_report: Any,
        scanner_name: str | None = None,
        export_time: datetime | None = None,
    ) -> Path | None:
        """Export results as a headerless Fyers-compatible instrument list."""
        results, name = self._unwrap_report(results_or_report, scanner_name)
        return self.fyers_csv_exporter.export(
            results=results,
            scanner_name=name,
            export_time=export_time,
        )

    def export_both(
        self,
        results_or_report: Any,
        scanner_name: str | None = None,
        chart_metric: str | None = None,
        export_time: datetime | None = None,
    ) -> dict[str, Path | None]:
        """
        Export results to both Excel and CSV formats sharing the same timestamp.
        """
        results, name = self._unwrap_report(results_or_report, scanner_name)
        if export_time is None:
            from zoneinfo import ZoneInfo
            export_time = datetime.now(ZoneInfo("Asia/Kolkata"))

        excel_path = self.excel_exporter.export(
            results=results,
            scanner_name=name,
            chart_metric=chart_metric,
            export_time=export_time,
        )
        csv_path = self.csv_exporter.export(
            results=results,
            scanner_name=name,
            export_time=export_time,
        )

        return {
            "excel": excel_path,
            "csv": csv_path,
        }

    def get_available_chart_metrics(self, results_or_report: Any) -> list[str]:
        """
        Return all numerical metric keys present in the results suitable for charting.
        """
        results, _ = self._unwrap_report(results_or_report)
        candidates: list[str] = []

        for item in results:
            metrics = item.get("metrics", {}) if isinstance(item, dict) else getattr(item, "metrics", {})
            if isinstance(metrics, str):
                try:
                    metrics = json.loads(metrics)
                except Exception:
                    metrics = {}

            if isinstance(metrics, dict):
                for k, v in metrics.items():
                    if isinstance(v, (int, float)) and not math.isnan(v) and not isinstance(v, bool):
                        if k not in candidates:
                            candidates.append(k)

        return candidates

    def detect_default_chart_metric(self, results_or_report: Any) -> str | None:
        """Detect the most appropriate default metric (prefers percentage difference)."""
        candidates = self.get_available_chart_metrics(results_or_report)
        if not candidates:
            return None

        for c in candidates:
            c_low = c.lower()
            if any(term in c_low for term in ("diff", "pct", "percent", "return", "change")):
                return c

        return candidates[0]
