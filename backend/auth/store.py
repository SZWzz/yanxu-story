"""Durable authentication state for one vault: sessions, audit and login throttle.

The file lives next to the story database (``<vault>/.storyide/auth.sqlite3``) but is a
separate SQLite database on purpose: it must never enter a project backup, a Story Commit
snapshot, or a Markdown export. Every write is short-lived and serialized with
``BEGIN IMMEDIATE`` so two login attempts in one process cannot lose a failure count.

Only password *hashes* and tokenised session ids reach this file. No password, cookie or
access token is ever stored in clear text.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Iterator

AUTH_SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_sessions (
    sid TEXT PRIMARY KEY,
    password_tag TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL,
    revoked_at INTEGER,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS auth_audit (
    id TEXT PRIMARY KEY,
    at INTEGER NOT NULL,
    event TEXT NOT NULL,
    outcome TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_auth_audit_at ON auth_audit(at);
CREATE TABLE IF NOT EXISTS auth_throttle (
    key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);
"""

#: Login throttle defaults. Five misses lock the author out for five minutes; the
#: window is longer than the HTTP rate-limit window so a fast attacker is stopped by
#: the counter, not by a limiter that resets every minute.
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_LOCKOUT_SECONDS = 300

#: A session is touched at most this often. Chatty clients must not turn every request
#: into a write.
TOUCH_INTERVAL_SECONDS = 30

#: Audit vocabulary. Closed on purpose: an arbitrary string in `detail` is how secrets
#: leak into logs.
AUDIT_EVENTS = frozenset(
    {"login", "logout", "logout_all", "password_rotated", "vault_bind", "vault_rebound", "secrets_claimed"}
)
AUDIT_OUTCOMES = frozenset({"ok", "bad_password", "locked", "rate_limited", "not_found", "refused"})


def now_epoch() -> int:
    """Current time as integer UTC seconds. Tests monkeypatch this name."""

    return int(time.time())


def password_tag(password_hash: str) -> str:
    """A short, non-reversible tag used to invalidate sessions after a password change."""

    return hashlib.sha256(str(password_hash or "").encode("utf-8")).hexdigest()[:32]


