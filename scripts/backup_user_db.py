#!/usr/bin/env python3
"""Write a consistent snapshot of the Studio user database.

The SQLite online backup API is used, so Studio can keep running. A missing
source file is skipped. The snapshot is one file and is checked before return.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio.sqlite_backup import backup_database


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--dest", required=True)
    args = parser.parse_args()
    try:
        state = backup_database(Path(args.source), Path(args.dest))
    except Exception:
        print("backup_state=failed", file=sys.stderr)
        return 1
    print(f"backup_state={state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
