"""Unit tests for core/scanner_loader.py"""
import pytest
import sys
from pathlib import Path
from core.scanner_loader import ScannerLoader, _import_module_from_path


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


def test_discover_default_scanners_directory():
    """Default scanners directory should ignore _example_template.py and __init__.py and find real scanners."""
    loader = ScannerLoader()
    metas = loader.discover()
    assert all(not m.module_name.startswith("_") for m in metas)
    assert any(m.scanner_id == "date_range_comparison" for m in metas)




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
    assert metas[0].scanner_name == "Dup A"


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


def test_skip_non_py_files_and_directories(scanner_dir):
    """Directories and non-.py files must be ignored."""
    (scanner_dir / "sub_dir").mkdir()
    (scanner_dir / "notes.txt").write_text("not a python file")
    (scanner_dir / "image.png").write_bytes(b"\x89PNG")
    _write_scanner(scanner_dir, "valid.py", VALID_SCANNER_CONTENT)
    loader = ScannerLoader(scanner_dir)
    metas = loader.discover()
    assert len(metas) == 1
    assert metas[0].scanner_id == "valid_scanner"


def test_get_scanner_module(scanner_dir):
    _write_scanner(scanner_dir, "valid_scanner.py", VALID_SCANNER_CONTENT)
    loader = ScannerLoader(scanner_dir)

    mod = loader.get_scanner_module("valid_scanner")
    assert mod is not None
    assert getattr(mod, "SCANNER_ID") == "valid_scanner"
    assert callable(getattr(mod, "run"))

    missing = loader.get_scanner_module("non_existent")
    assert missing is None


def test_get_scanner_modules(scanner_dir):
    _write_scanner(scanner_dir, "valid_scanner.py", VALID_SCANNER_CONTENT)
    _write_scanner(scanner_dir, "another_scanner.py", '''
SCANNER_ID            = "another_scanner"
SCANNER_NAME          = "Another Scanner"
DESCRIPTION           = "Another valid scanner"
VERSION               = "1.0.0"
REQUIRED_HISTORY_DAYS = 5
def run(data, config): return []
''')
    loader = ScannerLoader(scanner_dir)
    modules = loader.get_scanner_modules(["valid_scanner", "another_scanner", "unknown_scanner"])
    assert "valid_scanner" in modules
    assert "another_scanner" in modules
    assert "unknown_scanner" not in modules
    assert getattr(modules["valid_scanner"], "SCANNER_ID") == "valid_scanner"
    assert getattr(modules["another_scanner"], "SCANNER_ID") == "another_scanner"


def test_import_module_from_path_cached(tmp_path):
    p = _write_scanner(tmp_path, "cached_mod.py", VALID_SCANNER_CONTENT)
    mod1 = _import_module_from_path(str(p), "cached_mod")
    mod2 = _import_module_from_path(str(p), "cached_mod")
    assert mod1 is not None
    assert mod1 is mod2