class AuthStore:
    """All SQL for sessions, audit and throttle. Policy lives in ``service``."""

    def __init__(self, vault_root: str | Path) -> None:
        self.vault_root = Path(vault_root)
        self.path = self.vault_root / ".storyide" / "auth.sqlite3"
        self._initialized = False

    # ── plumbing ─────────────────────────────────────────────────────────
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute("PRAGMA foreign_keys = ON")
            if not self._initialized:
                connection.executescript(AUTH_SCHEMA)
                connection.commit()
                self._initialized = True
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    # ── sessions ─────────────────────────────────────────────────────────
    def create_session(
        self,
        sid: str,
        *,
        password_tag: str,
        now: int | None = None,
        ip: str = "",
        user_agent: str = "",
    ) -> None:
        stamp = now_epoch() if now is None else int(now)
        with self._write() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO auth_sessions"
                " (sid, password_tag, created_at, last_seen_at, revoked_at, ip, user_agent)"
                " VALUES (?, ?, ?, ?, NULL, ?, ?)",
                (sid, password_tag, stamp, stamp, str(ip or ""), str(user_agent or "")),
            )

    def session_valid(
        self,
        sid: str,
        *,
        password_tag: str,
        now: int | None = None,
    ) -> bool:
        """True only for a live session whose password tag still matches."""

        if not sid:
            return False
        stamp = now_epoch() if now is None else int(now)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT password_tag, last_seen_at, revoked_at FROM auth_sessions WHERE sid = ?",
                (sid,),
            ).fetchone()
            if row is None or row["revoked_at"] is not None:
                return False
            if row["password_tag"] != password_tag:
                # The password rotated: this session is dead from this request on.
                connection.execute(
                    "UPDATE auth_sessions SET revoked_at = ? WHERE sid = ? AND revoked_at IS NULL",
                    (stamp, sid),
                )
                connection.commit()
                return False
            if stamp - int(row["last_seen_at"]) >= TOUCH_INTERVAL_SECONDS:
                connection.execute(
                    "UPDATE auth_sessions SET last_seen_at = ? WHERE sid = ?",
                    (stamp, sid),
                )
                connection.commit()
            return True

    def revoke_session(self, sid: str, *, now: int | None = None) -> bool:
        stamp = now_epoch() if now is None else int(now)
        with self._write() as connection:
            cursor = connection.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE sid = ? AND revoked_at IS NULL",
                (stamp, sid),
            )
            return cursor.rowcount > 0

    def revoke_all(self, *, now: int | None = None) -> int:
        stamp = now_epoch() if now is None else int(now)
        with self._write() as connection:
            cursor = connection.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE revoked_at IS NULL",
                (stamp,),
            )
            return int(cursor.rowcount)

    def active_session_count(self) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM auth_sessions WHERE revoked_at IS NULL"
            ).fetchone()
            return int(row["total"] if row is not None else 0)

    # ── audit ────────────────────────────────────────────────────────────
    def record_audit(
        self,
        event: str,
        outcome: str,
        *,
        now: int | None = None,
        ip: str = "",
        user_agent: str = "",
        detail: str = "",
    ) -> None:
        if event not in AUDIT_EVENTS:
            raise ValueError(f"unknown audit event: {event}")
        if outcome not in AUDIT_OUTCOMES:
            raise ValueError(f"unknown audit outcome: {outcome}")
        stamp = now_epoch() if now is None else int(now)
        with self._write() as connection:
            connection.execute(
                "INSERT INTO auth_audit (id, at, event, outcome, ip, user_agent, detail)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    stamp,
                    event,
                    outcome,
                    str(ip or "")[:64],
                    str(user_agent or "")[:256],
                    str(detail or "")[:64],
                ),
            )

    def recent_audit(self, limit: int = 50) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 200))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, at, event, outcome, ip, user_agent, detail FROM auth_audit"
                " ORDER BY at DESC, rowid DESC LIMIT ?",
                (capped,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "at": datetime.fromtimestamp(int(row["at"]), tz=timezone.utc).isoformat(),
                "event": row["event"],
                "outcome": row["outcome"],
                "ip": row["ip"],
                "user_agent": row["user_agent"],
                "detail": row["detail"],
            }
            for row in rows
        ]

    # ── throttle ─────────────────────────────────────────────────────────
    def attempt_allowed(self, keys: Iterable[str], now: int | None = None) -> tuple[bool, int]:
        """Return ``(allowed, retry_after_seconds)`` for the strictest matching lock."""

        stamp = now_epoch() if now is None else int(now)
        names = [str(key) for key in keys if str(key or "").strip()]
        if not names:
            return True, 0
        placeholders = ",".join("?" for _ in names)
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT MAX(locked_until) AS until FROM auth_throttle WHERE key IN ({placeholders})",
                names,
            ).fetchone()
        until = int(row["until"] or 0) if row is not None else 0
        if until > stamp:
            return False, until - stamp
        return True, 0

    def record_failure(
        self,
        keys: Iterable[str],
        now: int | None = None,
        *,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        lockout_seconds: int = DEFAULT_LOCKOUT_SECONDS,
    ) -> None:
        stamp = now_epoch() if now is None else int(now)
        names = [str(key) for key in keys if str(key or "").strip()]
        if not names:
            return
        limit = max(1, int(max_attempts))
        window = max(1, int(lockout_seconds))
        with self._write() as connection:
            for name in names:
                connection.execute(
                    "INSERT INTO auth_throttle (key, failures, locked_until, updated_at)"
                    " VALUES (?, 1, 0, ?)"
                    " ON CONFLICT(key) DO UPDATE SET"
                    "   failures = CASE"
                    "     WHEN auth_throttle.locked_until > ? THEN auth_throttle.failures"
                    "     ELSE auth_throttle.failures + 1 END,"
                    "   updated_at = ?",
                    (name, stamp, stamp, stamp),
                )
                connection.execute(
                    "UPDATE auth_throttle SET failures = 0, locked_until = ?"
                    " WHERE key = ? AND locked_until <= ? AND failures >= ?",
                    (stamp + window, name, stamp, limit),
                )

    def clear_failures(self, keys: Iterable[str]) -> None:
        names = [str(key) for key in keys if str(key or "").strip()]
        if not names:
            return
        placeholders = ",".join("?" for _ in names)
        with self._write() as connection:
            connection.execute(f"DELETE FROM auth_throttle WHERE key IN ({placeholders})", names)
