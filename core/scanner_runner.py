"""
core/scanner_runner.py
======================
Single-scanner execution lifecycle.

Responsibilities
----------------
- Coordinate one complete scanner run from data check to result storage.
- Verify data coverage before execution.
- Call module.run() safely (exception isolation).
- Validate results returned by run().
- Record execution timing.
- Return a structured ExecutionReport.

NOT responsible for
-------------------
- UI rendering (delegated to main.py / terminal_ui.py).
- Multiple scanner orchestration (delegated to execution_manager.py).
- Exporting results to CSV/Excel (delegated to result_manager.py).
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import ModuleType
from typing import Any

import pandas as pd

from core.scanner_interface import ScannerMeta, ScannerResult, validate_scanner_module
from data.data_manager import DataManager, CoverageReport

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Execution report
# ---------------------------------------------------------------------------

@dataclass
class ExecutionReport:
    execution_id:       str
    scanner_id:         str
    scanner_name:       str
    execution_status:   str                        # "success" | "failed" | "skipped" | "partial"
    stocks_processed:   int           = 0
    matched_stocks:     int           = 0
    execution_duration: float         = 0.0        # seconds
    results:            list[dict]    = field(default_factory=list)
    errors:             list[str]     = field(default_factory=list)
    coverage_report:    CoverageReport | None = None
    execution_timestamp: str          = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_history_record(self, universe: str = "") -> dict[str, Any]:
        return {
            "execution_id":        self.execution_id,
            "scanner_id":          self.scanner_id,
            "scanner_name":        self.scanner_name,
            "execution_timestamp": self.execution_timestamp,
            "stock_universe":      universe,
            "execution_status":    self.execution_status,
            "stocks_processed":    self.stocks_processed,
            "matched_stocks":      self.matched_stocks,
            "execution_duration":  self.execution_duration,
        }


# ---------------------------------------------------------------------------
# ScannerRunner
# ---------------------------------------------------------------------------

class ScannerRunner:
    """
    Runs a single scanner through the complete execution lifecycle.

    Parameters
    ----------
    data_manager : An open DataManager instance.
    """

    def __init__(self, data_manager: DataManager):
        self._dm = data_manager

    def run(
        self,
        meta:    ScannerMeta,
        module:  ModuleType,
        symbols: list[str],
        config:  dict[str, Any] | None = None,
        *,
        universe_name: str = "",
    ) -> ExecutionReport:
        """
        Execute a single scanner against the given symbol list.

        Parameters
        ----------
        meta          : ScannerMeta from the loader.
        module        : The imported scanner module.
        symbols       : Symbols to pass to the scanner.
        config        : Optional configuration overrides.
        universe_name : Label for execution history (e.g. "nifty500").

        Returns
        -------
        ExecutionReport — always returned, even on failure.
        """
        exec_id    = str(uuid.uuid4())
        start_time = time.monotonic()

        report = ExecutionReport(
            execution_id=exec_id,
            scanner_id=meta.scanner_id,
            scanner_name=meta.scanner_name,
            execution_status="failed",
        )

        logger.info(
            "Starting scanner '%s' against %d symbols.", meta.scanner_id, len(symbols)
        )

        try:
            # ----------------------------------------------------------------
            # Step 1: Verify data coverage.
            # ----------------------------------------------------------------
            coverage = self._dm.check_coverage(
                symbols, min_sessions=meta.required_history_days
            )
            report.coverage_report = coverage

            if coverage.never_synced:
                logger.warning(
                    "[%s] %d symbols have never been synced — they will be excluded.",
                    meta.scanner_id, len(coverage.never_synced),
                )

            eligible = coverage.sufficient
            if not eligible:
                report.execution_status = "skipped"
                report.errors.append(
                    f"No symbols have sufficient historical data "
                    f"(need {meta.required_history_days} sessions). "
                    f"Run a data update first."
                )
                return self._finalise(report, start_time)

            if coverage.insufficient:
                logger.warning(
                    "[%s] %d symbols excluded due to insufficient history.",
                    meta.scanner_id, len(coverage.insufficient),
                )

            # ----------------------------------------------------------------
            # Step 2: Load data for eligible symbols only.
            # ----------------------------------------------------------------
            data = self._dm.get_ohlcv(eligible)
            report.stocks_processed = len(data)

            if not data:
                report.execution_status = "skipped"
                report.errors.append("No data loaded for eligible symbols.")
                return self._finalise(report, start_time)

            # ----------------------------------------------------------------
            # Step 3: Merge configuration.
            # ----------------------------------------------------------------
            default_cfg: dict = {}
            if hasattr(module, "get_default_config") and callable(module.get_default_config):
                try:
                    cfg = module.get_default_config()
                    if isinstance(cfg, dict):
                        default_cfg = cfg
                except Exception as exc:
                    logger.warning("[%s] get_default_config() failed: %s", meta.scanner_id, exc)

            effective_config = {**default_cfg, **(config or {})}

            # ----------------------------------------------------------------
            # Step 4: Call run().
            # ----------------------------------------------------------------
            raw_results = _safe_run(module, data, effective_config, meta.scanner_id)

            # ----------------------------------------------------------------
            # Step 5: Validate and normalise results.
            # ----------------------------------------------------------------
            valid_results, run_errors = _validate_results(raw_results, meta.scanner_id)
            report.errors.extend(run_errors)
            report.results = [_normalise_result(r) for r in valid_results]
            report.matched_stocks = len(report.results)
            report.execution_status = "success" if not run_errors else "partial"

            logger.info(
                "[%s] Completed: %d matched / %d processed.",
                meta.scanner_id, report.matched_stocks, report.stocks_processed,
            )

        except Exception as exc:
            logger.error(
                "[%s] Unexpected execution error: %s",
                meta.scanner_id, exc, exc_info=True,
            )
            report.errors.append(str(exc))
            report.execution_status = "failed"

        return self._finalise(report, start_time)

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    @staticmethod
    def _finalise(report: ExecutionReport, start_time: float) -> ExecutionReport:
        report.execution_duration = time.monotonic() - start_time
        return report


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _safe_run(
    module:  ModuleType,
    data:    dict[str, pd.DataFrame],
    config:  dict[str, Any],
    scanner_id: str,
) -> list[Any]:
    """
    Call module.run() and catch all exceptions.
    Returns raw result list (may be empty on failure).
    """
    try:
        result = module.run(data, config)
        if result is None:
            return []
        if not isinstance(result, list):
            logger.warning("[%s] run() returned non-list type: %s", scanner_id, type(result))
            return []
        return result
    except Exception as exc:
        logger.error("[%s] run() raised an exception: %s", scanner_id, exc, exc_info=True)
        return []


def _validate_results(
    raw: list[Any],
    scanner_id: str,
) -> tuple[list[ScannerResult | dict], list[str]]:
    """
    Validate and coerce raw results.
    Accepts both ScannerResult objects and plain dicts.

    Returns (valid_results, error_messages).
    """
    valid: list[ScannerResult | dict] = []
    errors: list[str] = []

    for idx, item in enumerate(raw):
        if isinstance(item, ScannerResult):
            errs = item.validate()
            if errs:
                errors.append(f"Result[{idx}] invalid: {'; '.join(errs)}")
            else:
                valid.append(item)

        elif isinstance(item, dict):
            if "symbol" not in item or "signal_date" not in item:
                errors.append(
                    f"Result[{idx}] missing required keys 'symbol' or 'signal_date'."
                )
            else:
                metrics = dict(item.get("metrics", {})) if isinstance(item.get("metrics"), dict) else {}
                for k, v in item.items():
                    if k not in ("symbol", "signal_date", "metrics", "notes"):
                        metrics.setdefault(k, v)
                r = ScannerResult(
                    symbol=item["symbol"],
                    signal_date=item["signal_date"],
                    metrics=metrics,
                    notes=item.get("notes", "") if isinstance(item.get("notes"), str) else str(item.get("notes", "")),
                )
                errs = r.validate()
                if errs:
                    errors.append(f"Result[{idx}] invalid: {'; '.join(errs)}")
                else:
                    valid.append(r)
        else:
            errors.append(f"Result[{idx}] is not a dict or ScannerResult: {type(item)}")

    return valid, errors


def _normalise_result(r: ScannerResult | dict) -> dict[str, Any]:
    if isinstance(r, ScannerResult):
        return r.to_dict()
    return r
