"""
core/exporters/excel_exporter.py
================================
Professional Excel workbook exporter for scanner results with one embedded sector chart.

Workbook Architecture:
- Primary Sheet ('Sector Analysis & Details'):
  - SECTION A: Sector Overview (appears first).
    - Sector Overview KPI summary table.
    - One embedded horizontal bar chart ranking sectors by qualifying-stock count.
  - SECTION B: Stock Details (placed after the charts).
    - Structured stock table with filters and formatted metrics.
- Secondary Sheet ('Stock Details'):
  - Dedicated table sheet with frozen header row (Row 1) and full auto-filters.
- Background Sheet ('_ChartData'):
  - Dedicated backing data ranges for all embedded charts.

Adheres strictly to the filename convention:
    YYYY-MM-DD_HH-MM-SS_IST_SCANNER_NAME.xlsx
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config.settings import EXCEL_DIR
from core.exporters.csv_exporter import generate_export_filename
from core.exporters.sector_chart_builder import (
    COLOR_BORDER,
    COLOR_NAVY,
    COLOR_ZEBRA,
    SectorChartBuilder,
)
from core.stock_metadata import enrich_scanner_result

logger = logging.getLogger(__name__)


class ExcelExporter:
    """Exports scanner results with one descending sector-ranking chart."""

    def __init__(self, output_dir: Path | None = None):
        self.output_dir = output_dir or EXCEL_DIR
        self.chart_builder = SectorChartBuilder()

    def export(
        self,
        results: list[dict[str, Any]] | list[Any],
        scanner_name: str,
        chart_metric: str | None = None,
        export_time: datetime | None = None,
    ) -> Path | None:
        """
        Export scanner results to Excel.

        Parameters
        ----------
        results      : List of result dicts or ScannerResult objects.
        scanner_name : Name of the scanner (used for header and filename).
        chart_metric : Optional metric key to use for charts (auto-detected if None).
        export_time  : Optional export timestamp (default: now in IST).

        Returns
        -------
        Path of written .xlsx file, or None if results are empty.
        """
        if not results:
            logger.info("[%s] No results to export to Excel.", scanner_name)
            return None

        self.output_dir.mkdir(parents=True, exist_ok=True)
        _, target_path = generate_export_filename(
            scanner_name=scanner_name,
            extension="xlsx",
            base_dir=self.output_dir,
            export_time=export_time,
        )

        if export_time is None:
            export_time = datetime.now(ZoneInfo("Asia/Kolkata"))

        # 1. Enrich and normalize rows
        prepared_rows = self._prepare_rows(results)
        if not prepared_rows:
            return None

        # 2. Sort rows alphabetically by Sector, then Company Name
        prepared_rows.sort(
            key=lambda r: (
                str(r.get("Sector", "Unclassified")).upper(),
                str(r.get("Company Name", "")).upper(),
            )
        )

        # 3. Determine fieldnames and detect appropriate chart metric
        fieldnames = self._determine_fieldnames(prepared_rows)
        active_metric_key, active_metric_label = self._select_chart_metric(prepared_rows, chart_metric)

        # 4. Group rows by sector
        sector_groups: dict[str, list[dict[str, Any]]] = {}
        for r in prepared_rows:
            sec = r.get("Sector") or "Unclassified"
            sector_groups.setdefault(sec, []).append(r)

        # 5. Build openpyxl workbook
        wb = openpyxl.Workbook()

        # Primary Sheet: Sector Analysis & Details
        ws_main = wb.active
        ws_main.title = "Sector Analysis & Details"
        ws_main.views.sheetView[0].showGridLines = True

        # Secondary Sheet: Pure Stock Details (frozen header)
        ws_details = wb.create_sheet(title="Stock Details")
        ws_details.views.sheetView[0].showGridLines = True

        # Background Sheet: Chart Data Series
        ws_data = wb.create_sheet(title="_ChartData")
        ws_data.sheet_state = "hidden"

        # Top Title Banner on Primary Sheet
        ws_main.cell(row=1, column=1, value=f"{scanner_name.upper()} — SCANNER REPORT").font = Font(
            name="Calibri", size=16, bold=True, color=COLOR_NAVY
        )
        ws_main.cell(
            row=2,
            column=1,
            value=f"Exported: {export_time.strftime('%Y-%m-%d %H:%M:%S IST')}  |  Qualifying Stocks: {len(prepared_rows)}  |  Sectors: {len(sector_groups)}",
        ).font = Font(name="Calibri", size=10, italic=True, color="595959")

        # SECTION A: Sector-Wise Charts
        next_row = self.chart_builder.build_sector_charts(
            wb=wb,
            ws_target=ws_main,
            ws_data=ws_data,
            sector_groups=sector_groups,
            metric_key=active_metric_key,
            metric_label=active_metric_label,
            start_row=4,
        )

        # SECTION B: Stock Details on Primary Sheet (Placed after charts)
        self._render_stock_details_table(
            ws=ws_main,
            rows=prepared_rows,
            fieldnames=fieldnames,
            start_row=next_row + 1,
            section_title="SECTION B: STOCK DETAILS",
            enable_filter=True,
            freeze_header=False,
        )

        # Build Dedicated Stock Details Sheet (Row 1 frozen, auto-filter)
        self._render_stock_details_table(
            ws=ws_details,
            rows=prepared_rows,
            fieldnames=fieldnames,
            start_row=1,
            section_title="",
            enable_filter=True,
            freeze_header=True,
        )

        # Auto-adjust column widths across sheets
        self._autofit_columns(ws_main)
        self._autofit_columns(ws_details)

        try:
            wb.save(target_path)
            logger.info("[%s] Excel exported successfully: %s", scanner_name, target_path)
            return target_path
        except Exception as exc:
            logger.error("[%s] Excel export failed: %s", scanner_name, exc, exc_info=True)
            return None

    def _prepare_rows(self, results: list[Any]) -> list[dict[str, Any]]:
        prepared: list[dict[str, Any]] = []

        for item in results:
            enriched = enrich_scanner_result(item)

            row: dict[str, Any] = {
                "Company Name": enriched.get("company_name", ""),
                "Ticker Symbol": enriched.get("symbol", ""),
                "Sector": enriched.get("sector", "Unclassified"),
            }

            raw_metrics = enriched.get("metrics", {})
            if isinstance(raw_metrics, str):
                try:
                    raw_metrics = json.loads(raw_metrics)
                except Exception:
                    raw_metrics = {}

            if isinstance(raw_metrics, dict):
                for k, v in raw_metrics.items():
                    clean_k = self._format_metric_header(k)
                    row[clean_k] = v

            if "signal_date" in enriched and enriched["signal_date"]:
                row["Signal Date"] = enriched["signal_date"]
            if "notes" in enriched and enriched["notes"]:
                row["Notes"] = enriched["notes"]

            prepared.append(row)

        return prepared

    def _select_chart_metric(
        self,
        rows: list[dict[str, Any]],
        user_metric: str | None,
    ) -> tuple[str, str]:
        """
        Detect or select an appropriate numerical metric for charts.
        Priority:
        1. User-specified metric (if present).
        2. Percentage difference (keys with 'pct', 'percent', 'diff').
        3. First numerical metric found.
        4. Fallback to count per stock (value 1.0).
        """
        # Collect all candidate numerical keys
        numeric_candidates: list[str] = []
        for r in rows:
            for k, v in r.items():
                if k in ("Ticker Symbol", "Company Name", "Sector", "Signal Date", "Notes"):
                    continue
                if isinstance(v, (int, float)) and not math.isnan(v) and not isinstance(v, bool):
                    if k not in numeric_candidates:
                        numeric_candidates.append(k)

        # 1. User specified
        if user_metric:
            for c in numeric_candidates:
                if user_metric.lower() in c.lower():
                    return c, self._format_metric_header(c)

        # 2. Percentage difference / pct diff
        for c in numeric_candidates:
            c_low = c.lower()
            if any(term in c_low for term in ("diff", "pct", "percent", "return", "change")):
                return c, self._format_metric_header(c)

        # 3. First numerical candidate
        if numeric_candidates:
            c = numeric_candidates[0]
            return c, self._format_metric_header(c)

        # 4. Fallback
        for r in rows:
            r["_stock_count"] = 1.0
        return "_stock_count", "Qualifying Stocks"

    def _render_stock_details_table(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        rows: list[dict[str, Any]],
        fieldnames: list[str],
        start_row: int,
        section_title: str = "",
        enable_filter: bool = True,
        freeze_header: bool = False,
    ) -> None:
        """Render a structured stock table with headers, borders, zebra striping, and formatting."""
        curr_row = start_row

        if section_title:
            ws.cell(row=curr_row, column=1, value=section_title).font = Font(
                name="Calibri", size=14, bold=True, color=COLOR_NAVY
            )
            curr_row += 1
            ws.cell(
                row=curr_row,
                column=1,
                value="Complete list of qualifying stocks sorted alphabetically by Sector and Company Name.",
            ).font = Font(name="Calibri", size=10, italic=True, color="595959")
            curr_row += 2

        header_row = curr_row
        header_fill = PatternFill(start_color=COLOR_NAVY, end_color=COLOR_NAVY, fill_type="solid")
        header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin", color=COLOR_BORDER),
            right=Side(style="thin", color=COLOR_BORDER),
            top=Side(style="thin", color=COLOR_BORDER),
            bottom=Side(style="thin", color=COLOR_BORDER),
        )

        # Write header
        for col_idx, col_name in enumerate(fieldnames, 1):
            cell = ws.cell(row=header_row, column=col_idx, value=col_name)
            cell.fill = header_fill
            cell.font = header_font
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center", vertical="center")

        curr_row += 1
        data_start_row = curr_row
        zebra = False

        # Write rows
        for r in rows:
            row_fill = PatternFill(start_color=COLOR_ZEBRA if zebra else "FFFFFF", fill_type="solid")
            for col_idx, col_name in enumerate(fieldnames, 1):
                val = r.get(col_name)
                # Handle raw key fallback if clean name had None
                if val is None:
                    val = r.get(col_name.lower().replace(" ", "_"))

                cell = ws.cell(row=curr_row, column=col_idx)
                cell.fill = row_fill
                cell.font = Font(name="Calibri", size=10)
                cell.border = thin_border

                if val is None:
                    cell.value = "—"
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                elif isinstance(val, (int, float)):
                    if math.isnan(val):
                        cell.value = "—"
                        cell.alignment = Alignment(horizontal="center", vertical="center")
                    else:
                        cell.value = val
                        cell.alignment = Alignment(horizontal="right", vertical="center")
                        if "percent" in col_name.lower() or "diff" in col_name.lower() or "%" in col_name:
                            cell.number_format = '+0.00%;-0.00%;0.00%' if abs(val) < 1.0 else '+0.00;-0.00;0.00'
                        else:
                            cell.number_format = '#,##0.00' if isinstance(val, float) else '#,##0'
                else:
                    cell.value = str(val)
                    if col_name in ("Ticker Symbol", "Signal Date", "Sector"):
                        cell.alignment = Alignment(horizontal="left", vertical="center")
                    else:
                        cell.alignment = Alignment(horizontal="left", vertical="center")

            zebra = not zebra
            curr_row += 1

        data_end_row = curr_row - 1

        # Apply Auto-filter
        if enable_filter and fieldnames:
            last_col_letter = get_column_letter(len(fieldnames))
            ws.auto_filter.ref = f"A{header_row}:{last_col_letter}{data_end_row}"

        # Freeze panes
        if freeze_header:
            ws.freeze_panes = f"A{data_start_row}"

    @staticmethod
    def _format_metric_header(key: str) -> str:
        mapping = {
            "pct_diff": "Difference %",
            "percent_difference": "Difference %",
            "val_a": "Metric A Value",
            "val_b": "Metric B Value",
            "metric_a_val": "Metric A Value",
            "metric_b_val": "Metric B Value",
            "metric_a_name": "Metric A Name",
            "metric_b_name": "Metric B Name",
            "range_a_start": "Range A Start",
            "range_a_end": "Range A End",
            "range_b_start": "Range B Start",
            "range_b_end": "Range B End",
            "operator": "Operator",
            "volume_ratio": "Volume Ratio",
            "52w_high": "52W High",
            "52w_low": "52W Low",
        }
        if key in mapping:
            return mapping[key]
        return key.replace("_", " ").title()

    @staticmethod
    def _determine_fieldnames(rows: list[dict[str, Any]]) -> list[str]:
        primary = ["Company Name", "Ticker Symbol", "Sector"]
        trailing = ["Signal Date", "Notes"]

        all_keys: list[str] = []
        for r in rows:
            for k in r.keys():
                if k.startswith("_"):
                    continue
                if k not in all_keys and k not in primary and k not in trailing:
                    all_keys.append(k)

        return primary + all_keys + [t for t in trailing if any(t in r for r in rows)]

    @staticmethod
    def _autofit_columns(ws: openpyxl.worksheet.worksheet.Worksheet) -> None:
        """Auto-adjust column widths based on maximum cell value length with safe margins."""
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            # Skip checking all rows if column has hundreds; sample top 100
            for cell in col[:100]:
                val_str = str(cell.value or "")
                # Ignore wide banner lines spanning col A
                if cell.row in (1, 2) and cell.column == 1:
                    continue
                if "SECTION" in val_str:
                    continue
                max_len = max(max_len, len(val_str))
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
