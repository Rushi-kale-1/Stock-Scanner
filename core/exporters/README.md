# Sector-Wise Scanner Results Exporter (`core/exporters/`)

Reusable, professional export engine for scanner results supporting Excel workbooks with embedded sector charts and structured CSV files.

---

## Architecture

```
core/exporters/
├── __init__.py                # Package exports
├── stock_metadata.py          # Centralized metadata provider (Company, Sector, Exchange)
├── csv_exporter.py            # Structured CSV export (UTF-8, sorted by Sector then Company)
├── excel_exporter.py          # Professional openpyxl workbook generator
├── sector_chart_builder.py    # Sector grouping, KPI summary, and openpyxl BarChart builder
└── export_manager.py          # High-level coordinator for single or dual exports
```

---

## Filename Convention

All export filenames strictly follow the standardized format in Indian Standard Time (IST):
```
YYYY-MM-DD_HH-MM-SS_IST_SCANNER_NAME.xlsx
YYYY-MM-DD_HH-MM-SS_IST_SCANNER_NAME.csv
```
*Example:* `2026-11-14_17-30-45_IST_DATE_RANGE_COMPARISON.xlsx`

- Timezone: `Asia/Kolkata` (24-hour time).
- Scanner names are sanitized (uppercase, non-alphanumerics converted to underscores).
- Unique filenames are guaranteed; existing files are never overwritten.

---

## Excel Workbook Structure

1. **Sheet 1: `Sector Analysis & Details`** (Primary Active Sheet):
   - Executive Title Banner with scan timestamp, match count, and sector count.
   - **SECTION A: Sector-Wise Charts** (Appears first):
     - Sector Overview KPI Summary Table (`Sector | Qualifying Stocks | Min | Max | Avg`).
     - One embedded openpyxl column chart for each sector.
     - Category Axis (X): Stock Ticker Symbols.
     - Value Axis (Y): Metric value (defaults to percentage difference if available).
   - **SECTION B: Stock Details** (Placed directly below charts):
     - Complete structured stock table (`Company Name | Ticker Symbol | Sector | Metrics... | Signal Date | Notes`).
     - Sorted alphabetically by Sector, then Company Name.
     - Auto-filters enabled across all columns.
     - Auto-fitted column widths and number formatting.
2. **Sheet 2: `Stock Details`** (Dedicated Table Sheet):
   - Full data table with Row 1 frozen (`freeze_panes = "A2"`) and auto-filters.
3. **Sheet 3: `_ChartData`** (Hidden Data Sheet):
   - Holds clean data ranges backing openpyxl chart objects.

---

## CSV Export Structure

- Columns: `Company Name`, `Ticker Symbol`, `Sector`, scanner-specific metrics, `Signal Date`, `Notes`.
- Sorted alphabetically by `Sector`, then `Company Name`.
- Encoded in UTF-8 with BOM (`utf-8-sig`) for native opening in Microsoft Excel.

---

## Usage Example

```python
from core.exporters import ExportManager

mgr = ExportManager()

# Export both formats
out = mgr.export_both(execution_report)
print("Excel:", out["excel"])
print("CSV:", out["csv"])

# Export Excel with custom chart metric
mgr.export_excel(results, scanner_name="RSI Scanner", chart_metric="rsi")
```
