"""Small SQLite helpers for read-only startup and maintenance paths."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def readonly_sqlite_uri(database: str | Path) -> str:
    """Return a URI that cannot write, including standalone WAL-mode snapshots.

    A standalone backup can retain SQLite's WAL journal-mode bit without carrying
    a WAL or SHM sidecar. SQLite's normal read-only WAL open then fails because it
    cannot create the missing shared-memory file. Immutable read-only mode is safe
    for that case; when a nonempty WAL exists, normal read-only mode reads its
    committed frames.
    """

    path = Path(database).expanduser().resolve()
    wal = Path(f"{path}-wal")
    has_frames = wal.is_file() and wal.stat().st_size > 0
    options = "mode=ro" if has_frames else "mode=ro&immutable=1"
    return f"{path.as_uri()}?{options}"


def open_readonly(database: str | Path, *, timeout: float = 5) -> sqlite3.Connection:
    return sqlite3.connect(readonly_sqlite_uri(database), uri=True, timeout=timeout)
