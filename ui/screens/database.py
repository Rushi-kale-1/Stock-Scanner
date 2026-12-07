"""Database status and per-symbol sync table."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui import theme
from ui.widgets import fill_table, make_table


class DatabaseScreen(QWidget):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)
        t = QLabel("Database")
        t.setObjectName("pageTitle")
        root.addWidget(t)

        self.summary = make_table(["Item", "Value"], right_cols=(1,))
        self.summary.setSortingEnabled(False)
        self.summary.horizontalHeader().setSortIndicatorShown(False)
        self.summary.setMinimumHeight(268)
        self.summary.setMaximumHeight(268)
        root.addWidget(self.summary)

        s = QLabel("Sync status by symbol")
        s.setObjectName("sectionTitle")
        root.addWidget(s)
        self.sync = make_table(["Symbol", "Status", "First date", "Last date", "Records"],
                               right_cols=(2, 3, 4))
        root.addWidget(self.sync, 1)

    def update_overview(self, data: dict) -> None:
        st = data["stats"]
        fill_table(self.summary, [
            ["Active stocks", f"{st['total_stocks']:,}"],
            ["Daily price records", theme.fmt_indian(st["total_price_records"], 0)],
            ["Earliest date", str(st["earliest_date"] or "—")[:10]],
            ["Latest date", str(st["latest_date"] or "—")[:10]],
            ["Stale / problem stocks", str(st["stale_or_problem_stocks"])],
            ["Last synchronisation", str(st["last_sync_timestamp"] or "Never")[:19].replace("T", " ")],
            ["Database size", f"{data['db_size_mb']:.1f} MB"],
        ])
        self.summary.horizontalHeader().setStretchLastSection(True)

        rows, colors = [], {}
        for i, r in enumerate(sorted(data["sync"], key=lambda r: r.get("symbol", ""))):
            status = r.get("last_sync_status") or ""
            rows.append([
                theme.clean_symbol(r.get("symbol", "")), status,
                str(r.get("earliest_stored_date") or "")[:10],
                str(r.get("latest_stored_date") or "")[:10],
                (r.get("inserted_records") or 0) + (r.get("updated_records") or 0),
            ])
            if status and status not in ("success", "up_to_date", "synced"):
                colors[(i, 1)] = theme.WARN
        fill_table(self.sync, rows, colors)
