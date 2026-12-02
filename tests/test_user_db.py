from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from studio.accounts import AccountStore, backup_database
from studio.sqlite_backup import backup_database as isolated_backup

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
        store = self._legacy_store()
        before = sqlite3.connect(self.path)
        try:
            self.assertIsNone(before.execute("SELECT csrf_token FROM sessions WHERE id = 'session-1'").fetchone()[0])
            self.assertEqual(before.execute("SELECT username FROM users").fetchone()[0], "legacy")
        finally:
            before.close()
        first = store.current_csrf("session-1")
        self.assertTrue(first)
        self.assertEqual(store.current_csrf("session-1"), first)
        self.assertTrue(store.csrf_matches("session-1", first))
        self.assertFalse(store.csrf_matches("session-1", "not-the-token"))

    def test_legacy_null_csrf_is_initialized_once_under_contention(self):
        store = self._legacy_store()
        barrier = threading.Barrier(8)
        found = []
        errors = []
        lock = threading.Lock()

        def worker():
            try:
                barrier.wait(timeout=5)
                token = store.current_csrf("session-1")
            except Exception as exc:
                with lock:
                    errors.append(repr(exc))
                return
            with lock:
                found.append(token)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(len(found), 8)
        self.assertTrue(found[0])
        self.assertEqual(set(found), {found[0]})
        checked = sqlite3.connect(self.path)
        try:
            rows = checked.execute("SELECT csrf_token, csrf_token_hash FROM sessions WHERE id = 'session-1'").fetchall()
        finally:
            checked.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], found[0])
        self.assertTrue(store.csrf_matches("session-1", found[0]))
        self.assertFalse(store.csrf_matches("session-1", "not-the-token"))

    def test_wal_backup_stays_consistent_and_source_remains_usable(self):
        self.path.parent.mkdir(parents=True)
        source = sqlite3.connect(self.path)
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT)")
        source.execute("INSERT INTO notes(body) VALUES ('before')")
        source.commit()
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        parent_mode = None
        destination.parent.mkdir(parents=True)
        parent_mode = destination.parent.stat().st_mode
        destination.write_bytes(b"replace-me")
        if os.name == "posix":
            os.chmod(destination, 0o644)
        self.assertEqual(isolated_backup(self.path, destination), "ok")
        source.execute("INSERT INTO notes(body) VALUES ('after')")
        source.commit()
        source.close()
        if os.name == "posix":
            self._assert_private(destination)
            self.assertEqual(destination.parent.stat().st_mode, parent_mode)
        copied = sqlite3.connect(destination)
        try:
            self.assertEqual(copied.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual([row[0] for row in copied.execute("SELECT body FROM notes")], ["before"])
        finally:
            copied.close()
        live = sqlite3.connect(self.path)
        try:
            self.assertEqual([row[0] for row in live.execute("SELECT body FROM notes ORDER BY id")], ["before", "after"])
        finally:
            live.close()

    def test_failed_backup_does_not_replace_a_valid_snapshot(self):
        self.path.parent.mkdir(parents=True)
        source = sqlite3.connect(self.path)
        source.execute("CREATE TABLE notes(body TEXT)")
        source.execute("INSERT INTO notes(body) VALUES ('kept')")
        source.commit()
        source.close()
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        self.assertEqual(isolated_backup(self.path, destination), "ok")
        original = destination.read_bytes()
        if os.name == "posix":
            os.chmod(destination, 0o644)
        corrupt = Path(self.tmp.name) / "corrupt.sqlite3"
        corrupt.write_bytes(b"this is not a database")
        with self.assertRaises(sqlite3.DatabaseError):
            isolated_backup(corrupt, destination)
        self.assertEqual(destination.read_bytes(), original)
        if os.name == "posix":
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)

    def test_missing_source_tightens_an_existing_backup_without_changing_it(self):
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        destination.parent.mkdir()
        destination.write_bytes(b"kept-backup-bytes")
        directory_mode = destination.parent.stat().st_mode
        if os.name == "posix":
            os.chmod(destination, 0o644)
        missing = Path(self.tmp.name) / "absent.sqlite3"
        self.assertEqual(isolated_backup(missing, destination), "skipped")
        self.assertEqual(destination.read_bytes(), b"kept-backup-bytes")
        self.assertEqual(destination.parent.stat().st_mode, directory_mode)
        if os.name == "posix":
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)

    def test_same_path_is_rejected_without_changing_the_database(self):
        self.path.parent.mkdir(parents=True)
        source = sqlite3.connect(self.path)
        source.execute("CREATE TABLE notes(body TEXT)")
        source.execute("INSERT INTO notes(body) VALUES ('original')")
        source.commit()
        source.close()
        before = self.path.read_bytes()
        mode = self.path.stat().st_mode if os.name == "posix" else None
        with self.assertRaises(ValueError):
            isolated_backup(self.path, self.path)
        self.assertEqual(self.path.read_bytes(), before)
        if mode is not None:
            self.assertEqual(self.path.stat().st_mode, mode)
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "backup_user_db.py"),
                "--source",
                str(self.path),
                "--dest",
                str(self.path),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("backup_state=failed", result.stderr)
        self.assertNotIn("backup_state=ok", result.stdout)
        self.assertEqual(self.path.read_bytes(), before)

    def test_aliases_are_rejected_without_replacing_the_database(self):
        if os.name != "posix":
            self.skipTest("hard links and symbolic links are checked on POSIX")
        self.path.parent.mkdir(parents=True)
        source = sqlite3.connect(self.path)
        source.execute("CREATE TABLE notes(body TEXT)")
        source.execute("INSERT INTO notes(body) VALUES ('original')")
        source.commit()
        source.close()
        before = self.path.read_bytes()
        mode = self.path.stat().st_mode
        hardlink = self.path.with_name("users-hardlink.sqlite3")
        try:
            os.link(self.path, hardlink)
        except OSError as exc:
            self.skipTest(f"this filesystem cannot create a hard link: {exc}")
        with self.assertRaises(ValueError):
            isolated_backup(self.path, hardlink)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.path.stat().st_mode, mode)
        self.assertEqual(hardlink.stat().st_ino, self.path.stat().st_ino)
        other = self.path.with_name("other-backup.sqlite3")
        other.write_bytes(b"other-backup")
        os.chmod(other, 0o644)
        link = self.path.with_name("backup-link.sqlite3")
        os.symlink(other, link)
        with self.assertRaises(ValueError):
            isolated_backup(self.path, link)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(other.read_bytes(), b"other-backup")
        self.assertEqual(other.stat().st_mode & 0o777, 0o644)
        self.assertTrue(link.is_symlink())

    def test_backup_script_runs_without_third_party_packages(self):
        self.path.parent.mkdir(parents=True)
        source = sqlite3.connect(self.path)
        source.execute("CREATE TABLE notes(body TEXT)")
        source.execute("INSERT INTO notes(body) VALUES ('isolated')")
        source.commit()
        source.close()
        destination = Path(self.tmp.name) / "backup" / "studio-users.sqlite3"
        result = subprocess.run(
            [sys.executable, "-S", str(ROOT / "scripts" / "backup_user_db.py"), "--source", str(self.path), "--dest", str(destination)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("backup_state=ok", result.stdout)
        self.assertNotIn("argon2", result.stderr.lower())
        copied = sqlite3.connect(destination)
        try:
            self.assertEqual(copied.execute("SELECT body FROM notes").fetchone()[0], "isolated")
        finally:
            copied.close()
        script = (ROOT / "scripts" / "backup_user_db.py").read_text(encoding="utf-8")
        module = (ROOT / "studio" / "sqlite_backup.py").read_text(encoding="utf-8")
        self.assertNotIn("studio.accounts", script)
        self.assertNotIn("argon2", script + module)

    def _legacy_store(self) -> AccountStore:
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
            INSERT INTO users (id, username, display_name, password_hash, created_at, disabled_at)
            VALUES ('user-1', 'legacy', 'Legacy', 'stored-hash', '2026-12-02T00:00:00Z', NULL)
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
        conn.execute(
            """
            INSERT INTO sessions (
                id, user_id, token_hash, csrf_token_hash, created_at, expires_at, last_seen_at, revoked_at
            ) VALUES (
                'session-1', 'user-1', ?, ?, '2026-12-02T00:00:00Z', '2099-01-01T00:00:00Z',
                '2026-12-02T00:00:00Z', NULL
            )
            """,
            ("a" * 64, "b" * 64),
        )
        conn.commit()
        conn.close()
        return AccountStore(self.path)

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
