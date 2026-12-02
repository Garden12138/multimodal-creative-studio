"""Consistent SQLite snapshots using only the standard library."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def backup_database(source: Path, destination: Path) -> str:
    """Copy ``source`` with the online backup API.

    Returns ``skipped`` when the source file is absent. A failed snapshot is
    discarded and does not replace an existing destination.
    """
    if not source.is_file():
        return "skipped"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.partial")
    try:
        _write_snapshot(source, temporary)
        os.replace(temporary, destination)
    except Exception:
        _discard(temporary)
        raise
    _discard_sidecars(temporary)
    _restrict(destination)
    return "ok"


def _write_snapshot(source: Path, temporary: Path) -> None:
    _discard(temporary)
    if os.name == "posix":
        fd = os.open(temporary, os.O_CREAT | os.O_RDWR | os.O_TRUNC, 0o600)
        os.close(fd)
    source_conn = sqlite3.connect(source, timeout=30)
    dest_conn = sqlite3.connect(temporary, timeout=30)
    try:
        source_conn.backup(dest_conn)
        checked = dest_conn.execute("PRAGMA integrity_check").fetchone()
        if checked is None or checked[0] != "ok":
            raise RuntimeError("integrity check failed")
    finally:
        dest_conn.close()
        source_conn.close()
    _restrict(temporary)


def _restrict(path: Path) -> None:
    if os.name != "posix" or not path.is_file():
        return
    os.chmod(path, 0o600)


def _discard(path: Path) -> None:
    if path.is_file():
        path.unlink()
    _discard_sidecars(path)


def _discard_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_file():
            sidecar.unlink()
