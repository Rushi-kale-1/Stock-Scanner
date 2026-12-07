"""
core/scanner_loader.py
======================
Dynamic scanner discovery engine.

Responsibilities
----------------
- Scan the `scanners/` directory for Python module files.
- Dynamically import each candidate module.
- Validate the scanner interface.
- Return a list of ScannerMeta objects for valid scanners.
- Skip invalid modules with a logged warning — never crash.

Usage
-----
    from core.scanner_loader import ScannerLoader

    loader = ScannerLoader()
    scanners = loader.discover()

    for meta in scanners:
        print(meta.scanner_name, meta.required_history_days)

Adding a scanner
----------------
Drop a .py file into the `scanners/` directory.
The file must expose the constants and run() function defined in
core/scanner_interface.py.
No changes to this file (or any other core file) are required.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from config.settings import SCANNERS_DIR
from core.scanner_interface import (
    ScannerMeta,
    extract_scanner_meta,
    validate_scanner_module,
)

logger = logging.getLogger(__name__)


class ScannerLoader:
    """
    Discovers and validates scanner modules from the scanners directory.

    Parameters
    ----------
    scanners_dir : Override the default scanner directory.
                   Used in tests to point at a temporary directory.
    """

    def __init__(self, scanners_dir: Path | None = None):
        self._dir = scanners_dir or SCANNERS_DIR

    def discover(self) -> list[ScannerMeta]:
        """
        Discover all valid scanner modules in the scanners directory.

        Returns
        -------
        List of ScannerMeta objects, sorted by SCANNER_ID.
        Invalid modules are skipped; no exception is raised.
        """
        if not self._dir.exists():
            logger.warning("Scanners directory does not exist: %s", self._dir)
            return []

        candidates = self._find_candidates()
        logger.info("Found %d candidate scanner file(s) in %s", len(candidates), self._dir)

        seen_ids: dict[str, str] = {}   # scanner_id -> module_path (for deduplication)
        valid_scanners: list[ScannerMeta] = []

        for path in sorted(candidates):
            meta = self._load_and_validate(path)
            if meta is None:
                continue   # logged inside _load_and_validate

            if meta.scanner_id in seen_ids:
                logger.warning(
                    "Duplicate SCANNER_ID '%s' in %s — already registered from %s. "
                    "Skipping the duplicate.",
                    meta.scanner_id, path, seen_ids[meta.scanner_id],
                )
                continue

            seen_ids[meta.scanner_id] = str(path)
            valid_scanners.append(meta)
            logger.info("Discovered scanner: %s", meta)

        logger.info(
            "Scanner discovery complete: %d valid scanner(s) found.",
            len(valid_scanners),
        )
        return sorted(valid_scanners, key=lambda m: m.scanner_id)

    def get_scanner_module(self, scanner_id: str) -> ModuleType | None:
        """
        Load and return the module object for a specific scanner_id.
        Returns None if not found or invalid.
        """
        metas = self.discover()
        for meta in metas:
            if meta.scanner_id == scanner_id:
                module = _import_module_from_path(meta.module_path, meta.module_name)
                return module
        return None

    def get_scanner_modules(
        self, scanner_ids: list[str]
    ) -> dict[str, ModuleType]:
        """
        Load module objects for the given list of scanner IDs.
        Returns dict[scanner_id -> module].
        Missing or invalid IDs are excluded.
        """
        metas = {m.scanner_id: m for m in self.discover()}
        result: dict[str, ModuleType] = {}
        for sid in scanner_ids:
            if sid not in metas:
                logger.warning("Requested scanner '%s' not found.", sid)
                continue
            meta = metas[sid]
            module = _import_module_from_path(meta.module_path, meta.module_name)
            if module is not None:
                result[sid] = module
        return result

    # ------------------------------------------------------------------
    # Private
    # ------------------------------------------------------------------

    def _find_candidates(self) -> list[Path]:
        """Return .py files that are not private (no leading underscore)."""
        return [
            p for p in self._dir.glob("*.py")
            if p.is_file()
            and not p.name.startswith("_")
            and p.suffix == ".py"
        ]

    def _load_and_validate(self, path: Path) -> ScannerMeta | None:
        """
        Import the module at `path` and validate its scanner interface.
        Returns ScannerMeta on success, None on failure.
        """
        module = _import_module_from_path(str(path), path.stem)
        if module is None:
            return None

        errors = validate_scanner_module(module)
        if errors:
            logger.warning(
                "Scanner module '%s' failed validation and will be skipped:\n  %s",
                path.name,
                "\n  ".join(errors),
            )
            return None

        try:
            return extract_scanner_meta(module, str(path))
        except Exception as exc:
            logger.error(
                "Failed to extract metadata from '%s': %s", path.name, exc
            )
            return None


# ---------------------------------------------------------------------------
# Module-level import helper
# ---------------------------------------------------------------------------

def _import_module_from_path(path: str, module_name: str) -> ModuleType | None:
    """
    Dynamically import a Python module from an absolute file path.

    Returns None on import error (logs the exception).
    Re-uses an already-imported module if the path matches a cached entry.
    """
    # Avoid re-importing if already loaded under this path.
    for loaded_name, loaded_mod in list(sys.modules.items()):
        spec = getattr(loaded_mod, "__spec__", None)
        if spec and getattr(spec, "origin", None) == path:
            return loaded_mod

    try:
        full_name = module_name if module_name.startswith("scanners.") else f"scanners.{module_name}"
        spec = importlib.util.spec_from_file_location(
            full_name, path
        )
        if spec is None or spec.loader is None:
            logger.error("Cannot create module spec for: %s", path)
            return None

        module = importlib.util.module_from_spec(spec)
        sys.modules[full_name] = module
        spec.loader.exec_module(module)
        return module

    except Exception as exc:
        logger.error("Failed to import scanner module '%s': %s", path, exc, exc_info=True)
        return None
