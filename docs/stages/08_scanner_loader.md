# Stage 8 — Scanner Loader (Dynamic Discovery)

## Goal

Implement `core/scanner_loader.py` — the module that scans the `scanners/` directory, dynamically imports Python files, validates their interface, and returns structured scanner metadata. Adding a scanner file must require zero changes to this or any other core file.

---

## Files to Create

```
core/
└── scanner_loader.py
```

---

## 8.1 — Discovery Rules

| Rule | Detail |
|---|---|
| Search directory | `config.settings.SCANNERS_DIR` (defaults to `scanners/`) |
| File pattern | `*.py` |
| Skip private | Files prefixed with `_` (e.g. `_example_template.py`, `__init__.py`) |
| Skip non-Python | Directories, `.pyc`, anything that isn't `.py` |
| Validate interface | Call `validate_scanner_module()` from `scanner_interface.py` |
| Skip invalid | Log a warning; do NOT crash the application |
| Deduplication | If two files have the same `SCANNER_ID`, the second is skipped with a warning |
| Return type | `list[ScannerMeta]` |

---

## 8.2 — `core/scanner_loader.py`

```python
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
        spec = importlib.util.spec_from_file_location(
            f"scanners.{module_name}", path
        )
        if spec is None or spec.loader is None:
            logger.error("Cannot create module spec for: %s", path)
            return None

        module = importlib.util.module_from_spec(spec)
        sys.modules[f"scanners.{module_name}"] = module
        spec.loader.exec_module(module)
        return module

    except Exception as exc:
        logger.error("Failed to import scanner module '%s': %s", path, exc, exc_info=True)
        return None
```

---

## 8.3 — Tests — `tests/test_scanner_loader.py`

```python
"""Unit tests for core/scanner_loader.py"""
import pytest
import sys
from pathlib import Path
from core.scanner_loader import ScannerLoader


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def scanner_dir(tmp_path):
    """An empty temporary scanners directory."""
    return tmp_path


def _write_scanner(directory: Path, filename: str, content: str) -> Path:
    p = directory / filename
    p.write_text(content)
    return p


VALID_SCANNER_CONTENT = '''
SCANNER_ID            = "valid_scanner"
SCANNER_NAME          = "Valid Scanner"
DESCRIPTION           = "A valid test scanner"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 20

def run(data, config):
    return []
'''

MISSING_CONSTANT_CONTENT = '''
SCANNER_NAME          = "Broken Scanner"
DESCRIPTION           = "Missing SCANNER_ID"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 20

def run(data, config):
    return []
'''

MISSING_RUN_CONTENT = '''
SCANNER_ID            = "no_run_scanner"
SCANNER_NAME          = "No Run Scanner"
DESCRIPTION           = "Missing run() function"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 20
'''

SYNTAX_ERROR_CONTENT = '''
def run(data, config
    return []
'''

PRIVATE_CONTENT = '''
SCANNER_ID = "private_scanner"
SCANNER_NAME = "Private"
DESCRIPTION = ""
VERSION = "1.0.0"
REQUIRED_HISTORY_DAYS = 1
def run(data, config): return []
'''

DUPLICATE_ID_CONTENT_A = '''
SCANNER_ID            = "dup_scanner"
SCANNER_NAME          = "Dup A"
DESCRIPTION           = "First"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 1
def run(data, config): return []
'''

DUPLICATE_ID_CONTENT_B = '''
SCANNER_ID            = "dup_scanner"
SCANNER_NAME          = "Dup B"
DESCRIPTION           = "Second — same ID"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 1
def run(data, config): return []
'''


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_discover_empty_directory(scanner_dir):
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert metas == []


def test_discover_valid_scanner(scanner_dir):
    _write_scanner(scanner_dir, "valid_scanner.py", VALID_SCANNER_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 1
    assert metas[0].scanner_id == "valid_scanner"
    assert metas[0].required_history_days == 20


def test_skip_private_files(scanner_dir):
    """Files starting with _ must not be discovered."""
    _write_scanner(scanner_dir, "_private.py", PRIVATE_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 0


def test_skip_invalid_missing_constant(scanner_dir):
    _write_scanner(scanner_dir, "broken.py", MISSING_CONSTANT_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 0   # skipped, no crash


def test_skip_missing_run(scanner_dir):
    _write_scanner(scanner_dir, "no_run.py", MISSING_RUN_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 0


def test_skip_syntax_error(scanner_dir):
    _write_scanner(scanner_dir, "bad_syntax.py", SYNTAX_ERROR_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 0   # skipped, no crash


def test_multiple_valid_scanners(scanner_dir):
    for i in range(3):
        _write_scanner(scanner_dir, f"scanner_{i:02d}.py", f'''
SCANNER_ID            = "scanner_{i:02d}"
SCANNER_NAME          = "Scanner {i}"
DESCRIPTION           = "Test scanner {i}"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = {10 + i}
def run(data, config): return []
''')
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 3
    ids = [m.scanner_id for m in metas]
    assert "scanner_00" in ids
    assert "scanner_01" in ids
    assert "scanner_02" in ids


def test_duplicate_scanner_id_skipped(scanner_dir):
    _write_scanner(scanner_dir, "a_dup.py", DUPLICATE_ID_CONTENT_A)
    _write_scanner(scanner_dir, "b_dup.py", DUPLICATE_ID_CONTENT_B)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 1   # only the first is kept
    assert metas[0].scanner_id == "dup_scanner"


def test_valid_mixed_with_invalid(scanner_dir):
    _write_scanner(scanner_dir, "valid.py", VALID_SCANNER_CONTENT)
    _write_scanner(scanner_dir, "broken.py", MISSING_CONSTANT_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 1
    assert metas[0].scanner_id == "valid_scanner"


def test_missing_scanners_directory(tmp_path):
    non_existent = tmp_path / "does_not_exist"
    loader = ScannerLoader(non_existent)
    metas = loader.discover()
    assert metas == []
```

---

## Acceptance Tests for Stage 8

- [ ] `python3 -m pytest tests/test_scanner_loader.py -v` — all tests pass.
- [ ] Dropping a valid scanner in `scanners/` and running the loader returns it in the list.
- [ ] `_example_template.py` is never returned by `discover()`.
- [ ] A file with a syntax error does not crash the application.
- [ ] Two files with the same `SCANNER_ID` — only the first (alphabetically) is kept.

---

## Stage Checklist

- [ ] `core/scanner_loader.py` created
- [ ] `ScannerLoader.discover()` implemented
- [ ] Private file exclusion (`_` prefix) works
- [ ] Invalid/broken modules are skipped — no crash
- [ ] Duplicate SCANNER_ID handling works
- [ ] `get_scanner_module()` and `get_scanner_modules()` implemented
- [ ] `tests/test_scanner_loader.py` created and passing

➡️ **Next: `09_scanner_runner.md`**
