"""Durable evidence attached to one goal (separate from the GoalStore)."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .sqlite_support import open_writable

_EVIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_evidence (
  id TEXT PRIMARY KEY,
  namespace TEXT NOT NULL,
  session_id TEXT NOT NULL,
  goal_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  summary TEXT NOT NULL,
  command TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS goal_evidence_goal
  ON goal_evidence(namespace, session_id, goal_id, created_at);
"""


class GoalEvidenceError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class GoalEvidenceStore:
    """Small SQLite ledger; one file beside the goal store, independently backed up."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = open_writable(
            self.path, isolation_level=None, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=FULL")
        self._connection.executescript(_EVIDENCE_SCHEMA)

    def add(
        self,
        namespace: str,
        session_id: str,
        goal_id: str,
        *,
        kind: str,
        summary: str,
        command: str = "",
    ) -> dict[str, Any]:
        kind = str(kind or "").strip()
        summary = str(summary or "").strip()
        if kind not in {"test", "command", "file", "author_confirmation", "note"}:
            raise GoalEvidenceError("invalid_evidence", "unknown evidence kind")
        if not summary:
            raise GoalEvidenceError("invalid_evidence", "evidence summary is required")
        row = {
            "id": uuid.uuid4().hex,
            "namespace": namespace,
            "session_id": session_id,
            "goal_id": goal_id,
            "kind": kind,
            "summary": summary[:4000],
            "command": str(command or "")[:4000],
            "created_at": time.time(),
        }
        with self._lock:
            self._connection.execute(
                "INSERT INTO goal_evidence(id, namespace, session_id, goal_id, kind, summary, command, created_at) "
                "VALUES (:id, :namespace, :session_id, :goal_id, :kind, :summary, :command, :created_at)",
                row,
            )
        return row

    def list(self, namespace: str, session_id: str, goal_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, kind, summary, command, created_at FROM goal_evidence "
                "WHERE namespace = ? AND session_id = ? AND goal_id = ? ORDER BY created_at, id",
                (namespace, session_id, goal_id),
            ).fetchall()
        return [dict(row) for row in rows]
