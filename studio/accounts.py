"""Studio-owned users, sessions, and history links.

This database stores Studio users and history links only. Deleting a history
row does not call the inference service or delete a generated file.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from studio.errors import StudioError
from studio.passwords import hash_password, verify_password

DATABASE_FILENAME = "studio-users.sqlite3"


class HistorySaveError(Exception):
    """The Studio history row could not be saved. The upstream task is left as-is."""


def default_database_path(base_dir: Path) -> Path:
    return base_dir / "data" / DATABASE_FILENAME


@dataclass(frozen=True)
class CurrentUser:
    id: str
    username: str
    display_name: str
    session_id: str


class AccountStore:
    HistorySaveError = HistorySaveError

    def __init__(self, path: Path, ttl_seconds: int = 604800, now=None):
        self.path = path
        self.ttl = ttl_seconds
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._dummy = hash_password("not-a-user-password")
        self._prepare()

    def register(self, username: str, password: str, display_name: str) -> tuple[CurrentUser, str, str]:
        user_id = str(uuid4())
        created_at = self._stamp()
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (id, username, display_name, password_hash, created_at, disabled_at)
                    VALUES (?, ?, ?, ?, ?, NULL)
                    """,
                    (user_id, username, display_name, hash_password(password), created_at),
                )
        except sqlite3.IntegrityError as exc:
            raise StudioError("USERNAME_TAKEN", "用户名已被使用。", 409) from exc
        return self._open_session(user_id, username, display_name)

    def login(self, username: str, password: str) -> tuple[CurrentUser, str, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, username, display_name, password_hash, disabled_at
                FROM users WHERE username = ?
                """,
                (username,),
            ).fetchone()
        if row is None or row["disabled_at"]:
            verify_password(self._dummy, password)
            return None
        if not verify_password(row["password_hash"], password):
            return None
        return self._open_session(row["id"], row["username"], row["display_name"])

    def authenticate(self, raw_token: str) -> CurrentUser | None:
        if not raw_token:
            return None
        now = self._stamp()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT sessions.id AS session_id, sessions.expires_at, sessions.revoked_at,
                       users.id AS user_id, users.username, users.display_name, users.disabled_at
                FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_hash = ?
                """,
                (_digest(raw_token),),
            ).fetchone()
            if row is None or row["revoked_at"] or row["disabled_at"] or row["expires_at"] <= now:
                return None
            conn.execute("UPDATE sessions SET last_seen_at = ? WHERE id = ?", (now, row["session_id"]))
            return CurrentUser(row["user_id"], row["username"], row["display_name"], row["session_id"])

    def current_csrf(self, session_id: str) -> str | None:
        """Return this session's CSRF token, creating it once if a migrated row has none."""
        now = self._stamp()
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT csrf_token FROM sessions
                WHERE id = ? AND revoked_at IS NULL AND expires_at > ?
                """,
                (session_id, now),
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            if row["csrf_token"]:
                conn.execute("COMMIT")
                return row["csrf_token"]
            raw = secrets.token_urlsafe(32)
            conn.execute(
                """
                UPDATE sessions
                SET csrf_token = ?, csrf_token_hash = ?
                WHERE id = ? AND revoked_at IS NULL AND expires_at > ?
                  AND (csrf_token IS NULL OR csrf_token = '')
                """,
                (raw, _digest(raw), session_id, now),
            )
            conn.execute("COMMIT")
            stored = conn.execute(
                "SELECT csrf_token FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            return stored["csrf_token"] if stored and stored["csrf_token"] else raw
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()
            restrict_sqlite_files(self.path)

    def csrf_matches(self, session_id: str, raw_csrf: str) -> bool:
        if not raw_csrf:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT csrf_token_hash FROM sessions WHERE id = ? AND revoked_at IS NULL",
                (session_id,),
            ).fetchone()
        if row is None:
            return False
        return hmac.compare_digest(row["csrf_token_hash"], _digest(raw_csrf))

    def revoke(self, raw_token: str) -> None:
        if not raw_token:
            return
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (self._stamp(), _digest(raw_token)),
            )

    def owns(self, user_id: str, media_type: str, task_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM studio_task_history
                WHERE user_id = ? AND media_type = ? AND task_id = ?
                """,
                (user_id, media_type, task_id),
            ).fetchone()
        return row is not None

    def record_generated(
        self,
        user_id: str,
        *,
        task_id: str,
        media_type: str,
        mode: str,
        prompt: str,
        params: dict,
        created_at: str | None = None,
    ) -> None:
        self._insert_history(
            user_id,
            task_id=task_id,
            media_type=media_type,
            mode=mode,
            prompt=prompt,
            params=params,
            created_at=created_at or self._stamp(),
            source="generate",
        )

    def list_history(self, user_id: str, media_type: str, limit: int, offset: int) -> dict:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT task_id, media_type, mode, prompt, params_json, created_at
                FROM studio_task_history
                WHERE user_id = ? AND media_type = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (user_id, media_type, limit + 1, offset),
            ).fetchall()
        visible = rows[:limit]
        return {
            "items": [
                {
                    "task_id": row["task_id"],
                    "media_type": row["media_type"],
                    "mode": row["mode"],
                    "prompt": row["prompt"],
                    "params": json.loads(row["params_json"]),
                    "created_at": row["created_at"],
                }
                for row in visible
            ],
            "limit": limit,
            "offset": offset,
            "has_more": len(rows) > limit,
        }

    def delete_one(self, user_id: str, media_type: str, task_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                DELETE FROM studio_task_history
                WHERE user_id = ? AND media_type = ? AND task_id = ?
                """,
                (user_id, media_type, task_id),
            )
            return cursor.rowcount == 1

    def delete_media(self, user_id: str, media_type: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM studio_task_history WHERE user_id = ? AND media_type = ?",
                (user_id, media_type),
            )
            return int(cursor.rowcount)

    def delete_all(self, user_id: str) -> int:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM studio_task_history WHERE user_id = ?", (user_id,))
            return int(cursor.rowcount)

    def import_items(self, user_id: str, browser_id: str, items: list[dict]) -> dict:
        imported = 0
        skipped = 0
        try:
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT user_id FROM legacy_history_imports WHERE browser_id = ?",
                    (browser_id,),
                ).fetchone()
                if existing is not None and existing["user_id"] != user_id:
                    raise StudioError("BROWSER_CLAIMED", "这份浏览器历史已经归属其他账号。", 409)
                for item in items:
                    cursor = conn.execute(
                        """
                        INSERT INTO studio_task_history
                        (id, user_id, task_id, media_type, mode, prompt, params_json, created_at, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'import')
                        ON CONFLICT(user_id, media_type, task_id) DO NOTHING
                        """,
                        (
                            str(uuid4()),
                            user_id,
                            item["task_id"],
                            item["media_type"],
                            item["mode"],
                            item["prompt"],
                            _params_json(item["params"]),
                            item["created_at"],
                        ),
                    )
                    if cursor.rowcount == 1:
                        imported += 1
                    else:
                        skipped += 1
                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO legacy_history_imports (browser_id, user_id, imported_at, imported_count)
                        VALUES (?, ?, ?, ?)
                        """,
                        (browser_id, user_id, self._stamp(), imported),
                    )
        except StudioError:
            raise
        except sqlite3.Error as exc:
            raise HistorySaveError("history save failed") from exc
        return {"imported": imported, "skipped": skipped, "total": len(items)}

    def _insert_history(
        self,
        user_id: str,
        *,
        task_id: str,
        media_type: str,
        mode: str,
        prompt: str,
        params: dict,
        created_at: str,
        source: str,
    ) -> None:
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO studio_task_history
                    (id, user_id, task_id, media_type, mode, prompt, params_json, created_at, source)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, media_type, task_id) DO NOTHING
                    """,
                    (str(uuid4()), user_id, task_id, media_type, mode, prompt, _params_json(params), created_at, source),
                )
        except sqlite3.Error as exc:
            raise HistorySaveError("history save failed") from exc

    def _open_session(self, user_id: str, username: str, display_name: str) -> tuple[CurrentUser, str, str]:
        session_id = str(uuid4())
        raw_token = secrets.token_urlsafe(32)
        raw_csrf = secrets.token_urlsafe(32)
        created_at = self._stamp()
        expires_at = self._stamp(self.now() + timedelta(seconds=self.ttl))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions
                (id, user_id, token_hash, csrf_token, csrf_token_hash, created_at, expires_at, last_seen_at, revoked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    session_id,
                    user_id,
                    _digest(raw_token),
                    raw_csrf,
                    _digest(raw_csrf),
                    created_at,
                    expires_at,
                    created_at,
                ),
            )
        return CurrentUser(user_id, username, display_name, session_id), raw_token, raw_csrf

    def _prepare(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _create_private_file(self.path)
        restrict_sqlite_files(self.path)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            current = conn.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()["version"]
            if current < 1:
                for statement in SCHEMA_V1:
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)",
                    (self._stamp(),),
                )
                current = 1
            if current < 2:
                columns = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
                if "csrf_token" not in columns:
                    conn.execute("ALTER TABLE sessions ADD COLUMN csrf_token TEXT")
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (2, ?)",
                    (self._stamp(),),
                )
        restrict_sqlite_files(self.path)

    @contextmanager
    def _connect(self):
        restrict_sqlite_files(self.path)
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA journal_mode = WAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
            restrict_sqlite_files(self.path)

    def _stamp(self, moment: datetime | None = None) -> str:
        value = self.now() if moment is None else moment
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def restrict_sqlite_files(path: Path) -> None:
    """Tighten the database and its WAL/SHM sidecars. Skip non-POSIX platforms."""
    if os.name != "posix":
        return
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        if candidate.is_file():
            os.chmod(candidate, 0o600)


def _create_private_file(path: Path) -> None:
    if path.exists():
        return
    if os.name == "posix":
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
    else:
        path.touch()
    restrict_sqlite_files(path)


def backup_database(source: Path, destination: Path) -> str:
    """Compatibility wrapper. Operators run scripts/backup_user_db.py instead."""
    from studio.sqlite_backup import backup_database as snapshot

    return snapshot(source, destination)


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _params_json(params: dict) -> str:
    return json.dumps(params, ensure_ascii=False, separators=(",", ":"))


SCHEMA_V1 = (
    """
    CREATE TABLE users (
        id TEXT PRIMARY KEY,
        username TEXT NOT NULL COLLATE NOCASE UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        disabled_at TEXT
    )
    """,
    """
    CREATE TABLE sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id),
        token_hash TEXT NOT NULL UNIQUE,
        csrf_token TEXT,
        csrf_token_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        revoked_at TEXT
    )
    """,
    "CREATE INDEX sessions_token_expires ON sessions(token_hash, expires_at)",
    """
    CREATE TABLE studio_task_history (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id),
        task_id TEXT NOT NULL,
        media_type TEXT NOT NULL,
        mode TEXT NOT NULL,
        prompt TEXT NOT NULL,
        params_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        source TEXT NOT NULL,
        UNIQUE(user_id, media_type, task_id)
    )
    """,
    "CREATE INDEX history_user_media_created ON studio_task_history(user_id, media_type, created_at DESC)",
    "CREATE INDEX history_user_task ON studio_task_history(user_id, task_id)",
    """
    CREATE TABLE legacy_history_imports (
        browser_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id),
        imported_at TEXT NOT NULL,
        imported_count INTEGER NOT NULL
    )
    """,
)
