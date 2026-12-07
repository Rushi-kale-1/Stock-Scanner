"""
scripts/inspect_logs.py
=======================
CLI helper to inspect recent errors and warnings across screener logs.
Usage:
    python3 scripts/inspect_logs.py [--limit 20]
"""

import sys
from pathlib import Path

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import LOG_DIR


def main():
    limit = 20
    args = sys.argv[1:]
    if args:
        if args[0] == "--limit" and len(args) > 1 and args[1].isdigit():
            limit = int(args[1])
        elif args[0].isdigit():
            limit = int(args[0])

    print(f"=== Scanning recent errors in {LOG_DIR} (last {limit} lines) ===\n")
    if not LOG_DIR.exists():
        print(f"Log directory {LOG_DIR} does not exist yet.\n")
        return

    for log_file in sorted(LOG_DIR.glob("*.log")):
        print(f"--- File: {log_file.name} ---")
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        error_lines = [ln for ln in lines if "ERROR" in ln or "WARNING" in ln]
        for ln in error_lines[-limit:]:
            print(f"  {ln}")
        print()


if __name__ == "__main__":
    main()
