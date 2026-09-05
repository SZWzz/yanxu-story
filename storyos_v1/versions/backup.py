"""SQLite-consistent StoryOS backup and safe restore."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

from ..storage.db import SCHEMA_VERSION, ProjectSession, StorageError, open_project


class BackupError(ValueError):
    pass


@dataclass(frozen=True)
class BackupArtifact:
    path: Path
    project_id: str
    schema_version: int
    sha256: str


@dataclass(frozen=True)
class VerificationReport:
    project_id: str
    schema_version: int
    chapters: int
    facts: int
    jobs: int


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_backup(session: ProjectSession, destination: Path | str | None = None) -> BackupArtifact:
    target = Path(destination) if destination else session.root / f"{session.project_id}.storyos-backup.zip"
    target = target.expanduser().resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="storyos-backup-") as temp:
        snapshot = Path(temp) / "storyos.db"
        source = session.connect(); destination_db = sqlite3.connect(snapshot)
        try:
            source.backup(destination_db)
            destination_db.commit()
        finally:
            destination_db.close(); source.close()
        manifest = {"format": "storyos-backup", "schema_version": SCHEMA_VERSION, "project_id": session.project_id, "created_at": datetime.now(timezone.utc).isoformat(), "files": {"storyos.db": {"sha256": _digest(snapshot), "size": snapshot.stat().st_size}}}
        temp_zip = Path(temp) / "backup.zip"
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            archive.write(snapshot, "storyos.db")
        shutil.copyfile(temp_zip, target)
    return BackupArtifact(target, session.project_id, SCHEMA_VERSION, _digest(target))


def restore_backup(artifact: Path | str, new_directory: Path | str) -> VerificationReport:
    source = Path(artifact).expanduser().resolve(); target = Path(new_directory).expanduser().resolve()
    if not source.is_file():
        raise BackupError("backup file not found")
    if target.exists() and any(target.iterdir()):
        raise BackupError("restore target must be new or empty")
    with zipfile.ZipFile(source) as archive:
        names = set(archive.namelist())
        if names != {"manifest.json", "storyos.db"}:
            raise BackupError("backup contains unexpected files")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != "storyos-backup" or int(manifest.get("schema_version", -1)) != SCHEMA_VERSION:
            raise BackupError("unsupported backup schema")
        if archive.getinfo("storyos.db").file_size > 512 * 1024 * 1024:
            raise BackupError("backup database exceeds size limit")
        target.mkdir(parents=True, exist_ok=True)
        database = target / "storyos.db"
        with archive.open("storyos.db") as input_stream, database.open("wb") as output_stream:
            shutil.copyfileobj(input_stream, output_stream)
        expected = manifest.get("files", {}).get("storyos.db", {}).get("sha256")
        if expected != _digest(database):
            shutil.rmtree(target, ignore_errors=True)
            raise BackupError("backup checksum mismatch")
    try:
        session = open_project(target)
        connection = session.connect()
        try:
            row = connection.execute("SELECT project_id, schema_version FROM project_meta LIMIT 1").fetchone()
            counts = {name: int(connection.execute(f"SELECT COUNT(*) FROM {name} WHERE project_id = ?", (session.project_id,)).fetchone()[0]) for name in ("chapters", "facts", "jobs")}
        finally:
            connection.close()
    except (sqlite3.DatabaseError, StorageError) as exc:
        raise BackupError(f"restored database failed verification: {exc}") from exc
    if row is None or str(row[0]) != str(manifest.get("project_id")):
        raise BackupError("restored project identity mismatch")
    return VerificationReport(str(row[0]), int(row[1]), counts["chapters"], counts["facts"], counts["jobs"])
