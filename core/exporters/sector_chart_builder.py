"""
core/exporters/sector_chart_builder.py
======================================
Builds one ranked sector chart and a sector KPI summary for Excel workbooks.

The chart ranks sectors by their number of qualifying stocks in descending order.
The optional scanner metric remains available in the supporting KPI table.
"""

from __future__ import annotations

import logging
import math
from typing import Any
import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

# Styling constants
COLOR_NAVY = "1F4E79"
COLOR_LIGHT_BLUE = "D9E1F2"
COLOR_ZEBRA = "F9FAFC"
COLOR_BORDER = "D9D9D9"


class SectorChartBuilder:
    """Build a simple descending sector ranking chart and summary table."""

    def __init__(self, chart_width: int = 15, chart_height: int = 10):
        self.chart_width = chart_width
        self.chart_height = chart_height

    def build_sector_charts(
        self,
        wb: openpyxl.Workbook,
        ws_target: openpyxl.worksheet.worksheet.Worksheet,
        ws_data: openpyxl.worksheet.worksheet.Worksheet,
        sector_groups: dict[str, list[dict[str, Any]]],
        metric_key: str,
        metric_label: str,
        start_row: int = 4,
    ) -> int:
        """
        Build Section A: one descending sector bar chart in ws_target.

        Parameters
        ----------
        wb            : openpyxl Workbook.
        ws_target     : The sheet where charts and summaries will appear.
        ws_data       : Background sheet where chart data series are written.
        sector_groups : dict mapping sector_name -> list of enriched stock row dicts.
        metric_key    : The dictionary key for the chosen numerical metric.
        metric_label  : Display label for the metric (e.g. 'Difference %').
        start_row     : Row in ws_target where Section A starts.

        Returns
        -------
        int : The next available row in ws_target after all charts.
        """
        curr_row = start_row

        # 1. Section Header Banner
        ws_target.cell(row=curr_row, column=1, value="SECTION A: SECTOR OVERVIEW").font = Font(
            name="Calibri", size=14, bold=True, color="1F4E79"
        )
        curr_row += 1
        ws_target.cell(
            row=curr_row,
            column=1,
            value=f"Sectors ranked by qualifying stocks (supporting metric: {metric_label})",
        ).font = Font(name="Calibri", size=10, italic=True, color="595959")
        curr_row += 2

        # 2. Sector Overview / KPI Summary Table
        curr_row = self._render_sector_kpi_table(ws_target, sector_groups, metric_key, metric_label, curr_row)
        curr_row += 2

        # 3. One simple chart: sectors by qualifying-stock count, largest first.
        ranked_sectors = sorted(
            sector_groups.items(),
            key=lambda item: (-len(item[1]), item[0].upper()),
        )
        if not ranked_sectors:
            return curr_row + 2

        ws_data.cell(row=1, column=1, value="Sector")
        ws_data.cell(row=1, column=2, value="Qualifying Stocks")
        for row_idx, (sector, items) in enumerate(ranked_sectors, start=2):
            ws_data.cell(row=row_idx, column=1, value=sector)
            ws_data.cell(row=row_idx, column=2, value=len(items))

        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = "Qualifying Stocks by Sector"
        chart.x_axis.title = "Qualifying Stocks"
        chart.y_axis.title = "Sector"
        chart.x_axis.numFmt = "0"
        chart.legend = None
        chart.width = max(self.chart_width + 3, 18)
        chart.height = max(self.chart_height, min(16, 5 + len(ranked_sectors) * 0.65))

        data_ref = Reference(ws_data, min_col=2, min_row=1, max_row=len(ranked_sectors) + 1)
        cats_ref = Reference(ws_data, min_col=1, min_row=2, max_row=len(ranked_sectors) + 1)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        ws_target.add_chart(chart, f"B{curr_row}")

        # Leave enough rows for the chart before the stock-details table begins.
        return curr_row + max(24, 5 + len(ranked_sectors) * 2)

    def _render_sector_kpi_table(
        self,
        ws: openpyxl.worksheet.worksheet.Worksheet,
        sector_groups: dict[str, list[dict[str, Any]]],
        metric_key: str,
        metric_label: str,
        start_row: int,
    ) -> int:
        """Render a clean Sector KPI summary table above the charts."""
        headers = ["Sector Name", "Qualifying Stocks", f"Min {metric_label}", f"Max {metric_label}", f"Avg {metric_label}"]
        header_fill = PatternFill(start_color=COLOR_NAVY, end_color=COLOR_NAVY, fill_type="solid")
        header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        thin_border = Border(
            left=Side(style="thin", color=COLOR_BORDER),
            right=Side(style="thin", color=COLOR_BORDER),
            top=Side(style="thin", color=COLOR_BORDER),
            bottom=Side(style="thin", color=COLOR_BORDER),
        )

        r = start_row
        for c_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=r, column=c_idx, value=h)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center" if c_idx > 1 else "left", vertical="center")
            cell.border = thin_border
        r += 1

        zebra = False
        total_stocks = 0
        all_vals: list[float] = []

        for sector, items in sorted(sector_groups.items(), key=lambda item: (-len(item[1]), item[0].upper())):
            count = len(items)
            total_stocks += count

            # Extract numeric metric values
            vals = [
                float(it[metric_key])
                for it in items
                if isinstance(it.get(metric_key), (int, float)) and not math.isnan(it[metric_key])
            ]
            all_vals.extend(vals)

            min_v = min(vals) if vals else float("nan")
            max_v = max(vals) if vals else float("nan")
            avg_v = sum(vals) / len(vals) if vals else float("nan")

            row_fill = PatternFill(start_color=COLOR_ZEBRA if zebra else "FFFFFF", fill_type="solid")

            c1 = ws.cell(row=r, column=1, value=sector)
            c2 = ws.cell(row=r, column=2, value=count)
            c3 = ws.cell(row=r, column=3, value=min_v if not math.isnan(min_v) else "—")
            c4 = ws.cell(row=r, column=4, value=max_v if not math.isnan(max_v) else "—")
            c5 = ws.cell(row=r, column=5, value=avg_v if not math.isnan(avg_v) else "—")

            c1.alignment = Alignment(horizontal="left", vertical="center")
            for c in (c2, c3, c4, c5):
                c.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(c.value, float):
                    c.number_format = "0.00"

            for cell in (c1, c2, c3, c4, c5):
                cell.fill = row_fill
                cell.font = Font(name="Calibri", size=10)
                cell.border = thin_border

            zebra = not zebra
            r += 1

        # Summary Total Row
        ws.cell(row=r, column=1, value="Total / Overall").font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r, column=2, value=total_stocks).font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r, column=3, value=min(all_vals) if all_vals else "—").font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r, column=4, value=max(all_vals) if all_vals else "—").font = Font(name="Calibri", size=10, bold=True)
        ws.cell(row=r, column=5, value=(sum(all_vals) / len(all_vals)) if all_vals else "—").font = Font(name="Calibri", size=10, bold=True)

        for col_idx in range(1, 6):
            cell = ws.cell(row=r, column=col_idx)
            cell.border = thin_border
            if col_idx > 1:
                cell.alignment = Alignment(horizontal="right", vertical="center")
                if isinstance(cell.value, float):
                    cell.number_format = "0.00"

        return r
