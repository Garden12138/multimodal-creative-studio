from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from studio.accounts import AccountStore, backup_database

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "correct-horse-1"


class UserDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "data" / "studio-users.sqlite3"

    def test_new_database_stays_readable_after_private_permissions(self):
        if os.name != "posix":
            self.skipTest("POSIX file modes")
        store = AccountStore(self.path)
        created = store.register("alice", PASSWORD, "Alice")
        self.assertEqual(created[0].username, "alice")
        self._assert_private(self.path)
        holder = self._hold_sidecars()
        try:
            for suffix in ("-wal", "-shm"):
                self._assert_private(Path(str(self.path) + suffix))
        finally:
            holder.close()
        reopened = AccountStore(self.path)
        self.assertIsNotNone(reopened.login("alice", PASSWORD))

    def test_existing_loose_permissions_are_tightened_without_losing_rows(self):
        if os.name != "posix":
            self.skipTest("POSIX file modes")
        store = AccountStore(self.path)
        store.register("alice", PASSWORD, "Alice")
        directory_mode = self.path.parent.stat().st_mode
        holder = self._hold_sidecars()
        try:
            os.chmod(self.path, 0o644)
            for suffix in ("-wal", "-shm"):
                os.chmod(Path(str(self.path) + suffix), 0o644)
            reopened = AccountStore(self.path)
            self._assert_private(self.path)
            for suffix in ("-wal", "-shm"):
                self._assert_private(Path(str(self.path) + suffix))
            self.assertIsNotNone(reopened.login("alice", PASSWORD))
        finally:
            holder.close()
        self.assertEqual(self.path.parent.stat().st_mode, directory_mode)

    def test_online_backup_is_consistent_and_leaves_the_source_in_place(self):
        store = AccountStore(self.path)
        store.register("alice", PASSWORD, "Alice")
        held = sqlite3.connect(self.path, timeout=5)
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        try:
            self.assertEqual(backup_database(self.path, destination), "ok")
        finally:
            held.close()
        self.assertTrue(self.path.is_file())
        if os.name == "posix":
            self._assert_private(destination)
        copied = sqlite3.connect(destination)
        try:
            checked = copied.execute("PRAGMA integrity_check").fetchone()
            username = copied.execute("SELECT username FROM users").fetchone()
        finally:
            copied.close()
        self.assertEqual(checked[0], "ok")
        self.assertEqual(username[0], "alice")

    def test_missing_database_backup_is_skipped(self):
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        self.assertEqual(backup_database(self.path, destination), "skipped")
        self.assertFalse(destination.exists())

    def test_backup_script_skips_a_missing_source(self):
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "backup_user_db.py"),
                "--source",
                str(self.path),
                "--dest",
                str(destination),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("backup_state=skipped", result.stdout)
        self.assertFalse(destination.exists())

    def test_legacy_session_schema_gains_a_stable_csrf_column(self):
        self.path.parent.mkdir(parents=True)
        conn = sqlite3.connect(self.path)
        conn.execute(
            """
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (1, '2026-12-02T00:00:00Z')")
        conn.execute(
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                disabled_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                csrf_token_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                revoked_at TEXT
            )
            """
        )
        conn.commit()
        conn.close()
        store = AccountStore(self.path)
        created = store.register("alice", PASSWORD, "Alice")
        first = created[2]
        self.assertEqual(store.current_csrf(created[0].session_id), first)
        self.assertEqual(store.current_csrf(created[0].session_id), first)

    def _hold_sidecars(self):
        holder = sqlite3.connect(self.path, timeout=5)
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("CREATE TABLE IF NOT EXISTS perm_probe(id INTEGER PRIMARY KEY)")
        holder.execute("INSERT OR REPLACE INTO perm_probe(id) VALUES (1)")
        holder.commit()
        return holder

    def _assert_private(self, path: Path) -> None:
        self.assertTrue(path.is_file(), path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
