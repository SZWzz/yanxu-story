"""Controlled manuscript and backup artifacts."""

from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import uuid

from ..storage.db import ProjectSession, json_dumps
from .backup import create_backup


def _register(session: ProjectSession, *, kind: str, path: Path) -> dict:
    artifact_id = f"artifact-{uuid.uuid4()}"; digest = hashlib.sha256(path.read_bytes()).hexdigest(); size = path.stat().st_size
    with session.transaction() as connection:
        connection.execute("INSERT INTO artifacts (id, project_id, kind, path, sha256, size) VALUES (?, ?, ?, ?, ?, ?)", (artifact_id, session.project_id, kind, str(path), digest, size))
    return {"id": artifact_id, "kind": kind, "sha256": digest, "size": size}


def export_manuscript(session: ProjectSession, *, format: str = "markdown") -> dict:
    if format != "markdown":
        raise ValueError("only markdown export is available")
    output_dir = session.root / "artifacts"; output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"manuscript-{uuid.uuid4()}.md"
    connection = session.connect()
    try:
        rows = connection.execute("SELECT c.title, c.pov, r.body FROM chapters c JOIN chapter_revisions r ON r.id = c.current_revision_id WHERE c.project_id = ? ORDER BY c.display_order", (session.project_id,)).fetchall()
    finally:
        connection.close()
    content = "\n\n".join(f"# {row[0]}\n\n{row[2]}" for row in rows) + ("\n" if rows else "")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as stream:
        stream.write(content); temporary = Path(stream.name)
    temporary.replace(path)
    return _register(session, kind="manuscript", path=path)


def backup_artifact(session: ProjectSession) -> dict:
    output_dir = session.root / "artifacts"; output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"backup-{uuid.uuid4()}.zip"; create_backup(session, path)
    return _register(session, kind="backup", path=path)


def artifact_file(session: ProjectSession, artifact_id: str) -> tuple[Path, str] | None:
    """Return a verified artifact path and kind for controlled downloads."""

    connection = session.connect()
    try:
        row = connection.execute("SELECT path, kind, sha256, size FROM artifacts WHERE id = ? AND project_id = ?", (artifact_id, session.project_id)).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    path = Path(row[0]).expanduser().resolve()
    root = (session.root / "artifacts").resolve()
    if root not in path.parents or not path.is_file() or path.stat().st_size != int(row[3]) or hashlib.sha256(path.read_bytes()).hexdigest() != row[2]:
        return None
    return path, str(row[1])
