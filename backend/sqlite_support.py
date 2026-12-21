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


def open_writable(
    database: str | Path,
    *,
    timeout: float = 5,
    isolation_level: str | None = "",
    check_same_thread: bool = True,
) -> sqlite3.Connection:
    """Open a writable connection for a host-owned table in an existing project database.

    开连接这件事留在这里（持久层），调用方只拿连接：`backend/agent_runtime/` 的宿主适配
    模块不得自己 `sqlite3.connect`，见 `test_agent_core_boundaries.py` 的单一持久权威守卫。
    连接等待时间由调用方按自己的写窗口决定（派发阶段事实/清单发布都是短写）。
    """

    connection = sqlite3.connect(
        Path(database),
        timeout=timeout,
        isolation_level=isolation_level,
        check_same_thread=check_same_thread,
    )
    connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
    return connection
