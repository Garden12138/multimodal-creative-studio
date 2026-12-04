"""Consistent SQLite snapshots using only the standard library."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path


def backup_database(source: Path, destination: Path) -> str:
    """Copy ``source`` with the online backup API.

    Returns ``skipped`` when the source file is absent. A failed snapshot is
    discarded and does not replace an existing destination. An existing
    regular destination file is tightened to mode 600 on POSIX even when the
    snapshot is skipped or fails.
    """
    _reject_same_file(source, destination)
    if not source.is_file():
        _tighten_existing_regular_file(destination)
        return "skipped"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.partial")
    try:
        _write_snapshot(source, temporary)
        os.replace(temporary, destination)
    except Exception as error:
        _discard(temporary)
        try:
            _tighten_existing_regular_file(destination)
        except Exception as permission_error:
            raise permission_error from error
        raise
    _discard_sidecars(temporary)
    _tighten_existing_regular_file(destination)
    return "ok"


def _reject_same_file(source: Path, destination: Path) -> None:
    if destination.is_symlink():
        raise ValueError("backup destination must not be a symbolic link")
    if source.resolve() == destination.resolve():
        raise ValueError("backup source and destination must be different files")
    if source.exists() and destination.exists() and os.path.samefile(source, destination):
        raise ValueError("backup source and destination must be different files")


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
    _tighten_existing_regular_file(temporary)


def _tighten_existing_regular_file(path: Path) -> None:
    """Set mode 600 on an existing regular file. Do not follow a symlink."""
    if os.name != "posix":
        return
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("backup destination must not be a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        return
    os.chmod(path, 0o600)


def _discard(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    _discard_sidecars(path)


def _discard_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.is_symlink() or sidecar.is_file():
            sidecar.unlink()
