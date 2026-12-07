"""
core/execution_manager.py
=========================
Orchestrates single / multiple / all scanner execution runs.

Responsibilities
----------------
- Provide a high-level API for executing one, several, or all scanners.
- Coordinate ScannerLoader, ScannerRunner and DataManager.
- Store execution history and results via storage.py.
- Isolate individual scanner failures.
- Return aggregated results.

Usage
-----
    with DataManager() as dm:
        em = ExecutionManager(dm)
        reports = em.run_all(symbols)
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.scanner_interface import ScannerMeta
from core.scanner_loader import ScannerLoader
from core.scanner_runner import ExecutionReport, ScannerRunner
from data.data_manager import DataManager
from data import storage

logger = logging.getLogger(__name__)


@dataclass
class BulkExecutionSummary:
    total_scanners:    int = 0
    successful:        int = 0
    failed:            int = 0
    skipped:           int = 0
    partial:           int = 0
    total_matches:     int = 0
    reports:           list[ExecutionReport] = field(default_factory=list)
    universe_name:     str = ""
    execution_timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ExecutionManager:
    """
    High-level orchestrator for scanner execution.

    Parameters
    ----------
    data_manager   : An open DataManager instance.
    db_path        : Optional path to SQLite for history storage.
    scanners_dir   : Optional override for scanner discovery directory.
    """

    def __init__(
        self,
        data_manager: DataManager,
        db_path: Path | str | None = None,
        scanners_dir: Path | None = None,
    ):
        self._dm     = data_manager
        self._loader = ScannerLoader(scanners_dir) if scanners_dir else ScannerLoader()
        self._runner = ScannerRunner(data_manager)
        self._conn   = storage.get_connection(Path(db_path)) if db_path else None

    def close(self) -> None:
        """Close the database connection if open."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "ExecutionManager":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def available_scanners(self) -> list[ScannerMeta]:
        """Return metadata for all discovered valid scanners."""
        return self._loader.discover()

    # ------------------------------------------------------------------
    # Single scanner
    # ------------------------------------------------------------------

    def run_one(
        self,
        scanner_id: str,
        symbols: list[str],
        config: dict | None = None,
        universe_name: str = "",
    ) -> ExecutionReport:
        """
        Execute a single scanner by ID.
        Returns an ExecutionReport (failed status if scanner not found).
        """
        metas = {m.scanner_id: m for m in self._loader.discover()}
        if scanner_id not in metas:
            report = ExecutionReport(
                execution_id="",
                scanner_id=scanner_id,
                scanner_name=scanner_id,
                execution_status="failed",
                errors=[f"Scanner '{scanner_id}' not found."],
            )
            return report

        meta = metas[scanner_id]
        module = self._loader.get_scanner_module(scanner_id)
        if module is None:
            report = ExecutionReport(
                execution_id="",
                scanner_id=scanner_id,
                scanner_name=meta.scanner_name,
                execution_status="failed",
                errors=[f"Could not load module for scanner '{scanner_id}'."],
            )
            return report

        try:
            report = self._runner.run(
                meta, module, symbols, config, universe_name=universe_name
            )
            self._store_report(report, universe_name)
            return report
        except Exception as exc:
            logger.error("Failed running scanner '%s': %s", scanner_id, exc, exc_info=True)
            return ExecutionReport(
                execution_id="",
                scanner_id=scanner_id,
                scanner_name=meta.scanner_name,
                execution_status="failed",
                errors=[str(exc)],
            )

    # ------------------------------------------------------------------
    # Multiple scanners
    # ------------------------------------------------------------------

    def run_selected(
        self,
        scanner_ids: list[str],
        symbols: list[str],
        configs: dict[str, dict] | None = None,
        universe_name: str = "",
    ) -> BulkExecutionSummary:
        """
        Execute a specific list of scanners.
        One failure does not abort the remaining.
        """
        summary = BulkExecutionSummary(
            total_scanners=len(scanner_ids),
            universe_name=universe_name,
        )
        for sid in scanner_ids:
            try:
                cfg = (configs or {}).get(sid)
                report = self.run_one(sid, symbols, config=cfg, universe_name=universe_name)
                self._tally(summary, report)
            except Exception as exc:
                logger.error("Failed executing scanner '%s': %s", sid, exc, exc_info=True)
                report = ExecutionReport(
                    execution_id="",
                    scanner_id=sid,
                    scanner_name=sid,
                    execution_status="failed",
                    errors=[str(exc)],
                )
                self._tally(summary, report)
        return summary

    # ------------------------------------------------------------------
    # All scanners
    # ------------------------------------------------------------------

    def run_all(
        self,
        symbols: list[str],
        configs: dict[str, dict] | None = None,
        universe_name: str = "",
    ) -> BulkExecutionSummary:
        """
        Execute every discovered scanner.
        """
        all_metas = self._loader.discover()
        summary = BulkExecutionSummary(
            total_scanners=len(all_metas),
            universe_name=universe_name,
        )

        for meta in all_metas:
            try:
                module = self._loader.get_scanner_module(meta.scanner_id)
                if module is None:
                    report = ExecutionReport(
                        execution_id="",
                        scanner_id=meta.scanner_id,
                        scanner_name=meta.scanner_name,
                        execution_status="failed",
                        errors=["Module load failed."],
                    )
                    self._tally(summary, report)
                    continue

                cfg = (configs or {}).get(meta.scanner_id)
                report = self._runner.run(meta, module, symbols, cfg, universe_name=universe_name)
                self._store_report(report, universe_name)
                self._tally(summary, report)
            except Exception as exc:
                logger.error("Failed running scanner '%s': %s", meta.scanner_id, exc, exc_info=True)
                report = ExecutionReport(
                    execution_id="",
                    scanner_id=meta.scanner_id,
                    scanner_name=meta.scanner_name,
                    execution_status="failed",
                    errors=[str(exc)],
                )
                self._tally(summary, report)

        return summary

    # ------------------------------------------------------------------
    # Execution history
    # ------------------------------------------------------------------

    def get_history(self, limit: int = 50) -> list[sqlite3.Row]:
        """Return recent execution history rows."""
        if self._conn is None:
            return []
        return storage.get_execution_history(self._conn, limit=limit)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _store_report(self, report: ExecutionReport, universe: str) -> None:
        """Persist execution history and results to SQLite."""
        if self._conn is None or not report.execution_id:
            return
        try:
            with storage.transaction(self._conn):
                storage.insert_execution(
                    self._conn, report.to_history_record(universe=universe)
                )
                result_rows = [
                    {
                        "execution_id": report.execution_id,
                        "scanner_id":   report.scanner_id,
                        "symbol":       r["symbol"],
                        "signal_date":  r["signal_date"],
                        "result_data":  r.get("metrics", {}),
                    }
                    for r in report.results
                ]
                storage.insert_scanner_results(self._conn, result_rows)
        except Exception as exc:
            logger.error("Failed to store execution report: %s", exc)

    @staticmethod
    def _tally(summary: BulkExecutionSummary, report: ExecutionReport) -> None:
        summary.reports.append(report)
        summary.total_matches += report.matched_stocks
        if report.execution_status == "success":
            summary.successful += 1
        elif report.execution_status == "failed":
            summary.failed += 1
        elif report.execution_status == "skipped":
            summary.skipped += 1
        else:
            summary.partial += 1
